# llmproxy

A proxy in front of heterogeneous LLM providers (oMLX, ollama, mtplx, vmlx,
llama.cpp, lm-studio, vllm, ...) that authenticates clients with its own keys,
maps each key to an account with a selected provider/model set, forwards
requests with the registered provider credentials, and exports ready-to-use
`openconfig.json` client configurations.

## Prerequisites

- Python 3.11 or newer (`python3`)
- git
- For the local security check (pre-push hook): Docker

## Installation

```bash
bash install.sh
```

Creates `.venv/`, installs all pinned dependencies from
`requirements.txt` / `requirements-dev.txt` (the only supported installation
path - MAInu Hard Rule #5) and activates the git pre-push security hook
(governance STD-006).

## Install as a Python package

The project is a standard `pyproject.toml` package (`llmproxy`). Two ways to
get it:

**Source download**

```bash
git clone https://github.com/schreinerman/roxyllm.git
cd llm-proxy
# or download an archive: GitLab page > Code > Download source code (tar.gz/zip)
```

**Install the package**

```bash
python3 -m venv .venv && source .venv/bin/activate   # macOS/Linux
pip install .                                        # from the downloaded source
# or directly from the repository:
pip install "git+https://github.com/schreinerman/roxyllm.git"
```

This installs the `llmproxy` package plus its console scripts:

```bash
llmproxy --version          # proxy / management CLI
llmproxy serve --port 8000  # start the proxy
llm-proxy-bridge --help     # bridge CLI for local providers (Task #0015)
```

To build distributable wheels/sdists yourself: `pip install build &&
python -m build` (artifacts land in `dist/`).

## Build

```bash
bash build.sh
```

Byte-compiles all sources under `src/`.

## Run

```bash
bash run.sh                      # prints the version
bash run.sh --version
bash run.sh serve --port 8000    # proxy surface on 127.0.0.1:8000, Web UI on :80 (defaults)
```

### Ports (Task #0016)

`serve` runs the two surfaces on **different ports**:

| Surface | Flags | Default | Endpoints |
|---|---|---|---|
| Proxy (clients) | `--host` / `--port` | `127.0.0.1:8000` | `/v1/models`, `/v1/chat/completions`, `/openconfig.json`, `/health`, `WS /bridge` |
| Web interface (operators) | `--web-host` / `--web-port` | `127.0.0.1:80` | Web UI at `/`, `/ui`, `/webui`, management API `/api/v1/*`, `/health`, `/openconfig.json` (baseURL points at the proxy port) |

Both servers run in ONE process over one shared service container (stores,
caches, live bridge connections). When both ports are equal
(`--web-port` == `--port`), a single server runs the full surface and the
Web UI is additionally reachable at `/webui` (shared-port mode - used by
the web preview and the Docker image, which expose one port). Binding port
80 needs root/admin rights - use `--web-port <free>` otherwise.

```bash
bash run.sh serve --port 8000 --web-port 8080   # proxy :8000, Web UI :8080
bash run.sh serve --port 8000 --web-port 8000   # shared-port mode (one server)
```

### Managing accounts and proxy keys

```bash
bash run.sh provider add --type vllm --name Local --base-url http://127.0.0.1:8001 \
  --credential-env MY_PROVIDER_KEY        # provider credentials: env/stdin only, never argv
bash run.sh model scan <provider_id>      # discover + store the provider's models
bash run.sh account add --name team-a --provider-id <provider_id> [--model-ref <pid>/<mid> ...]
bash run.sh key add <account_id> --label client-a   # prints the generated key ONCE (hash-only storage)
```

### Bridging a local LLM provider (Task #0015, ADR-0003)

Local providers behind NAT/firewall (laptop, home server) connect OUTBOUND to
the proxy with a one-time bridge token - no inbound port, and the channel is
encrypted (`wss://`) whenever the proxy URL is https:

```bash
bash run.sh bridge add --label laptop                 # prints the token ONCE (hash-only storage)
# on the machine running the local provider:
.venv/bin/llm-proxy-bridge -u https://proxy.example.com -t <bridge-token> -p http://127.0.0.1:8000/
#   prefer --token-env VAR over -t (argv is world-readable); the token is never logged
bash run.sh bridge list                               # token records + live status (no token material)
bash run.sh bridge revoke <token_id>                  # revocation; a live bridge is answered 503
```

The bridged provider is a first-class provider (`bridge-<token_id>`, type
`bridge`): scan its models with `model scan <provider_id>`, select it in
accounts, and serve it like any other provider. Nothing but the requests the
proxy constructs travels through the bridge - no client proxy key, no provider
credential, no bridge token reaches the local provider. The `WS /bridge`
protocol is documented in `src/llmproxy/bridge/server.py` (a WebSocket upgrade
is not an HTTP operation, so it is not part of the OpenAPI contract).

### Proxy endpoints (contract: `openapi/llmproxy.yaml`)

- `GET /health` — liveness, no authentication.
- `GET /v1/models` — `Authorization: Bearer <proxy key>`; the account's reachable models.
- `POST /v1/chat/completions` — `Authorization: Bearer <proxy key>`; body `model` is
  `<provider_id>/<model_id>` or a bare model id that is unique inside the account's
  selection (Task #0019, ADR-0004); forwarded to the provider with the registered provider
  credential. The client key is never forwarded; models outside the account's
  selection are rejected.
- `GET /openconfig.json` — `Authorization: Bearer <proxy key>`; downloads a ready-to-use
  opencode config (opencode config format, `$schema: https://opencode.ai/config.json`):
  the proxy baseURL, the client's own proxy key, and all models of the account with their
  parameters (modalities, attachment, context/output limits) plus a default `model` entry.

The Web interface (web port, Task #0016) additionally serves the operator surface:
the Web UI shell (`GET /`, `GET /ui`, `GET /webui` — self-contained page, no
credentials needed) and the management API `/api/v1/*` (`Authorization: Bearer
<management token>`, ADR-0002) for providers, models, accounts, proxy keys and
bridge tokens. The contract describes the union of both surfaces.

## Deployment (Docker Compose)

The proxy ships as a docker compose stack for test/production servers:

```bash
cp .env.example .env      # set LLMPROXY_MANAGEMENT_TOKEN (required, ADR-0002)
docker compose up -d --build
```

- `Dockerfile` — python:3.13-slim, non-root user `llmproxy`, `/health`
  healthcheck, data dir `/data`.
- `docker-compose.yml` — named volume `llmproxy-data` for the persistent
  storage, port from `LLMPROXY_PORT` (default 8000), management token only
  from `.env` (never in the compose file), resource limits +
  `no-new-privileges`.
- `dockerize.sh` — generic multi-arch build & publish (MAInu BeST).

## Test

```bash
source .venv/bin/activate
python -m pytest
```

## Lint

```bash
source .venv/bin/activate
python -m ruff check .
```

## Project layout

```
src/llmproxy/          application package
  storage/             persistent storage + data models (REQ-001..REQ-005 foundation)
  providers/           provider registry, adapter contract, seven built-in adapters
  discovery/           model discovery + manual parameter capture
  accounts/            account + proxy key management (hash-only key storage)
  bridge/              provider bridge: token service, WS /bridge endpoint,
                       relay transport, llm-proxy-bridge CLI (Task #0015)
  proxy/               FastAPI HTTP surfaces: proxy (auth, accounts, forwarding)
                       + web interface (Web UI, management API) on separate
                       ports (Task #0016)
openapi/               OpenAPI 3.1 contract of the HTTP surface (contract-first, P-002)
tests/                 pytest test suite
scripts/               project helper scripts (security check, web preview)
.github/workflows/     GitHub Actions CI/CD (DevSecOps, governance STD-003/005)
.gitlab-ci.yml         GitLab CI/CD
azure-pipelines.yml    Azure DevOps pipeline
```

## Pipelines

All three pipelines run lint, unit tests, build, dependency audit, secret
scan (gitleaks), SAST (semgrep), SBOM generation (CycloneDX) + dependency
scan (grype) and IaC scan (trivy) as DevSecOps pipelines (STD-005).
