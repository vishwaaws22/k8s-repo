# SwiftPay payments API. Stage 1 installs and tests; stage 2 ships only what runs.
FROM python:3.14.10-slim AS build
WORKDIR /app
RUN python -m venv /opt/venv
COPY requirements.txt .
RUN /opt/venv/bin/pip install --no-cache-dir -r requirements.txt
COPY app.py test_app.py ./
RUN pip install --no-cache-dir pytest==9.2.0 fakeredis==2.40.0 -r requirements.txt \
 && python -m pytest -q

FROM python:3.14.10-slim
# docker build --build-arg APP_VERSION=1.1.0 [--build-arg REQUIRED_SETTINGS=SETTLEMENT_URL]
ARG APP_VERSION=1.0.0
ARG REQUIRED_SETTINGS=""
ENV APP_VERSION=${APP_VERSION} REQUIRED_SETTINGS=${REQUIRED_SETTINGS}
WORKDIR /app
COPY --from=build /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH" PYTHONUNBUFFERED=1
COPY app.py ./
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*
RUN /opt/venv/bin/python -m pip uninstall -y pip && /usr/local/bin/python -m pip uninstall -y pip
# numeric non-root user, so a restricted Pod Security policy accepts it later (Week 3)
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin swiftpay
USER 10001
EXPOSE 8080
# one process (threads for concurrency): the Prometheus counters stay correct; scale with replicas.
# --no-control-socket: gunicorn 27 otherwise writes ~/.gunicorn/gunicorn.ctl, and this user has no home
# (and the root filesystem becomes read-only in Week 3).
CMD ["gunicorn", "--bind", "0.0.0.0:8080", "--workers", "1", "--threads", "4", "--no-control-socket", "--access-logfile", "-", "app:app"]
