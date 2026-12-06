# SwiftPay — the Open Batch lab app (Weeks 1–4)

A bank's bill-payment service. Learners pay a bill and check that it is listed and that
**today's total is right**: that is the proof of life in every lab.

```
Browser ──► web (nginx-unprivileged, :8080)   /          static page
                │                              /healthz   nginx's own health
                │ /api/*                       
                ▼
          payments-api (Flask + gunicorn, :8080)
                │   /api/payments  GET list · POST pay a bill
                │   /api/summary   today's count and total
                │   /api/info      version, pod, bank name (never a secret)
                │   /healthz       liveness  (no Redis)
                │   /readyz        readiness (pings Redis; 503 in maintenance mode)
                │   /metrics       Prometheus
                ▼ 6379
              redis  (payments list + daily totals)
```

## Lab knobs (environment variables on payments-api)

| Variable | Default | Used for |
|---|---|---|
| `BANK_NAME`, `APP_VERSION`, `BANK_TIMEZONE` | `SwiftPay Bank`, `1.0.0`, `Asia/Kolkata` | ConfigMap lab, rollout labs (version shows in the page footer) |
| `REDIS_HOST`, `REDIS_PORT`, `REDIS_PASSWORD` | `redis`, `6379`, none | Service DNS, Secret labs |
| `GATEWAY_KEY` | none | Secret lab: `/api/info` says `configured`, never the value |
| `STARTUP_DELAY_SECONDS` | `0` | startup-probe lab (slow boot) |
| `RISK_CHECK_ROUNDS` | `2000` | CPU per payment (fraud-risk check) for the HPA lab |
| `MAINTENANCE_FILE` | `/tmp/maintenance` | `kubectl exec … touch /tmp/maintenance` makes a replica unready |

## Images

- `api/Dockerfile`: multi-stage; the unit tests run in stage 1; runs as uid 10001 on port 8080;
  gunicorn with 1 worker + 4 threads, so the Prometheus counters are per Pod (scale with replicas).
- `web/Dockerfile`: `nginxinc/nginx-unprivileged`, uid 101, port 8080; `API_UPSTREAM` sets the API Service.
- Redis: `redis:8.10.3-alpine`.

Versions checked 2026-11-16 (PyPI, Docker Hub): flask 3.1.3, redis-py 8.1.0, gunicorn 27.0.1,
prometheus-client 0.26.0, tzdata 2026.6, pytest 9.2.0, fakeredis 2.40.0, python 3.14.10-slim,
nginx-unprivileged 1.30.6-alpine (stable), redis 8.10.3-alpine.

## Tests

```bash
cd api
pip install -r requirements.txt pytest==9.2.0 fakeredis==2.40.0
python -m pytest -q
```

## Delivery (Week 4)

- `VERSION`: the application version; the pipeline tags an image `<VERSION>-<commit short ID>`.
- `.gitlab-ci.yml` (GitLab CI, runner with the tag `swiftpay-lab`, shell executor) and
  `.github/workflows/ci.yml` (GitHub Actions): test, build, scan with Trivy (HIGH or CRITICAL with a
  fix fails), publish to Docker Hub. Both need `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN`.
- This folder is the **starter** of Day 16 (tag `day16-starter` of `github.com/vishwaaws22/k8s-repo`):
  its `api/Dockerfile` is the one of Weeks 1–3 and does not pass the scan. The fix is part of the lab.
