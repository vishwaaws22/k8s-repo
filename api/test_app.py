"""Unit tests for the SwiftPay API, with an in-memory Redis (fakeredis)."""
import fakeredis
import pytest
from redis import RedisError

import app as swiftpay


@pytest.fixture
def client(tmp_path, monkeypatch):
    swiftpay.app.config["REDIS"] = fakeredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(swiftpay, "MAINTENANCE_FILE", str(tmp_path / "maintenance"))
    monkeypatch.setattr(swiftpay, "RISK_CHECK_ROUNDS", 10)
    return swiftpay.app.test_client()


def test_healthz_does_not_need_redis(client):
    class Down:
        def ping(self):
            raise RedisError("down")
    swiftpay.app.config["REDIS"] = Down()
    assert client.get("/healthz").status_code == 200
    assert client.get("/readyz").status_code == 503


def test_ready_and_maintenance(client, tmp_path):
    assert client.get("/readyz").get_json()["status"] == "ready"
    (tmp_path / "maintenance").write_text("on")
    r = client.get("/readyz")
    assert r.status_code == 503 and r.get_json()["reason"] == "maintenance mode"


def test_pay_list_and_summary(client):
    r = client.post("/api/payments", json={"biller": "City Electricity", "amount": 1250.5})
    assert r.status_code == 201 and r.get_json()["id"] == "PAY-000001"
    client.post("/api/payments", json={"biller": "Mobile Recharge", "amount": 299})
    rows = client.get("/api/payments").get_json()
    assert [p["biller"] for p in rows] == ["Mobile Recharge", "City Electricity"]
    s = client.get("/api/summary").get_json()
    assert s["count"] == 2 and s["total"] == 1549.5


@pytest.mark.parametrize("body", [{}, {"biller": "x"}, {"biller": "x", "amount": -5},
                                  {"biller": "x", "amount": "abc"}, {"biller": "", "amount": 10},
                                  {"biller": "x", "amount": 100000.01}])
def test_bad_payments_refused(client, body):
    assert client.post("/api/payments", json=body).status_code == 400


def test_info_never_shows_secrets(client, monkeypatch):
    monkeypatch.setattr(swiftpay, "GATEWAY_KEY", "sk_live_123")
    monkeypatch.setattr(swiftpay, "REDIS_PASSWORD", "s3cret")
    body = client.get("/api/info").get_data(as_text=True)
    assert "sk_live_123" not in body and "s3cret" not in body
    assert "configured" in body and "password set" in body


def test_metrics_count_payments(client):
    client.post("/api/payments", json={"biller": "Water Board", "amount": 100})
    text = client.get("/metrics").get_data(as_text=True)
    assert "swiftpay_payments_total" in text and "swiftpay_http_requests_total" in text


def test_today_uses_bank_timezone(monkeypatch):
    import datetime as dt
    from zoneinfo import ZoneInfo
    monkeypatch.setattr(swiftpay, "BANK_TZ", ZoneInfo("Asia/Kolkata"))
    assert swiftpay.today() == dt.datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()


def test_missing_required_setting_stops_start():
    import os
    import subprocess
    import sys
    env = dict(os.environ, REQUIRED_SETTINGS="SETTLEMENT_URL", APP_VERSION="1.2.0")
    env.pop("SETTLEMENT_URL", None)
    r = subprocess.run([sys.executable, "-c", "import app"], env=env, capture_output=True, text=True)
    assert r.returncode == 3 and "missing required setting(s): SETTLEMENT_URL" in r.stderr
    env["SETTLEMENT_URL"] = "https://settlement.example"
    assert subprocess.run([sys.executable, "-c", "import app"], env=env).returncode == 0


def test_redis_port_accepts_kubernetes_service_link():
    import os
    import subprocess
    import sys
    env = dict(os.environ, REDIS_PORT="tcp://10.43.31.145:6379")
    r = subprocess.run([sys.executable, "-c", "import app; print(app.REDIS_PORT)"], env=env,
                       capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.strip() == "6379", r.stderr
