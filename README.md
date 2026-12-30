<p align="center">
  <img src="logo/icon.png" alt="RoxyLLM - one endpoint for every LLM" width="140">
</p>

# RoxyLLM

**One endpoint. Every LLM. Your keys stay yours.**

RoxyLLM is the control plane in front of your LLM landscape. Point humans,
AI agents and IDEs at a single OpenAI-compatible endpoint - and RoxyLLM
authenticates them with its own keys, maps every key to an account with a
curated provider/model selection, and forwards each request with the
registered provider credentials. **Provider keys never reach your clients;
client keys never reach your providers.** Spin up the proxy, open the Web
UI, add your providers - and every tool in your stack connects through one
secure, governed door.

## Why RoxyLLM?

- **One endpoint, many providers** - oMLX, ollama, mtplx, vmlx, llama.cpp,
  LM Studio, vLLM and more register as first-class providers, with automatic
  model discovery and operator-defined model aliases.
- **Credential isolation by design** - provider credentials stay on the
  server. Proxy key plaintext is delivered exactly once at creation,
  delegated registration, or rotation; only SHA-256 hashes are stored and
  key listings never contain key material.
- **Accounts with curated access** - every key maps to an account with an
  explicit provider/model selection. Secure by default: an empty selection
  reaches nothing, unknown models answer 403 without an existence oracle.
- **Account master keys** - an operator-provisioned master can register
  ordinary keys for its own account through `POST /v1/keys` without receiving
  the global operator management token.
- **Ready-to-use client configs** - one authenticated download gives
  opencode (and friends) a complete `openconfig.json`: the proxy URL, the
  client's own key, all reachable models with their parameters, bare model
  names and aliases - routing-exact, zero manual editing.
- **A Web UI with zero build step** - one self-contained page served by the
  same process: providers, models, accounts, keys, bridge tokens, live
  status. No frontend server, no framework, no secrets in the shell.
- **Bridge local providers** - laptops and home servers behind NAT dial
  OUT to the proxy over an encrypted WebSocket (`wss://`). The bridge client
  needs no inbound port on its own machine; a dedicated server-side bridge
  listener must still be reachable or published unless it shares a listener.
  The bridge can run as a background daemon.
- **Deploy anywhere** - ONE pure-Python wheel installs on every
  architecture and OS (Linux, macOS, Windows) with Python 3.11+, plus a
  hardened Docker Compose stack (non-root, healthcheck, resource limits).
- **Secure by default, verified continuously** - contract-first OpenAPI
  surface, 300+ automated tests, and three DevSecOps pipelines running lint,
  tests, dependency audit, secret scan, SAST, SBOM and IaC scans.

## How it works

```mermaid
flowchart LR
    C[Clients - opencode, AI agents, apps] -->|proxy key| P[RoxyLLM proxy]
    P -->|registered provider credential| R[Providers - oMLX, ollama, vLLM, llama.cpp, ...]
    L[Local provider behind NAT] -.->|outbound WebSocket bridge| P
    W[Web UI + management API] --> P
```

Clients authenticate with a proxy key and never see a provider credential.
Each key belongs to an account that decides which providers and models are
reachable. The proxy scans providers for their models, stores everything in
two local JSON stores (no database to operate), and exports client configs
that just work.

## Quickstart: proxy in three steps

```bash
# 1) Install - one command, the `roxyllm` CLI lands on your PATH
python3 -m venv .venv && source .venv/bin/activate   # Windows: py -m venv .venv, .venv\Scripts\activate
pip install "git+https://github.com/schreinerman/roxyllm.git"

# 2) Start proxy (:8000), Web UI (:8080), and a bridge on the proxy listener
#    with a fresh management token
export LLMPROXY_MANAGEMENT_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
roxyllm proxy serve --port 8000 --web-port 8080

# 3) Configure and go
#    Open http://127.0.0.1:8080, log in with the management token, and walk
#    the Web UI: add a provider, scan its models, create an account, add a
#    key, download openconfig.json - or drive everything from the CLI below.
```

