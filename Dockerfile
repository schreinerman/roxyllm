# RoxyLLM proxy server image (Task #0014, Task #0079, docker compose deployment).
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
# EXPOSE is informational only. Publish the WebUI and bridge listeners
# separately when they use ports other than the proxy port.
EXPOSE 8000

# Liveness via the unauthenticated /health endpoint (REQ-003 surface).
# No curl/wget installed in the runtime image (MAInu BeST docker.md).
# The probe port follows LLMPROXY_PORT (Task #0035) so an environment
# reassignment of the proxy port does not fake a dead container. Allowlists
# also protect /health; include the loopback probe or override it deliberately.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import os,sys,urllib.request; p=(os.environ.get('LLMPROXY_PORT') or '8000').strip() or '8000'; r=urllib.request.Request(f'http://127.0.0.1:{p}/health', headers={'Host': '127.0.0.1'}); response=urllib.request.urlopen(r, timeout=4); sys.exit(0 if response.status == 200 else 1)"]

# Bind all interfaces inside the container; published ports are mapped in
# docker-compose.yml. Management token: LLMPROXY_MANAGEMENT_TOKEN env (ADR-0002).
# Task #0079: proxy, WebUI and bridge have independent bind hosts/ports.
# The image defaults all three to 0.0.0.0 and uses the proxy port for the
# WebUI and bridge unless their variables are set. Thus the default is one
# shared listener; set LLMPROXY_WEB_PORT and/or LLMPROXY_BRIDGE_PORT to
# unprivileged distinct values for independent listeners. Compose keeps its
# proxy container port at 8000 and treats LLMPROXY_PORT as host-only; direct
# image runs can instead use LLMPROXY_PORT for the container proxy port.
# The nested :- expansions also cover EMPTY environment values. "exec" keeps
# python the signal target (docker stop).
CMD exec python -m roxyllm serve --host 0.0.0.0 --port "${LLMPROXY_PORT:-8000}" --web-host 0.0.0.0 --web-port "${LLMPROXY_WEB_PORT:-${LLMPROXY_PORT:-8000}}" --bridge-host 0.0.0.0 --bridge-port "${LLMPROXY_BRIDGE_PORT:-${LLMPROXY_PORT:-8000}}"
