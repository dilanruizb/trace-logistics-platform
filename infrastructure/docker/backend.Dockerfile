# syntax=docker/dockerfile:1
# TRACE backend image. Build context: ./backend
#   docker build -f infrastructure/docker/backend.Dockerfile --target dev  backend
#   docker build -f infrastructure/docker/backend.Dockerfile --target prod backend

# ---------------------------------------------------------------------------
# base: runtime dependencies only
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    FLASK_APP=run

WORKDIR /app

# El secreto opcional "ca_cert" permite confiar en la CA de un proxy corporativo sin
# incorporarla a la imagen:  docker build --secret id=ca_cert,src=/ruta/ca.crt ...
COPY requirements.txt ./
RUN --mount=type=secret,id=ca_cert,required=false \
    if [ -f /run/secrets/ca_cert ]; then export PIP_CERT=/run/secrets/ca_cert; fi \
    && pip install -r requirements.txt

EXPOSE 5000

# ---------------------------------------------------------------------------
# dev: adds test/lint tooling; source is bind-mounted by compose.yaml
# ---------------------------------------------------------------------------
FROM base AS dev

COPY requirements-dev.txt ./
RUN --mount=type=secret,id=ca_cert,required=false \
    if [ -f /run/secrets/ca_cert ]; then export PIP_CERT=/run/secrets/ca_cert; fi \
    && pip install -r requirements-dev.txt

COPY . .

CMD ["flask", "--app", "run", "run", "--host", "0.0.0.0", "--port", "5000", "--debug"]

# ---------------------------------------------------------------------------
# prod: application code only, non-root, gunicorn
# ---------------------------------------------------------------------------
FROM base AS prod

ENV APP_ENV=production

RUN groupadd --system --gid 10001 trace \
    && useradd --system --uid 10001 --gid trace --create-home --home-dir /home/trace --shell /usr/sbin/nologin trace

COPY --chown=trace:trace app ./app
COPY --chown=trace:trace migrations ./migrations
COPY --chown=trace:trace run.py ./

USER trace

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:5000/api/v1/health', timeout=4).status==200 else 1)"]

CMD ["gunicorn", "-w", "3", "-b", "0.0.0.0:5000", "--access-logfile", "-", "run:app"]
