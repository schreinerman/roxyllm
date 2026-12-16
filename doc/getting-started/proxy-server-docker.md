# Getting Started: RoxyLLM Proxy Server with Docker

| Version | Date | Author |
|---|---|---|
| 0.1 (RoxyLLM 0.2.0) | 2026-12-16 | RoxyLLM project (MAInu agent, Task #0029) |

This guide starts the RoxyLLM proxy server with the included Docker Compose
stack. For the local Python-only route see
[proxy-server-local.md](proxy-server-local.md).

## 1 Prerequisites

- Docker Engine with the Compose plugin (`docker compose version`)
- The project source (git clone or source archive) - the build context
  contains `Dockerfile` and `docker-compose.yml`
- A reachable LLM provider to register afterwards

## 2 Configure the Environment

```bash
cd <project-folder>            # the folder with Dockerfile / docker-compose.yml
cp .env.example .env
```

Edit `.env` (never commit it):

```ini
# Operator management token for the Web UI and /api/v1/* - REQUIRED.
# Without it the compose stack fails fast; at runtime every management
# request would answer 401 (secure by default).
LLMPROXY_MANAGEMENT_TOKEN=<generate, e.g.:
  python3 -c "import secrets; print(secrets.token_urlsafe(32))">

# Host port the proxy is published on (default 8000):
LLMPROXY_PORT=8000

# Web interface port inside the container (Task #0035, default 8000 =
# shared-port mode: the Web UI is served at /webui and / + /ui forward
# there). Set a DIFFERENT value for split-port mode (Web UI on its own
# port) and publish it in docker-compose.yml (ports section).
LLMPROXY_WEB_PORT=

# security.txt (Task #0040, RFC 9116 / EU CRA Art. 13): RoxyLLM serves
# YOUR vulnerability disclosure contact at /.well-known/security.txt
# (alias /security.txt). LLMPROXY_SECURITY_CONTACT is REQUIRED
# (mailto:/https:/callto: URI); empty = the endpoint answers 404 -
# RoxyLLM never invents disclosure data. The manufacturer's CVD for the
# RoxyLLM product is doc/security/cvd-policy.md (info@io-expert.com).
LLMPROXY_SECURITY_CONTACT=mailto:security@example.org
LLMPROXY_SECURITY_EXPIRES=2027-12-31T23:59:59Z
# Optional further fields: LLMPROXY_SECURITY_ENCRYPTION, _POLICY,
# _ACKNOWLEDGMENTS, _CANONICAL, _LANGUAGES (see .env.example).
```

## 3 Build and Start

```bash
docker compose up -d --build
docker compose ps              # container "llmproxy", status healthy
docker compose logs -f llmproxy
```

What the stack does:

- Image `llmproxy:0.1.0` from `python:3.13-slim`, runs as the non-root user
  `llmproxy`, with a `/health` healthcheck and resource limits
  (512 MB / 1 CPU, `no-new-privileges`).
- Runs in **shared-port mode** (one server on the single published port):
  the Web UI is served at `/webui` and `/` + `/ui` forward there
  (Task #0035). Set `LLMPROXY_WEB_PORT` to a different value in `.env`
  for split-port mode and publish that port in `docker-compose.yml`.
- Persistent data lives in the named volume `llmproxy-data` (mounted at
  `/data` = `LLMPROXY_DATA_DIR`): `config.json` + `secrets.json` survive
  container rebuilds and `docker compose down`.
- The management token comes only from `.env` - never from the compose file.

## 4 Verify

```bash
curl http://localhost:8000/health          # {"status":"ok"}
curl http://localhost:8000/.well-known/security.txt   # your CVD contact (404 if LLMPROXY_SECURITY_CONTACT is unset)
```

Open `http://localhost:8000/webui` in a browser (`/` and `/ui` forward
there) and log in with your `LLMPROXY_MANAGEMENT_TOKEN`.

## 5 Register a Provider

The container reaches providers by its own network view - `127.0.0.1` inside
the container is the CONTAINER, not your host. Use the host's address (e.g.
`http://host.docker.internal:8001` on Docker Desktop, the host LAN IP on
Linux) or register a **bridge** instead (no inbound port needed at all -
see [bridge.md](bridge.md)).

Manage providers, accounts and keys through the Web UI, or via the CLI
against the running container:

```bash
docker compose exec llmproxy python -m roxyllm provider list
docker compose exec llmproxy python -m roxyllm provider add --type vllm \
  --name Local --base-url http://host.docker.internal:8001 \
  --credential-env PROVIDER_KEY
# (PROVIDER_KEY must be set in the container environment, or use
#  --credential-stdin and pipe the value in)
docker compose exec llmproxy python -m roxyllm model scan <provider_id>
```

The usual flow (scan models, create account, create key - printed once) is
described in [proxy-server-local.md, steps 4-5](proxy-server-local.md).

## 6 Operate

```bash
# Stop (data volume is kept):
docker compose down

# Start again:
docker compose up -d

# Update to new code (keeps .env and the data volume):
git pull
docker compose up -d --build

# Backup of the persistent data (named volume llmproxy-data):
docker run --rm -v llmproxy_llmproxy-data:/data -v "$PWD":/backup \
  alpine tar czf /backup/roxyllm-data.tar.gz -C /data .
```

Note: the volume name is prefixed with the compose project name (`llmproxy`,
set in `docker-compose.yml`) - check with `docker volume ls`.

## 7 Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `set LLMPROXY_MANAGEMENT_TOKEN in .env` at startup | The token is missing in `.env` (fail-fast by design) |
| Container unhealthy | `docker compose logs llmproxy`; check the `/health` probe and the bind (the container binds `0.0.0.0:8000` internally) |
| Provider unreachable from the container | Use the host's reachable address (not `127.0.0.1`) or a bridge - see step 5 |
| Port already in use on the host | Change `LLMPROXY_PORT` in `.env` |
| Web UI locked (all requests 401) | Log in with the management token from `.env`; without a token the management surface stays closed by design |
