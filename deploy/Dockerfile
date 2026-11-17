# syntax=docker/dockerfile:1
# One Dockerfile, four targets: web, worker, proxy, db. Build context is the repository root:
#   docker build -f deploy/Dockerfile --target web .
# The web image holds NO image/PDF/audio decoder and NO intelligence package: an uploaded file is never opened by the internet-facing process.
# The worker image holds Ghostscript, Tesseract (+ English data) and the intelligence package (src/imedrecon) and nothing that serves HTTP.
ARG PYTHON_IMAGE=python:3.11-slim-bookworm
ARG NGINX_IMAGE=nginxinc/nginx-unprivileged:1.27-alpine
ARG POSTGRES_IMAGE=postgres:16

FROM ${PYTHON_IMAGE} AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN groupadd --gid 10001 app \
 && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin app \
 && mkdir -p /app /data /scratch && chown app:app /data /scratch
WORKDIR /app
ENTRYPOINT ["/app/deploy/entrypoint.sh"]

# ------------------------------------------------------------------ web
FROM base AS web
COPY requirements/web.txt requirements/prod.txt /tmp/req/
RUN pip install -r /tmp/req/web.txt -r /tmp/req/prod.txt && rm -rf /tmp/req
COPY manage.py /app/manage.py
COPY clinixmr /app/clinixmr
COPY deploy/entrypoint.sh deploy/healthcheck.py /app/deploy/
RUN chmod 0555 /app/deploy/entrypoint.sh \
 && DJANGO_SECRET_KEY=build-time-only CLINIXMR_SETTINGS=clinixmr.settings.test python manage.py collectstatic --noinput >/dev/null \
 && chmod -R a+rX /app/staticfiles
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=3 CMD ["python", "/app/deploy/healthcheck.py"]
CMD ["gunicorn", "clinixmr.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3", "--timeout", "120", "--worker-tmp-dir", "/dev/shm", "--forwarded-allow-ips", "*"]

# ------------------------------------------------------------------ worker
FROM base AS worker
RUN apt-get update && apt-get install -y --no-install-recommends ghostscript tesseract-ocr tesseract-ocr-eng && rm -rf /var/lib/apt/lists/*
COPY requirements/web.txt requirements/ci.txt /tmp/req/
RUN pip install -r /tmp/req/web.txt -r /tmp/req/ci.txt && rm -rf /tmp/req
COPY manage.py /app/manage.py
COPY clinixmr /app/clinixmr
COPY src /app/src
COPY deploy/entrypoint.sh /app/deploy/entrypoint.sh
RUN chmod 0555 /app/deploy/entrypoint.sh
ENV PYTHONPATH=/app/src
USER 10001:10001
CMD ["python", "manage.py", "process_jobs"]

# ------------------------------------------------------------------ worker-asr: the worker plus EXPERIMENTAL speech recognition (pinned libraries, pinned and verified model; see deploy/compose.asr.yaml)
FROM worker AS worker-asr
USER root
COPY requirements/asr.txt /tmp/req/asr.txt
RUN pip install -r /tmp/req/asr.txt && rm -rf /tmp/req
COPY deploy/asr_check/model-pin.json /opt/asr/model-pin.json
COPY deploy/asr/install_model.py /opt/asr/install_model.py
ENV HF_HOME=/opt/asr/hf CLINIXMR_ASR_PIN=/opt/asr/model-pin.json HF_HUB_OFFLINE=1
RUN HF_HUB_OFFLINE=0 python /opt/asr/install_model.py && chmod -R a+rX /opt/asr
USER 10001:10001

# ------------------------------------------------------------------ proxy (TLS termination, static files, request limits)
FROM ${NGINX_IMAGE} AS proxy
COPY --from=web /app/staticfiles /srv/static
COPY deploy/nginx/nginx.conf /etc/nginx/nginx.conf
COPY deploy/nginx/proxy_headers.conf /etc/nginx/proxy_headers.conf

# ------------------------------------------------------------------ db (PostgreSQL with TLS required, roles created at first start)
FROM ${POSTGRES_IMAGE} AS db
COPY deploy/db/pg_hba.conf /etc/postgresql/pg_hba.conf
COPY deploy/db/init-roles.sh /docker-entrypoint-initdb.d/10-roles.sh
COPY deploy/db/entrypoint.sh /usr/local/bin/clinixmr-db-entrypoint.sh
RUN chmod 0555 /usr/local/bin/clinixmr-db-entrypoint.sh /docker-entrypoint-initdb.d/10-roles.sh
ENTRYPOINT ["/usr/local/bin/clinixmr-db-entrypoint.sh"]
