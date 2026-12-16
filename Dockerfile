# RoxyLLM proxy server image (Task #0014, docker compose deployment).
# Base image pinned by version (MAInu BeST docker.md); Python 3.13 matches
# the development/test runtime (PROJECT.md > Tech Stack).
FROM python:3.13-slim

# Non-root runtime user (MAInu BeST docker.md, STD-001/STD-004 least privilege).
RUN groupadd -r llmproxy && useradd -r -g llmproxy -d /data llmproxy \
    && mkdir -p /data && chown llmproxy:llmproxy /data

WORKDIR /app

# Dependencies first: least-frequently-changed layer before source code
# (MAInu BeST docker.md). All pins come from requirements.txt.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Application package. Run from source via PYTHONPATH - the package has no
# build step and reads its version from roxyllm.__version__ (no install needed).
COPY src ./src
ENV PYTHONPATH=/app/src \
    LLMPROXY_DATA_DIR=/data

USER llmproxy
EXPOSE 8000

# Liveness via the unauthenticated /health endpoint (REQ-003 surface).
# No curl/wget installed in the runtime image (MAInu BeST docker.md).
# The probe port follows LLMPROXY_PORT (Task #0035) so an environment
# reassignment of the proxy port does not fake a dead container.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import os,sys,urllib.request; p=(os.environ.get('LLMPROXY_PORT') or '8000').strip() or '8000'; r=urllib.request.urlopen(f'http://127.0.0.1:{p}/health', timeout=4); sys.exit(0 if r.status == 200 else 1)"]

# Bind all interfaces inside the container; the published port is mapped in
# docker-compose.yml. Management token: LLMPROXY_MANAGEMENT_TOKEN env (ADR-0002).
# Task #0016/#0035: the proxy port resolves from LLMPROXY_PORT inside serve
# (default 8000). The web port defaults to 8000 here (the container runs as
# non-root and cannot bind port 80): --web-port == --port runs the
# SHARED-PORT mode (ONE server, Web UI at /webui; / and /ui forward there;
# --web-host is ignored). Set LLMPROXY_WEB_PORT to a DIFFERENT unprivileged
# value (env file / compose environment) for SPLIT-PORT mode and publish it
# in docker-compose.yml (host port LLMPROXY_WEB_PUBLISH, e.g. 80 -> 8080).
# --web-host 0.0.0.0 is REQUIRED in split-port mode: the web interface's
# default bind is loopback-only, which the container's port mapping cannot
# reach. The ${LLMPROXY_WEB_PORT:-8000} expansion also covers an EMPTY
# variable (an --env-file line "LLMPROXY_WEB_PORT=" would otherwise reach
# serve empty and fall back to port 80). "exec" keeps python the signal
# target (docker stop).
CMD exec python -m roxyllm serve --host 0.0.0.0 --web-host 0.0.0.0 --web-port "${LLMPROXY_WEB_PORT:-8000}"
