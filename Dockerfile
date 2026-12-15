# llmproxy proxy server image (Task #0014, docker compose deployment).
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
# build step and reads its version from llmproxy.__version__ (no install needed).
COPY src ./src
ENV PYTHONPATH=/app/src \
    LLMPROXY_DATA_DIR=/data

USER llmproxy
EXPOSE 8000

# Liveness via the unauthenticated /health endpoint (REQ-003 surface).
# No curl/wget installed in the runtime image (MAInu BeST docker.md).
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import sys,urllib.request; r=urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4); sys.exit(0 if r.status == 200 else 1)"]

# Bind all interfaces inside the container; the published port is mapped in
# docker-compose.yml. Management token: LLMPROXY_MANAGEMENT_TOKEN env (ADR-0002).
# Task #0016: --web-port == --port runs the SHARED-PORT mode (one server,
# full surface; the Web UI is reachable at /webui, /ui and / on the single
# published port) - the container runs as non-root and cannot bind port 80.
CMD ["python", "-m", "llmproxy", "serve", "--host", "0.0.0.0", "--port", "8000", "--web-port", "8000"]
