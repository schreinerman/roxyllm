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

# HOST-published proxy port (default 8000). The base Compose file maps it to
# container port 8000 and deliberately does NOT pass LLMPROXY_PORT to the
# container; the container proxy listener remains 8000.
LLMPROXY_PORT=8000

# CONTAINER-side WebUI listener port. Empty in base Compose means 8000, so
# the default proxy/WebUI/bridge listeners share the container listener.
# The local default of 80 does not apply to this Compose environment.
LLMPROXY_WEB_PORT=

# HOST-side WebUI publication (default 8080), mapped to LLMPROXY_WEB_PORT
# inside the container. Use a different unprivileged container port for a
# separate WebUI listener; host and container ports are not interchangeable.
LLMPROXY_WEB_PUBLISH=

# Optional dedicated bridge listener (CONTAINER side) and its HOST
# publication. The base Compose file does not publish an additional bridge
# port and does NOT auto-load docker-compose.bridge.yml. To use that override,
# set BOTH variables; for example 8001/8081 maps host 8081 -> container 8001.
LLMPROXY_BRIDGE_PORT=
LLMPROXY_BRIDGE_PUBLISH=

# Optional exact normalized Host-header hostname and client-IP allowlists.
# Empty/unset lists allow all; when both are set they are ANDed. Rejected HTTP
# requests answer 403 and rejected WebSockets close with application code 4403.
LLMPROXY_ALLOWED_HOSTNAMES=
LLMPROXY_ALLOWED_IPS=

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

- Image `llmproxy:0.1.0` (container image tag, independent of the RoxyLLM
  package version) from `python:3.13-slim`, runs as the non-root user
  `llmproxy`, with a `/health` healthcheck and resource limits
  (512 MB / 1 CPU, `no-new-privileges`).
- The base Compose mappings are host `LLMPROXY_PORT` (default 8000) ->
  container proxy port 8000, and host `LLMPROXY_WEB_PUBLISH` (default 8080) ->
  container `LLMPROXY_WEB_PORT` (default 8000). With the defaults, the
  container proxy, WebUI and bridge share one `0.0.0.0:8000` listener, and the
  same app is published on host ports 8000 and 8080. The Web UI is at `/webui`;
  `/` and `/ui` forward there.
- For a separate WebUI listener, set an unprivileged container port such as
  `LLMPROXY_WEB_PORT=8080` and a host publication such as
  `LLMPROXY_WEB_PUBLISH=80`. This maps host port 80 -> container port 8080;
  the proxy remains host 8000 -> container 8000.
- A dedicated bridge listener is not published by the base file. To publish
  one, set both `LLMPROXY_BRIDGE_PORT` (container) and
  `LLMPROXY_BRIDGE_PUBLISH` (host), then load the optional override explicitly:

  ```bash
  LLMPROXY_BRIDGE_PORT=8001 LLMPROXY_BRIDGE_PUBLISH=8081 \
    docker compose -f docker-compose.yml -f docker-compose.bridge.yml up -d --build
  ```

  This maps host 8081 -> container 8001. The bridge client still dials out;
  without this publication (or sharing an existing reachable listener), a
  dedicated server-side bridge listener is not reachable from outside.
  `bridge_url` uses the container listener port, not `LLMPROXY_BRIDGE_PUBLISH`;
  when the host mapping differs, use the published host URL for `-u`.
- Keep every HOST publication value distinct. Changing only a container port
  does not resolve a host-port collision.
- Allowlists also protect `/health`. The container probe uses Host and client
  IP `127.0.0.1`; include those values in the allowlists or deliberately
  override the healthcheck instead of silently disabling the network boundary.
- Persistent data lives in the named volume `llmproxy-data` (mounted at
  `/data` = `LLMPROXY_DATA_DIR`): `config.json` + `secrets.json` survive
  container rebuilds and `docker compose down`.
- The management token comes only from `.env` - never from the compose file.

## 4 Verify

With the default `.env` values:

```bash
curl http://localhost:8000/health          # {"status":"ok"}
curl http://localhost:8080/webui           # Web UI on the second host mapping
curl http://localhost:8000/.well-known/security.txt   # your CVD contact (404 if unset)
```

Open `http://localhost:8080/webui` in a browser (`/` and `/ui` forward
there) and log in with your `LLMPROXY_MANAGEMENT_TOKEN`. For a split
configuration, use the HOST value `LLMPROXY_WEB_PUBLISH` in the browser URL;
`LLMPROXY_WEB_PORT` is the container-side listener port, not a host URL port.

## 5 Register a Provider

The container reaches providers by its own network view - `127.0.0.1` inside
the container is the CONTAINER, not your host. Use the host's address (e.g.
`http://host.docker.internal:8001` on Docker Desktop, the host LAN IP on
Linux) or register a **bridge** instead. The bridge machine needs no inbound
port, but a dedicated server-side bridge listener must still be reachable or
published unless it shares an existing listener - see
[bridge.md](bridge.md).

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
| Port already in use on the host | Change the relevant HOST publication: `LLMPROXY_PORT`, `LLMPROXY_WEB_PUBLISH` or `LLMPROXY_BRIDGE_PUBLISH` |
| Bridge cannot connect to a dedicated listener | Publish `LLMPROXY_BRIDGE_PUBLISH` with the explicit override, or make the bridge share a reachable listener |
| HTTP 403 or WebSocket close 4403 | Check the exact hostname/client-IP allowlists in `.env`; empty lists allow all |
| Web UI locked (all requests 401) | Log in with the management token from `.env`; without a token the management surface stays closed by design |
