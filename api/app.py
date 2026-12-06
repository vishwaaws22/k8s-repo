"""SwiftPay payments API: a bank's bill-payment service (Open Batch, Weeks 1-4).

Routes
  GET  /api/payments      the 20 most recent payments, newest first
  POST /api/payments      pay a bill: {"biller": "...", "amount": 499.00}
  GET  /api/summary       today's payment count and total (the lab check)
  GET  /api/info          pod name, version, bank name, Redis target; never prints a secret
  GET  /healthz           liveness:  is the process alive?  Never touches Redis.
  GET  /readyz            readiness: can I take payments?   Pings Redis; 503 in maintenance mode.
  GET  /metrics           Prometheus metrics (requests, latency, payments)

Settings come from environment variables, so ConfigMaps and Secrets can change them:
  BANK_NAME, BANK_TIMEZONE (default Asia/Kolkata), APP_VERSION, REDIS_HOST, REDIS_PORT, REDIS_PASSWORD, GATEWAY_KEY,
  STARTUP_DELAY_SECONDS (slow start, for the startup-probe lab),
  RISK_CHECK_ROUNDS (CPU spent on the fraud-risk check per payment, for the HPA lab),
  MAINTENANCE_FILE (if this file exists, /readyz returns 503).
"""
import datetime as dt
import hashlib
import json
import os
import socket
import sys
import time
from zoneinfo import ZoneInfo

from flask import Flask, Response, g, jsonify, request
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from redis import Redis, RedisError

APP_VERSION = os.getenv("APP_VERSION", "1.0.0")
BANK_NAME = os.getenv("BANK_NAME", "SwiftPay Bank")
REDIS_HOST = os.getenv("REDIS_HOST", "redis")
# Kubernetes injects "<SERVICE>_PORT=tcp://<ip>:<port>" for every Service in the namespace (service links),
# so a Service called "redis" sets REDIS_PORT=tcp://10.43.x.x:6379 in new Pods: accept both forms.
REDIS_PORT = int((os.getenv("REDIS_PORT") or "6379").rsplit(":", 1)[-1])
REDIS_PASSWORD = os.getenv("REDIS_PASSWORD") or None
GATEWAY_KEY = os.getenv("GATEWAY_KEY") or None
RISK_CHECK_ROUNDS = int(os.getenv("RISK_CHECK_ROUNDS", "2000"))
MAINTENANCE_FILE = os.getenv("MAINTENANCE_FILE", "/tmp/maintenance")
BANK_TZ = ZoneInfo(os.getenv("BANK_TIMEZONE", "Asia/Kolkata"))  # "today" is the bank's day, not UTC
MAX_AMOUNT = 100000.00
POD = socket.gethostname()

# A release can demand settings that must exist before it may start (REQUIRED_SETTINGS=A,B).
# Day 9's bad release 1.2.0 needs SETTLEMENT_URL, which nobody configured: it exits at start-up.
MISSING = [s for s in os.getenv("REQUIRED_SETTINGS", "").split(",") if s and not os.getenv(s)]
if MISSING:
    print(f"swiftpay-api {APP_VERSION}: missing required setting(s): {', '.join(MISSING)}", file=sys.stderr)
    # exit code 3 = gunicorn's "worker failed to boot": the master stops too, so the container exits
    # (exit 1 would make gunicorn restart the worker forever while the container stays "Running")
    sys.exit(3)

REQUESTS = Counter("swiftpay_http_requests_total", "HTTP requests", ["method", "route", "status"])
LATENCY = Histogram("swiftpay_http_request_seconds", "Request latency", ["route"])
PAYMENTS = Counter("swiftpay_payments_total", "Payments accepted")
PAYMENT_ERRORS = Counter("swiftpay_payment_errors_total", "Payments refused or failed", ["reason"])

app = Flask(__name__)


def make_redis():
    return Redis(host=REDIS_HOST, port=REDIS_PORT, password=REDIS_PASSWORD,
                 socket_connect_timeout=1, socket_timeout=1, decode_responses=True)


