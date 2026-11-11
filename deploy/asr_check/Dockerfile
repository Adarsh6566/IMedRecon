# (imrbench is excluded from images by .dockerignore: the check mounts it read-only.)
# The worker image plus the speech layer, for the container ASR check only (NOT a deployment image: Day 7b evidence). Build the worker first:
#   docker build -f deploy/Dockerfile --target worker -t imedrecon-worker:asr .
#   docker build -f deploy/asr_check/Dockerfile --build-arg BASE=imedrecon-worker:asr -t imedrecon-worker-asr .
ARG BASE=imedrecon-worker:asr
FROM ${BASE}
USER root
COPY requirements/ci.txt requirements/engines.txt /tmp/req/
RUN pip install -r /tmp/req/engines.txt && rm -rf /tmp/req
COPY deploy/asr_check/check.py deploy/asr_check/asrcheck_child.py deploy/asr_check/model-pin.json /opt/asrcheck/
RUN chmod -R a+rX /opt/asrcheck
ENV PYTHONPATH=/app:/app/src
USER 10001:10001
ENTRYPOINT ["python", "/opt/asrcheck/check.py"]