Prefer a file over git? Every pipeline build publishes the wheel
`dist/roxyllm-0.3.4-py3-none-any.whl` (pure Python, one file for every
architecture/OS) - `pip install roxyllm-0.3.4-py3-none-any.whl` and you are
done. Running a server? See [Docker Compose](#deployment-docker-compose).

## Quickstart: bridge a local provider

A local LLM (llama.cpp, LM Studio, vLLM on your laptop) behind NAT joins
the proxy with two commands. The connection goes OUT from the bridge machine,
so that machine needs no inbound port. The proxy's bridge listener must be
reachable; a dedicated listener must be published unless it shares a listener:

```bash
# On the proxy machine: create a one-time bridge token (printed exactly once)
roxyllm proxy bridge add --label laptop

# On the machine running the local provider (same install, same CLI):
export ROXYLLM_BRIDGE_TOKEN='<bridge-token>'
roxyllm bridge -u https://proxy.example.com --token-env ROXYLLM_BRIDGE_TOKEN -p http://127.0.0.1:8000/
```

Then treat the bridge like any other provider:
`roxyllm proxy model scan bridge-<token_id>` and select it in an account.
The bridge also runs from a config file (`-c bridge.json`) and as a
background daemon (`-d`) - see the
[bridge getting-started guide](https://github.com/schreinerman/roxyllm/blob/main/doc/getting-started/bridge.md).

## Install the proxy

| Route | For | Command |
|---|---|---|
| pip in a virtual environment | CLI and library in the active environment | `python -m pip install "git+https://github.com/schreinerman/roxyllm.git"` |
| pipx | isolated CLI installation on your PATH | `pipx install "git+https://github.com/schreinerman/roxyllm.git"` |
| Prebuilt wheel | offline / one-file installs, every OS+arch | `pip install roxyllm-0.3.4-py3-none-any.whl` |
| Docker Compose | test/production servers | `cp .env.example .env` then `docker compose up -d --build` |
| Source | development | `git clone ...` then `bash install.sh` |

### pip and pipx

Use `pip` inside a virtual environment when you also want to import the
`roxyllm` Python package. Use `pipx` when you only want the command-line tool
in an isolated environment; pipx accepts Git URLs, local directories, wheels
and source distributions. The current source route is:

```bash
# pip: create and activate a virtual environment first
python3 -m venv .venv && source .venv/bin/activate
python -m pip install "git+https://github.com/schreinerman/roxyllm.git"

# pipx: no activation or sudo required
pipx install "git+https://github.com/schreinerman/roxyllm.git"
```

After a future release is published to the Python Package Index (PyPI), the
same commands become simply:

```bash
python -m pip install roxyllm       # inside the active virtual environment
pipx install roxyllm                # isolated CLI installation
```

These PyPI commands are release instructions, not a claim that RoxyLLM is
already published there. Verify either installation with:

```bash
roxyllm proxy --version
roxyllm proxy --help
roxyllm bridge --help
```

The Python package routes install ONE console script, `roxyllm`, with five subcommands:

```bash
roxyllm proxy --version          # proxy / management CLI
roxyllm bridge --help            # bridge CLI for local providers
roxyllm download --help          # client configuration download
roxyllm apikey --help            # current-key rotation and invalidation
roxyllm opencode --help          # OpenCode skill installation
```

The module entries `python -m roxyllm` (proxy) and `python -m roxyllm.bridge`
(bridge) keep working unchanged (Dockerfile and CI). The environment
variables keep their `LLMPROXY_` names for deployment compatibility:
`LLMPROXY_DATA_DIR` (default `~/.llmproxy`), `LLMPROXY_MANAGEMENT_TOKEN`,
`LLMPROXY_PORT`, `LLMPROXY_WEB_PORT`, `LLMPROXY_BRIDGE_PORT`, and the optional
`LLMPROXY_ALLOWED_HOSTNAMES` / `LLMPROXY_ALLOWED_IPS` allowlists. Docker-only
host publication variables are documented below.

### Optional OpenCode skills

`install.sh` checks for `opencode`. When it is installed, RoxyLLM installs the
`roxyllm` and `roxyllm-cli` skills in OpenCode's global `skills` directory.
The first skill explains the downloaded `opencode.json` workflow; the second
explains safe CLI usage. After a pip or wheel installation, run:

```bash
roxyllm opencode install-skills
```

The command is idempotent, does not modify `opencode.json`, and does nothing
when OpenCode is absent. It never handles proxy keys or provider credentials.
See [the User Guide](doc/user/UserGuide.md#opencode-skills-task-0072) for the
configuration workflow and safety rules.

To remove the package, run `pip uninstall roxyllm`. Already-installed global
skill files are not removed by uninstall; delete the two skill directories
manually if you also want to remove them.

## Install the bridge

The bridge ships in the SAME package and wheel - there is nothing extra to
install. Any machine with `roxyllm` on its PATH can run `roxyllm bridge ...`
and connect a local provider to a remote proxy (see the
[bridge quickstart](#quickstart-bridge-a-local-provider) above).

## Documentation

- [Documentation index](https://github.com/schreinerman/roxyllm/blob/main/doc/README.md) (English)
- [Getting Started: proxy server, local (Python)](https://github.com/schreinerman/roxyllm/blob/main/doc/getting-started/proxy-server-local.md)
- [Getting Started: proxy server, Docker](https://github.com/schreinerman/roxyllm/blob/main/doc/getting-started/proxy-server-docker.md)
- [Getting Started: bridge](https://github.com/schreinerman/roxyllm/blob/main/doc/getting-started/bridge.md)
- [User Guide](https://github.com/schreinerman/roxyllm/blob/main/doc/user/UserGuide.md)
- [Operations Manual (English)](https://github.com/schreinerman/roxyllm/blob/main/doc/operations/OperationsManual.md) / [Betriebshandbuch (Deutsch)](https://github.com/schreinerman/roxyllm/blob/main/doc/operations/Betriebshandbuch.md)
- [Security: CVD policy](https://github.com/schreinerman/roxyllm/blob/main/doc/security/cvd-policy.md), [CRA compliance check](https://github.com/schreinerman/roxyllm/blob/main/doc/security/cra-compliance-check.md) + full EU CRA artefact set in [`doc/security/`](https://github.com/schreinerman/roxyllm/tree/main/doc/security/) (Task #0039/#0040)
- API contract: [`openapi/roxyllm.yaml`](https://github.com/schreinerman/roxyllm/blob/main/openapi/roxyllm.yaml) (OpenAPI 3.1, contract-first)

## Reference

### Ports and listeners

`serve` resolves **three independent surfaces**. Each surface has its own
bind host and port, and the default bind host is `0.0.0.0`. Local defaults
are proxy port `8000`, WebUI port `80`, and bridge port equal to the proxy
port. CLI port flags take precedence over the environment variables.

| Surface | Host flag | Port flag | Port environment | Local default |
|---|---|---|---|---|
| Proxy (clients) | `--host` | `--port` | `LLMPROXY_PORT` | `0.0.0.0:8000` |
| WebUI (operators) | `--web-host` | `--web-port` | `LLMPROXY_WEB_PORT` | `0.0.0.0:80` |
| Bridge | `--bridge-host` | `--bridge-port` | `LLMPROXY_BRIDGE_PORT` | `0.0.0.0`; port defaults to the proxy port |

If a WebUI or bridge host is omitted while its port matches another surface,
it inherits that surface's host to preserve the shared-listener default. An
explicit host always wins. **Surfaces share a listener only when BOTH final
bind host and port match**; equal numeric ports on different hosts remain
independent. Listeners in one process share stores, the bridge registry and
activity tracking.

`WS /bridge` is present only on a listener that includes the bridge surface.
A dedicated bridge listener serves `/health` and `WS /bridge`; proxy-only and
WebUI-only listeners do not expose it. The bridge-creation response's
`bridge_url` is an **HTTP listener URL**. When the management and bridge
surfaces share a listener, it reuses the request origin. A dedicated bridge
listener uses its configured port and explicit bind host; wildcard binds use
the request hostname. This keeps same-port/different-host configurations
correct. The WebUI prefers it and uses a same-origin fallback when it is null.
The bridge CLI converts `http`/`https` to `ws`/`wss` and appends `/bridge`.

Optional exact allowlists are available with repeatable
`--allowed-hostname` / `--allowed-ip` options or the environment variables
`LLMPROXY_ALLOWED_HOSTNAMES` / `LLMPROXY_ALLOWED_IPS`; CLI options take
precedence. Hostnames are matched case-insensitively after removing a port or
trailing dot; client IPs are normalized as IP addresses. Empty or unset lists
allow all. When both lists are present they are ANDed. Rejected HTTP requests
answer **403**; rejected WebSockets close with application code **4403**. These
checks do not replace proxy/bridge authentication or TLS.

```bash
roxyllm proxy serve                              # proxy :8000, WebUI :80; bridge shares proxy
roxyllm proxy serve --port 8000 --web-port 8080  # independent WebUI; bridge shares proxy
roxyllm proxy serve --port 8000 --web-port 8000 --bridge-port 8000  # all share when hosts match
roxyllm proxy serve --host 0.0.0.0 --web-host 0.0.0.0 --bridge-host 0.0.0.0 \
  --port 8000 --web-port 8080 --bridge-port 8001  # three listeners
LLMPROXY_PORT=8000 LLMPROXY_WEB_PORT=8080 LLMPROXY_BRIDGE_PORT=8001 \
  roxyllm proxy serve                            # environment ports; CLI flags win
```

Binding port 80 needs root/admin rights - use `--web-port <free>` otherwise.
When proxy and WebUI share a host/port pair, the Web UI is served at `/webui`
and `/` and `/ui` forward there (307). On an independent WebUI listener, `/`
and `/ui` serve the page and `/webui` forwards to `/`.

### Managing accounts and proxy keys

```bash
roxyllm proxy provider add --type vllm --name Local --base-url http://127.0.0.1:8001 \
  --credential-env MY_PROVIDER_KEY        # provider credentials: env/stdin only, never argv
roxyllm proxy model scan <provider_id>    # discover + store the provider's models
roxyllm proxy account add --name team-a --provider-id <provider_id> [--model-ref <pid>/<mid> ...]
roxyllm proxy key add <account_id> --label client-a   # prints the generated key ONCE (hash-only storage)
roxyllm proxy key add <account_id> --master           # optional operator-provisioned account master
```

A master registers an ordinary key for its own account without operator access:

```bash
curl --fail -X POST -H "Authorization: Bearer <account-master-key>" \
  -H "Content-Type: application/json" -d '{"label": "client-b"}' \
  http://127.0.0.1:8000/v1/keys
```

The response delivers the plaintext once with `Cache-Control: no-store`. The
account is derived server-side; only an optional label is accepted. Ordinary
keys receive 403, and masters cannot mint masters, list/revoke keys, or use the
management API. See [the user guide](doc/user/UserGuide.md#64-register-an-ordinary-key-with-an-account-master)
for the complete boundary.

### Bridging a local LLM provider

Local providers behind NAT/firewall (laptop, home server) connect OUTBOUND to
the proxy with a one-time bridge token - the bridge machine needs no inbound
port, and the channel is encrypted (`wss://`) whenever the proxy URL is https.
A dedicated server-side bridge listener must still be reachable or published
unless it shares a listener with the proxy or WebUI:

```bash
roxyllm proxy bridge add --label laptop                 # prints the token ONCE (hash-only storage)
# on the machine running the local provider:
roxyllm bridge -u https://proxy.example.com -t <bridge-token> -p http://127.0.0.1:8000/
#   prefer --token-env VAR over -t (argv is world-readable); the token is never logged
roxyllm proxy bridge list                               # token records + live status (no token material)
roxyllm proxy bridge revoke <token_id>                  # revocation; a live bridge is answered 503
```

All bridge parameters can also live in a config JSON file (`-w bridge.json`
writes it, `-c bridge.json` runs from it), and `-d` daemonizes the bridge
(background, log via `--daemon-log`) - see the
[bridge getting-started guide](https://github.com/schreinerman/roxyllm/blob/main/doc/getting-started/bridge.md).

The bridged provider is a first-class provider (`bridge-<token_id>`, type
`bridge`): scan its models with `model scan <provider_id>`, select it in
accounts, and serve it like any other provider. Nothing but the requests the
proxy constructs travels through the bridge - no client proxy key, no
provider credential, no bridge token reaches the local provider (unless the
operator gives the bridge its own local-provider key via
`--provider-key`/`--provider-key-env`, which stays on the bridge machine).
The `WS /bridge` protocol is documented in `src/roxyllm/bridge/server.py`
(a WebSocket upgrade is not an HTTP operation, so it is not part of the
OpenAPI contract).

### Proxy endpoints (contract: `openapi/roxyllm.yaml`)

- `GET /health` - liveness, no authentication.
- `GET /v1/models` - `Authorization: Bearer <proxy key>`; the account's reachable models.
- `POST /v1/chat/completions` - `Authorization: Bearer <proxy key>`; body `model` is
  `<provider_id>/<model_id>`, a bare model id that is unique inside the account's
  selection, or an operator-defined alias; forwarded to the provider with the
  registered provider credential. The client key is never forwarded; models
  outside the account's selection are rejected.
- `POST /v1/keys` - `Authorization: Bearer <account master key>`; registers an
  ordinary key for the master's own account with an optional label and one-time
  plaintext delivery.
- `POST /v1/apikey/rotate` - `Authorization: Bearer <current proxy key>`;
  rotates only the current key and returns the new key once.
- `DELETE /v1/apikey` - `Authorization: Bearer <current proxy key>`; invalidates
  only the current key.
- `GET /openconfig.json` - `Authorization: Bearer <proxy key>`; downloads a
  ready-to-use opencode config (opencode config format, `$schema:
  https://opencode.ai/config.json`): the proxy baseURL, the client's own proxy
  key, and all models of the account with their parameters (modalities,
  attachment, context/output limits) plus a default `model` entry.

  On a client machine, download it with curl or install it through the CLI
  (the CLI backs up an existing target and accepts `-f` for a custom path):

  ```bash
  curl --fail -H "Authorization: Bearer <proxy key>" \
    http://127.0.0.1:8000/openconfig.json -o opencode.json
  roxyllm download opencode-config --url http://127.0.0.1:8000 \
    --key-env ROXYLLM_PROXY_KEY
  ```
- `GET /.well-known/security.txt` (alias `/security.txt`) - the operator's
  RFC 9116 vulnerability disclosure contact, served from the
  `LLMPROXY_SECURITY_*` environment (docker-compose.yml / `.env`, Task
  #0040); no authentication, 404 when no contact is configured.

The Web interface (web port) additionally serves the operator surface: the
Web UI routes (`GET /` and `GET /ui` serve the self-contained page; in
shared-port mode `GET /webui` serves it and `/` + `/ui` forward there -
no credentials needed) and the management API `/api/v1/*`
(`Authorization: Bearer <management token>`; without a configured token every
management request answers 401) for providers, models, accounts, proxy keys
and bridge tokens. The operator can provision an account master with the API's
`is_master` field; the Web UI remains unchanged. The contract describes the
union of both surfaces.

### Deployment (Docker Compose)

The proxy ships as a docker compose stack for test/production servers:

```bash
cp .env.example .env      # set LLMPROXY_MANAGEMENT_TOKEN (required; without it
                          # every management request answers 401)
docker compose up -d --build
```

- `Dockerfile` - python:3.13-slim, non-root user `llmproxy`, `/health`
  healthcheck, data dir `/data`.
- `docker-compose.yml` - named volume `llmproxy-data` for the persistent
  storage. `LLMPROXY_PORT` is the HOST-published proxy port (default 8000);
  the base container proxy listener stays on port 8000. The HOST-published
  WebUI port is `LLMPROXY_WEB_PUBLISH` (default 8080), mapped to the
  container-side `LLMPROXY_WEB_PORT` (default 8000 = shared listener). Set a
  different unprivileged container WebUI port and a host publication for
  split-port mode. The management token comes only from `.env` (never in the
  compose file), along with the `LLMPROXY_SECURITY_*` security.txt fields
  (Task #0040); resource limits and `no-new-privileges` are configured.
- `docker-compose.bridge.yml` - optional, NOT auto-loaded. A dedicated
  bridge requires both `LLMPROXY_BRIDGE_PORT` (container side) and
  `LLMPROXY_BRIDGE_PUBLISH` (host side), then an explicit load:
  `docker compose -f docker-compose.yml -f docker-compose.bridge.yml up -d --build`.
  Keep every HOST publication value distinct; changing only a container port
  does not resolve a host-port collision. `bridge_url` uses the container
  listener port, not `LLMPROXY_BRIDGE_PUBLISH`; when the mapping differs, use
  the published host URL for the bridge client's `-u` option.
- Allowlists also protect `/health`. The container probe uses Host and client
  IP `127.0.0.1`; include those values in the allowlists or deliberately
  override the healthcheck instead of silently disabling the network boundary.
- `dockerize.sh` - generic multi-arch build & publish (MAInu BeST).

### Build

```bash
bash build.sh
```

Byte-compiles all sources under `src/`, then uses `python -m build` to create
both `dist/roxyllm-<version>-py3-none-any.whl` (pure Python - one wheel for
all architectures) and `dist/roxyllm-<version>.tar.gz` (source distribution).
Both files are ready for a future PyPI release; no upload is performed by the
build script.

### Test

```bash
source .venv/bin/activate
python -m pytest
```

### Lint

```bash
source .venv/bin/activate
python -m ruff check .
```

### Project layout

```
src/roxyllm/           application package
  storage/             persistent storage + data models
  providers/           provider registry, adapter contract, seven built-in adapters
  discovery/           model discovery + manual parameter capture
  accounts/            account + proxy key management (hash-only key storage)
  bridge/              provider bridge: token service, WS /bridge endpoint,
                       relay transport, roxyllm bridge CLI
  proxy/               FastAPI HTTP surfaces: proxy (auth, accounts, forwarding)
                       + web interface (Web UI, management API) on independent
                       listeners; matching host/port pairs share an app
openapi/               OpenAPI 3.1 contract of the HTTP surface (contract-first)
tests/                 pytest test suite
scripts/               project helper scripts (security check, web preview)
.github/workflows/     GitHub Actions CI/CD (DevSecOps)
.gitlab-ci.yml         GitLab CI/CD
azure-pipelines.yml    Azure DevOps pipeline
```

### Pipelines

All three pipelines run lint, unit tests, build, dependency audit, secret
scan (gitleaks), SAST (semgrep), SBOM generation (CycloneDX) + dependency
scan (grype) and IaC scan (trivy) as DevSecOps pipelines, and publish the
wheel and source distribution from `dist/` as build artefacts.

## License

RoxyLLM is released under the **Apache License, Version 2.0** - see
[LICENSE](https://github.com/schreinerman/roxyllm/blob/main/LICENSE).

Copyright 2026 schreinerman - Manuel Schreiner - info@io-expert.com