app.config["REDIS"] = make_redis()


def db():
    return app.config["REDIS"]


def today():
    return dt.datetime.now(BANK_TZ).date().isoformat()


def risk_score(biller, amount):
    """A stand-in fraud-risk check: CPU work that grows with RISK_CHECK_ROUNDS."""
    digest = f"{biller}:{amount}".encode()
    for _ in range(RISK_CHECK_ROUNDS):
        digest = hashlib.sha256(digest).digest()
    return digest[0] % 100


@app.before_request
def start_timer():
    g.start = time.perf_counter()


@app.after_request
def record(response):
    route = request.url_rule.rule if request.url_rule else "unmatched"
    if route != "/metrics":
        REQUESTS.labels(request.method, route, str(response.status_code)).inc()
        LATENCY.labels(route).observe(time.perf_counter() - g.get("start", time.perf_counter()))
    return response


@app.get("/healthz")
def healthz():
    return jsonify(status="alive", pod=POD)


@app.get("/readyz")
def readyz():
    if os.path.exists(MAINTENANCE_FILE):
        return jsonify(status="not ready", reason="maintenance mode", pod=POD), 503
    try:
        db().ping()
    except RedisError as err:
        return jsonify(status="not ready", reason=f"redis: {err.__class__.__name__}", pod=POD), 503
    return jsonify(status="ready", pod=POD)


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), mimetype=CONTENT_TYPE_LATEST)


@app.get("/api/info")
def info():
    return jsonify(bank=BANK_NAME, version=APP_VERSION, pod=POD,
                   redis=f"{REDIS_HOST}:{REDIS_PORT}",
                   redis_auth="password set" if REDIS_PASSWORD else "no password",
                   gateway="configured" if GATEWAY_KEY else "not configured")


@app.get("/api/payments")
def list_payments():
    try:
        rows = db().lrange("payments", 0, 19)
    except RedisError:
        PAYMENT_ERRORS.labels("redis").inc()
        return jsonify(error="payment store unavailable"), 503
    return jsonify([json.loads(r) for r in rows])


@app.post("/api/payments")
def pay():
    body = request.get_json(silent=True) or {}
    biller = str(body.get("biller", "")).strip()
    try:
        amount = round(float(body.get("amount")), 2)
    except (TypeError, ValueError):
        amount = None
    if not biller or amount is None or not 0 < amount <= MAX_AMOUNT:
        PAYMENT_ERRORS.labels("invalid").inc()
        return jsonify(error=f"need a biller and an amount between 0 and {MAX_AMOUNT:.2f}"), 400
    score = risk_score(biller, amount)
    try:
        pid = db().incr("payment:next_id")
        payment = {"id": f"PAY-{pid:06d}", "biller": biller, "amount": amount,
                   "risk": score, "date": today(), "pod": POD, "version": APP_VERSION}
        pipe = db().pipeline()
        pipe.lpush("payments", json.dumps(payment))
        pipe.ltrim("payments", 0, 999)
        pipe.incrbyfloat(f"summary:{today()}:total", amount)
        pipe.incr(f"summary:{today()}:count")
        pipe.execute()
    except RedisError:
        PAYMENT_ERRORS.labels("redis").inc()
        return jsonify(error="payment store unavailable"), 503
    PAYMENTS.inc()
    return jsonify(payment), 201


@app.get("/api/summary")
def summary():
    try:
        total = float(db().get(f"summary:{today()}:total") or 0)
        count = int(db().get(f"summary:{today()}:count") or 0)
    except RedisError:
        PAYMENT_ERRORS.labels("redis").inc()
        return jsonify(error="payment store unavailable"), 503
    return jsonify(date=today(), count=count, total=round(total, 2), pod=POD)


# A slow start, for the startup-probe lab: the process sleeps before it can answer.
time.sleep(float(os.getenv("STARTUP_DELAY_SECONDS", "0")))
