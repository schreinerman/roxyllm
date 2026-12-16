# RoxyLLM

Reverse proxy LLM management for your LLM providers: a proxy in front of
heterogeneous LLM providers (oMLX, ollama, mtplx, vmlx, llama.cpp,
lm-studio, vllm, ...) that authenticates clients with its own keys, maps
each key to an account with a selected provider/model set, forwards
requests with the registered provider credentials, and exports
ready-to-use `openconfig.json` client configurations.

## Documentation

- [Documentation index](doc/README.md) (English)
- [Getting Started: proxy server, local (Python)](doc/getting-started/proxy-server-local.md)
- [Getting Started: proxy server, Docker](doc/getting-started/proxy-server-docker.md)
- [Getting Started: bridge](doc/getting-started/bridge.md)
- [User Guide](doc/user/UserGuide.md)
- [Operations Manual (English)](doc/operations/OperationsManual.md) / [Betriebshandbuch (Deutsch)](doc/operations/Betriebshandbuch.md)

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

The project is a standard `pyproject.toml` package (`roxyllm`; the Python
import package is `roxyllm` too - renamed from `llmproxy` in Task #0026).
Two ways to get it:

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

This installs the `roxyllm` distribution with ONE console script,
`roxyllm` (Task #0026 - the former `llm-proxy` and `llm-proxy-bridge`
commands are now its subcommands):

```bash
roxyllm proxy --version          # proxy / management CLI
roxyllm proxy serve --port 8000  # start the proxy
roxyllm bridge --help            # bridge CLI for local providers (Task #0015)
```

The module entries `python -m roxyllm` (proxy / management) and
`python -m roxyllm.bridge` (bridge) keep working unchanged. The environment
variables keep their `LLMPROXY_` names for deployment compatibility
(`LLMPROXY_DATA_DIR`, `LLMPROXY_MANAGEMENT_TOKEN`, `LLMPROXY_PORT`).

**Install from a prebuilt wheel (.whl)**

Every pipeline build (GitHub Actions, GitLab CI, Azure Pipelines) produces
the wheel `dist/roxyllm-<version>-py3-none-any.whl` as a build artefact
(`python-wheel` in GitHub Actions / Azure Pipelines, job artefact in
GitLab CI). The wheel is **pure Python** (`py3-none-any`): ONE file
installs on **every architecture and OS** (Linux x86_64/aarch64, macOS,
Windows) that runs Python >= 3.11 - there is nothing architecture-specific
in the package.

Download the artefact (or build it yourself with `bash build.sh`), then
install it into a virtual environment:

```bash
# macOS / Linux
python3 -m venv .venv && source .venv/bin/activate
pip install roxyllm-0.2.0-py3-none-any.whl

# Windows (PowerShell / cmd)
py -m venv .venv && .venv\Scripts\activate
pip install roxyllm-0.2.0-py3-none-any.whl

# verify
roxyllm proxy --version
```

To remove it again: `pip uninstall roxyllm`.

## Build

```bash
bash build.sh
```

Byte-compiles all sources under `src/`, then builds the wheel
`dist/roxyllm-<version>-py3-none-any.whl` (pure Python - one wheel for
all architectures, Task #0027).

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
.venv/bin/roxyllm bridge -u https://proxy.example.com -t <bridge-token> -p http://127.0.0.1:8000/
#   prefer --token-env VAR over -t (argv is world-readable); the token is never logged
bash run.sh bridge list                               # token records + live status (no token material)
bash run.sh bridge revoke <token_id>                  # revocation; a live bridge is answered 503
```

The bridged provider is a first-class provider (`bridge-<token_id>`, type
`bridge`): scan its models with `model scan <provider_id>`, select it in
accounts, and serve it like any other provider. Nothing but the requests the
proxy constructs travels through the bridge - no client proxy key, no provider
credential, no bridge token reaches the local provider. The `WS /bridge`
protocol is documented in `src/roxyllm/bridge/server.py` (a WebSocket upgrade
is not an HTTP operation, so it is not part of the OpenAPI contract).

### Proxy endpoints (contract: `openapi/roxyllm.yaml`)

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
src/roxyllm/           application package
  storage/             persistent storage + data models (REQ-001..REQ-005 foundation)
  providers/           provider registry, adapter contract, seven built-in adapters
  discovery/           model discovery + manual parameter capture
  accounts/            account + proxy key management (hash-only key storage)
  bridge/              provider bridge: token service, WS /bridge endpoint,
                       relay transport, roxyllm bridge CLI (Task #0015)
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
