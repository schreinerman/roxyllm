# Operations Manual - RoxyLLM (English)

| Version | Date | Author |
|---|---|---|
| 0.2-en (RoxyLLM 0.2.0) | 2026-12-16 | RoxyLLM project (MAInu agent, Task #0029: English documentation; counterpart of `Betriebshandbuch.md`) |
| 0.3-en (RoxyLLM 0.3.0) | 2026-12-25 | RoxyLLM project (MAInu agent, Task #0071: API key rotation and invalidation) |
| 0.4-en (RoxyLLM 0.3.1) | 2026-12-26 | RoxyLLM project (MAInu agent, Task #0078) |
| 0.5-en (RoxyLLM 0.3.2) | 2026-12-26 | RoxyLLM project (MAInu agent, Task #0086) |
| 0.6-en (RoxyLLM 0.3.3) | 2026-12-26 | RoxyLLM project (MAInu agent, Task #0091) |
| 0.7-en (RoxyLLM 0.3.4) | 2026-12-30 | RoxyLLM project (MAInu agent, Task #0101: publish RoxyLLM 0.3.4) |

## 1 Introduction and Purpose

**RoxyLLM** is a single proxy endpoint in front of heterogeneous LLM
providers (oMLX, ollama, mtplx, vmlx, llama.cpp, lm-studio, vllm, ...).
The proxy:

- authenticates clients with its own proxy authentication keys,
- maps each key to an account with a selected provider/model set,
- forwards requests with the registered provider credentials - the client
  key is **never** passed on,
- exports ready-to-use `openconfig.json` client configurations in the
  opencode config format (authenticated download).

The management surface is Web UI / API / CLI based. Target audience: the
project operator (runs the proxy) and proxy clients (humans and AI agents,
e.g. opencode). RoxyLLM itself performs **no** inference and hosts no models.

This manual describes installation, configuration, operation, monitoring,
backup, maintenance, security and troubleshooting.

## 2 System Overview

```mermaid
flowchart LR
  Client["Proxy client (opencode, agents)"] -->|"Proxy key (Bearer)"| Proxy["RoxyLLM (FastAPI, src/roxyllm/proxy/)"]
  Proxy -->|"forwarded requests with provider credentials"| Providers["LLM providers (oMLX, ollama, mtplx, vmlx, llama.cpp, lm-studio, vllm, ...)"]
  subgraph LP["RoxyLLM (src/roxyllm/)"]
    Proxy
    CLI["CLI (src/roxyllm/__main__.py)"] --> PV["Provider registry (src/roxyllm/providers/)"]
    DISC["Model discovery (src/roxyllm/discovery/)"] --> PV
    PV --> ST["Storage (src/roxyllm/storage/)"]
    DISC --> ST
  end
  ST --> CFG[("config.json: providers, models, accounts, proxy key hashes")]
  ST --> SEC[("secrets.json: provider credentials (0600)")]
```

Building blocks (real module names):

| Building block | Responsibility |
|---|---|
| `roxyllm proxy` CLI (`src/roxyllm/__main__.py`) | Command-line management: `provider`, `model`, `account`, `key`, `bridge`, `serve` |
| roxyllm.storage (`src/roxyllm/storage/`) | Data models (pydantic) + ConfigStore (`config.json`) and SecretsStore (`secrets.json`); atomic JSON writes |
| Provider registry (`src/roxyllm/providers/`) | Register/unregister providers; extensible adapters (oMLX, ollama, mtplx, vmlx, llama.cpp, lm-studio, vllm) |
| Model discovery (`src/roxyllm/discovery/`) | Scan models per provider; auto-detect or set parameters manually |
| Proxy server (`src/roxyllm/proxy/`) | HTTP surface (FastAPI): auth, account scoping, forwarding, openconfig export |
| Web interface (`src/roxyllm/proxy/webserver.py`) | Separate port for operators: Web UI served at `/` and `/ui` (`/webui` forwards to `/` - Task #0035), management API `/api/v1/*`, `/health`, openconfig download (baseURL points at the proxy port) |

HTTP endpoints (contract: `project/openapi/roxyllm.yaml`). The **proxy**
surface listens on `--host`/`--port` (default `0.0.0.0:8000`), the
**web interface** on `--web-host`/`--web-port` (default `0.0.0.0:80`), and
the **bridge** surface on `--bridge-host`/`--bridge-port` (default host
`0.0.0.0`, port = proxy port). The environment variables
`LLMPROXY_PORT`, `LLMPROXY_WEB_PORT` and `LLMPROXY_BRIDGE_PORT` set the
respective ports; CLI flags override them. Surfaces share one listener and
app only when their complete bind host and port are equal. Equal numeric
ports on different hosts remain independent listeners. An omitted WebUI or
bridge host inherits the host of a surface it shares; a distinct listener
defaults to `0.0.0.0`. All listeners run in one process and share stores,
bridge registry and activity tracking.

When proxy and WebUI share a listener, the Web UI is served under `/webui`
while `/` and `/ui` forward there (307). `WS /bridge` is present only on a
listener whose exact host/port pair includes the bridge surface. A dedicated
bridge-only listener provides `GET /health` and `WS /bridge` only:

| Endpoint | Surface | Auth | Purpose |
|---|---|---|---|
| `GET /health` | all surfaces | none | Liveness probe (`{"status": "ok"}`) |
| `GET /v1/models` | proxy | proxy key | Account-scoped model list |
| `POST /v1/chat/completions` | proxy | proxy key | Forward a chat completion to the provider |
| `GET /openconfig.json` | proxy and web | proxy key | Client export in opencode format (web copy: baseURL = proxy port) |
| `POST /v1/keys` | proxy | account master key | Register an ordinary key for the master's own account; one-time new-key response |
| `POST /v1/apikey/rotate` | proxy | current proxy key | Rotate only the current key; one-time new-key response |
| `DELETE /v1/apikey` | proxy | current proxy key | Invalidate only the current key |
| `GET /`, `GET /ui` | web | none | Web UI shell (static page, no data); shared proxy/WebUI listener: forward to `/webui` |
| `GET /webui` | shared proxy/WebUI listener | none | Web UI shell; web-only listener: forward to `/` |
| `/api/v1/*` | web (also shared proxy/WebUI listener) | management token | Configuration (providers, models, accounts, keys, bridges) |
| `WS /bridge` | listeners including the bridge surface | bridge token | Provider bridge connection |

## 3 System Requirements

| Component | Requirement |
|---|---|
| Operating system | macOS, Linux or Windows (WSL / Ubuntu 24.04) - all scripts are cross-platform |
| Python | 3.11 or newer (developed and tested on 3.13) |
| Package management | Development: `install.sh` (MAInu Hard Rule #5). Package users: pip in a venv or pipx (below) |
| Runtime environment | pip uses a virtual Python environment `.venv`; pipx manages an isolated environment automatically |
| Network | Access to the registered LLM providers (HTTP/HTTPS) |
| Listener ports | Proxy: `--port` (default `8000`, env `LLMPROXY_PORT`); WebUI: `--web-port` (default `80`, env `LLMPROXY_WEB_PORT`); bridge: `--bridge-port` (default = proxy port, env `LLMPROXY_BRIDGE_PORT`). CLI flags override the environment |
| Bind hosts and sharing | Every surface defaults to bind host `0.0.0.0`. Only an exact bind-host + port match shares a listener; equal ports on different hosts stay independent. An omitted WebUI/bridge host inherits the host of a shared surface. Port 80 cannot be bound without root rights - then choose `--web-port <free>` |
| Hardware | Minimal - RoxyLLM performs no inference; no GPU required |
| Persistent storage | Data directory for `config.json` + `secrets.json` (default `~/.llmproxy`) |

Runtime dependencies (pinned exactly in `requirements.txt`):
pydantic==2.14.4, httpx==0.29.0, fastapi==0.168.0, uvicorn==0.56.0.

## 4 Installation and Deployment

Development installation (MAInu Hard Rule #5; idempotent, re-runnable):

```bash
cd project
bash install.sh
```

The script creates `.venv`, installs the pinned dependencies
(`requirements.txt`, `requirements-dev.txt`), installs the package in
editable mode (`pip install -e .`) and activates the security pre-push hook
when a git repo is present (governance STD-006, script
`scripts/security-check-local.py`). Additionally optional (pinned) pipeline
validation tools: actionlint and gitlab-ci-local - errors there are warnings
only.

### End-user package installation

For a normal CLI installation, use pip inside a virtual environment:

```bash
python3 -m venv .venv && source .venv/bin/activate
python -m pip install "git+https://github.com/schreinerman/roxyllm.git"
```

Or use pipx for an isolated CLI installation on your PATH:

```bash
pipx install "git+https://github.com/schreinerman/roxyllm.git"
```

After a future release is published to PyPI, both routes use the package name
directly: `python -m pip install roxyllm` or `pipx install roxyllm`. These are
future release instructions, not a claim of an existing PyPI publication.
Verify with `roxyllm proxy --version` and `roxyllm proxy --help`.

Build (syntax/import check and distribution archives):

```bash
cd project
bash build.sh
```

The script creates `dist/roxyllm-<version>-py3-none-any.whl` and
`dist/roxyllm-<version>.tar.gz`. Both are suitable for a future PyPI release;
the build does not upload anything.

Deployment: a Docker Compose stack is included (`Dockerfile` +
`docker-compose.yml`): the container runs as the non-root user `llmproxy`,
with data directory `/data` (named volume) and the management token only via
`.env`. Host-published ports and container bind ports are separate:

- `LLMPROXY_PORT` is a Docker **host-only** setting for the published proxy
  port (default `8000`). It is deliberately not passed into the container;
  the container proxy port stays `8000`.
- `LLMPROXY_WEB_PORT` is the **container-side** WebUI bind port (base Compose
  default `8000`; the local default is `80`).
- `LLMPROXY_WEB_PUBLISH` is the **host-side** published WebUI port (default
  `8080`); the base Compose file maps it to `LLMPROXY_WEB_PORT`.

The base file therefore publishes proxy and WebUI host mappings even when
both container surfaces share port `8000`. In shared mode the Web UI is served
under `/webui` while `/` and `/ui` forward there (Task #0035). Set
`LLMPROXY_WEB_PORT` to a different container port for an independent WebUI
listener and choose its host mapping with `LLMPROXY_WEB_PUBLISH`.

For a dedicated bridge listener, set both `LLMPROXY_BRIDGE_PORT`
(container-side bridge port, default `8000`) and `LLMPROXY_BRIDGE_PUBLISH`
(host-side published port), then start with the optional override:

```bash
docker compose -f docker-compose.yml -f docker-compose.bridge.yml up -d --build
```

Both variables are required by `docker-compose.bridge.yml`; the base file
publishes no additional bridge mapping. For example, `LLMPROXY_BRIDGE_PORT=8001`
and `LLMPROXY_BRIDGE_PUBLISH=8081` publish host `8081` to container `8001`.
`bridge_url` uses the configured listener port, not `LLMPROXY_BRIDGE_PUBLISH`;
when the host mapping differs, use the published host URL for the bridge
client's `-u` option. If the bridge shares an existing listener, no additional
bridge mapping is needed. Keep every HOST publication value distinct; changing
only a container port does not resolve a host-port collision. The container
health probe uses Host and client IP `127.0.0.1`; include those values in the
allowlists or deliberately override the healthcheck instead of silently
disabling the network boundary. `LLMPROXY_ALLOWED_HOSTNAMES` and
`LLMPROXY_ALLOWED_IPS` are forwarded from `.env` into the container and apply
to every listener. A service
definition (e.g. a systemd unit) is not part of the repo (TBD - the operator
adds it).
The three DevSecOps pipelines (`.github/workflows/ci.yml`,
`.gitlab-ci.yml`, `azure-pipelines.yml`) build, test and scan the project;
an automated deployment is included (TBD).

## 5 Configuration

| Variable / file | Purpose | Default |
|---|---|---|
| `LLMPROXY_DATA_DIR` | Persistent storage directory (`config.json` + `secrets.json`) | `~/.llmproxy` |
| `.env` (template `.env.example`) | Local configuration, e.g. `LLMPROXY_DATA_DIR` - never commit | does not exist (create it) |
| `serve --host` | Bind address of the proxy server | `0.0.0.0` |
| `serve --port` | Bind port of the proxy server (client endpoints); environment: `LLMPROXY_PORT` (flag overrides) | `8000` |
| `serve --web-host` | Bind address of the WebUI; when omitted and sharing the proxy host/port, inherits the proxy host | `0.0.0.0` |
| `serve --web-port` | Bind port of the WebUI; environment: `LLMPROXY_WEB_PORT` (flag overrides); equal bind host and port to the proxy shares one listener | `80` |
| `serve --bridge-host` | Bind address of the bridge; when omitted and sharing a proxy/WebUI host/port, inherits that surface's host | `0.0.0.0` |
| `serve --bridge-port` | Bind port of the bridge; environment: `LLMPROXY_BRIDGE_PORT` (flag overrides); default is the proxy port; exact host + port sharing applies | proxy port |
| `serve --allowed-hostname` / `LLMPROXY_ALLOWED_HOSTNAMES` | Optional exact normalized Host-header hostnames; repeatable CLI option or comma-separated environment value | empty (allow all) |
| `serve --allowed-ip` / `LLMPROXY_ALLOWED_IPS` | Optional exact normalized ASGI client IPs; repeatable CLI option or comma-separated environment value | empty (allow all) |
| `LLMPROXY_SECURITY_CONTACT` (+ `_EXPIRES`, `_ENCRYPTION`, `_POLICY`, `_ACKNOWLEDGMENTS`, `_CANONICAL`, `_LANGUAGES`) | Fields of the RFC 9116 `security.txt` served at `/.well-known/security.txt` (alias `/security.txt`); docker-compose.yml forwards them from `.env` (Task #0040). `_CONTACT` is required (`mailto:`/`https:`/`callto:` URI); unset/invalid = the endpoint answers 404 | unset (404) |

Provider, account and key configuration does **not** happen through operator
files but through the CLI, the authenticated management API, or the Web UI.
For CLI provider credentials, use `--credential-stdin` or `--credential-env VAR`
- never a command-line argument (HARD-003). The Web UI and management API
accept write-only credential input and never return it. Task #0068 adds
`PUT/DELETE /api/v1/providers/{provider_id}/credential` to set, replace, or
remove only the credential while preserving the provider and its models.
Proxy keys are stored only as SHA-256 hashes. This manual deliberately contains
no secret values.

## 6 Start, Stop and Restart

Start (local operation):

```bash
roxyllm proxy serve            # proxy + bridge on 0.0.0.0:8000, Web UI on 0.0.0.0:80
# Port 80 cannot be bound without root rights - then choose a different web port:
roxyllm proxy serve --port 8000 --web-port 8080
# One listener only when the complete bind host and port match:
roxyllm proxy serve --host 0.0.0.0 --port 8000 \
  --web-host 0.0.0.0 --web-port 8000 \
  --bridge-host 0.0.0.0 --bridge-port 8000
# Three independent listeners:
roxyllm proxy serve --host 0.0.0.0 --port 8000 \
  --web-host 0.0.0.0 --web-port 8080 \
  --bridge-host 0.0.0.0 --bridge-port 8001
# Ports from the environment (CLI flags override):
LLMPROXY_PORT=8000 LLMPROXY_WEB_PORT=8080 \
  LLMPROXY_BRIDGE_PORT=8001 roxyllm proxy serve
```

After a Python package installation, the `roxyllm` entry point is available
directly in the active pip environment or on pipx's PATH.

Stop: terminate the process (Ctrl-C in the foreground or `SIGTERM`); uvicorn
shuts down cleanly. There is no daemon manager and no service definition in
the repo (TBD - e.g. a systemd unit would be added by the operator).

Restart: repeat stop and start. Data stays in `LLMPROXY_DATA_DIR` (atomic
writes, no separate database service).

## 7 Bridge: Onboard Local LLM Providers

Local LLM providers behind NAT/firewall (laptop, home server - e.g.
llama.cpp, vLLM, LM Studio) are onboarded via the provider bridge: the
`roxyllm bridge` CLI connects **outbound** via WebSocket (`WS /bridge`;
automatically encrypted `wss://` for an https proxy URL). The client dials
out, so no inbound port is needed on the local provider machine and nothing
has to be installed in the local network. However, the server-side
`WS /bridge` listener must be reachable by the bridge client. If the bridge
shares an existing proxy or WebUI listener, that listener must be reachable
and published. A dedicated bridge-only listener must also be reachable and,
in Docker, published on the host; use the optional Compose override described
in chapter 4.

The bridge creation response from `POST /api/v1/bridges` includes
`bridge_url` (or `null` when no bridge port was supplied to the app factory).
It is an HTTP(S) URL of the configured bridge listener. When the management
and bridge surfaces share a listener, it reuses the request origin. A dedicated
listener uses its configured port and explicit bind host; wildcard binds use
the request hostname. This preserves the correct listener when another surface
has the same numeric port on a different host. The WebUI uses this URL in the
generated `roxyllm bridge -u ...` command and falls back to its own same origin
when `bridge_url` is absent or `null` (direct app-factory use). The CLI converts
the HTTP listener URL to `ws://` or `wss://` and appends `/bridge`.

Workflow:

```bash
# 1. Create a bridge token (on the proxy machine). Two ways:
#    a) CLI - BEFORE the proxy start, so the running server sees the entry:
roxyllm proxy bridge add --label laptop
#       -> the plaintext token is printed EXACTLY ONCE; only the SHA-256
#          hash is stored (like proxy keys).
#    b) Web UI (Bridges section, login with the management token) - also
#       WHILE the server runs (it uses the management API): the token is
#       shown exactly once, together with a ready-to-copy
#       `roxyllm bridge ...` command; the list shows the live
#       online/offline status and a Revoke button.

# 2. Start the bridge on the machine running the local provider:
roxyllm bridge -u https://proxy.example.com \
  -t <bridge-token> -p http://127.0.0.1:8000/
#    Recommended instead of -t: --token-env VAR (argv is readable by other
#    users on most systems). The token is never logged.
#    The CLI reconnects automatically (backoff 1 s to 30 s) and gives up
#    immediately on a revoked token (no endless retry).
#    Task #0034: all parameters can also live in a config JSON file
#    (-w bridge.json ... writes it, -c bridge.json runs from it) and the
#    bridge can be daemonized with -d (background; log via --daemon-log,
#    default ./roxyllm-bridge.log).

# 3. Scan the models through the bridge and use them like any other provider
#    (account selection, proxy key, openconfig.json):
roxyllm proxy model scan bridge-<token_id>
```

The onboarded provider is a full provider (`bridge-<token_id>`, type
`bridge`); a new connection attempt refreshes the record underneath (scanned
models are preserved). Only the requests the proxy itself builds travel
through the bridge (model list, chat completions) - no client proxy key, no
credential stored on the proxy and no bridge token reaches the local
provider (HARD-001/HARD-003). If the LOCAL provider requires an API key,
pass it to the bridge with `--provider-key-env VAR` (or `--provider-key
KEY`): the bridge sends it as `Authorization: Bearer` to the local
provider only - it never travels through the bridge tunnel, is never stored
by the proxy and never logged (Task #0033).

Revocation: `roxyllm proxy bridge revoke <token_id>` (CLI) or
`DELETE /api/v1/bridges/<token_id>` (management API - disconnects a live
bridge immediately). A revoked bridge answers with HTTP 503 ("bridge
offline"); the provider record is preserved.

## 8 Monitoring and Logging

- **Health check:** `GET /health` returns `{"status": "ok"}` without
  authentication on the proxy, WebUI and bridge-only listeners. The Web UI
  shell and the configured `security.txt` are also unauthenticated.
- **Logs:** No dedicated log file is defined in the project. The proxy server
  (uvicorn) logs to stdout/stderr; the operator redirects these (e.g.
  systemd/journald or redirect) - log paths: TBD.
- **Metrics:** No metrics endpoint is integrated (TBD).
- **Token usage:** The management-token-authenticated status API and Web UI
  expose persistent PP/TG counters per token endpoint, model, provider, and
  proxy key. `usage.json` stores validated identifiers and aggregate counts
  with atomic writes; it contains no key material or provider credentials.
  Authenticated model/provider reset routes and confirmed Web UI controls
  return 204 and change only the selected scope (Task #0087).
- **Security logs:** Proxy keys and provider credentials are never logged;
  provider response bodies are redacted against credentials before they reach
  the client (HARD-003).

## 9 Backup and Recovery

Persistent data lives entirely in one directory (`LLMPROXY_DATA_DIR`,
default `~/.llmproxy`):

| File | Content | POSIX permissions |
|---|---|---|
| `config.json` | Providers, models, accounts, proxy key **hashes**, bridge token **hashes** | `0600` |
| `secrets.json` | Provider credentials (write-only) | `0600` |
| `usage.json` | Persistent PP/TG token usage counters (Task #0087) | `0600` |

The directory itself has `0700` under POSIX. There is no database and no
volumes - backup is a copy of the data directory:

```bash
# Backup (example; adapt the path)
cp -a "$LLMPROXY_DATA_DIR" /backup/roxyllm-data-$(date +%F)
# Recovery: restore the directory and set LLMPROXY_DATA_DIR
```

Recovery: restore the data directory to the old (or a new, via
`LLMPROXY_DATA_DIR`) location; RoxyLLM then starts with the backed-up state.
Plaintext proxy keys are **not** stored (hashes only) - if a key is lost,
create a new one (chapter 12).

## 10 Maintenance and Updates

- **Dependencies:** All pins live in `project/requirements.txt`,
  `project/requirements-dev.txt` and `project/pyproject.toml`. Update =
  change the pin and run `bash install.sh` again (the only install path).
- **Verification before deployment:** Run `bash build.sh` (byte-compile
  check) and the test suite (`pytest` in the project venv); security checks
  via `scripts/security-check-local.py` (also runs as the git pre-push hook).
- **Pipelines:** The three DevSecOps pipelines run per merge request (lint,
  test, build, pip-audit, gitleaks, semgrep, CycloneDX SBOM + grype, trivy).
- **Migrations:** No database migrations so far (JSON files, atomic writes).
  Schema changes to the data models: TBD.

## 11 Security

- **Authentication:** Every DATA endpoint requires
  `Authorization: Bearer <proxy key>`. Missing/wrong key: 401 with a
  `WWW-Authenticate: Bearer` challenge. Unauthenticated exceptions (no
  data): `/health` (liveness), the Web UI shell routes, and the
  operator-supplied `/.well-known/security.txt` (public contact data,
  Task #0040).
- **Key handling:** Proxy keys are stored only as SHA-256 hashes and compared
  in constant time (`hmac.compare_digest`). Generated keys are printed
  **exactly once** in the terminal at creation (key delivery) and are never
  logged, listed or shown again. Operator-supplied keys only via
  `--key-stdin`/`--key-env`, never via argv. Explicit registration and rotation
  responses are the additional one-time plaintext deliveries; both send
  `Cache-Control: no-store`, and new keys are never logged, listed, or persisted
  in plaintext.
- **Self-service key lifecycle (Task #0071):** A valid current proxy key can
  rotate itself with `POST /v1/apikey/rotate` or invalidate itself with
  `DELETE /v1/apikey`. Rotation replaces only that record's hash and returns
  the new plaintext key once in `api_key`; invalidation returns 204. Other
  keys, account scoping, and the operator management API are unchanged. These
  endpoints use client proxy keys, never the management token.

  ```bash
  curl --fail --show-error -X POST \
    -H "Authorization: Bearer <current-proxy-key>" \
    http://127.0.0.1:8000/v1/apikey/rotate

  curl --fail --show-error -X DELETE \
    -H "Authorization: Bearer <current-proxy-key>" \
    http://127.0.0.1:8000/v1/apikey
  ```

  The CLI equivalents are `roxyllm apikey rotate` and
  `roxyllm apikey invalidate`. Rotation with `--update-opencode` updates only
  matching `apiKey` values in the selected opencode.json and keeps a backup.
  Rotation preserves `is_master`, so a master remains a master.
- **Delegated ordinary-key registration (Task #0099):** An operator provisions
  one account master through `roxyllm proxy key add <account_id> --master` or
  the management API's `is_master: true` field; the Web UI remains unchanged.
  The master registers an ordinary key for its own account with
  `POST /v1/keys` and an optional label:

  ```bash
  curl --fail --show-error -X POST \
    -H "Authorization: Bearer <account-master-key>" \
    -H "Content-Type: application/json" \
    -d '{"label": "client-b"}' \
    http://127.0.0.1:8000/v1/keys
  ```

  The `201` response delivers the plaintext once and sends
  `Cache-Control: no-store`. The account comes from the authenticated master;
  extra fields are rejected. Missing/invalid credentials return 401 and an
  ordinary key returns 403. Masters cannot mint masters, list/revoke keys, or
  use `/api/v1/*`. The one-master check retains the single-writer assumption
  and is not multi-process atomic.
- **Credential isolation (HARD-001):** Provider credentials are resolved only
  server-side from the SecretsStore (registration or credential update); the
  client key is never forwarded. Provider response bodies are redacted before
  client output.
- **Account scoping (HARD-004):** A key reaches only the providers and models
  selected inside its account; an empty selection reaches nothing (secure by
  default).
- **Alias bindings (Task #0044, ADR-0005):** When the same bare name (model
  id or alias) sits on several reachable models of one account, the account
  can bind that name to one `<provider_id>/<model_id>`
  (`Account.alias_targets`, set in the Web UI account editor or via
  `PUT /api/v1/accounts/{id}/selection`). A binding only works while the
  bound model stays reachable; a selection change drops bindings that become
  unreachable (fail secure). Without a binding the request answers 400 with
  the full references (unchanged behaviour).
- **File permissions:** Data directory `0700`, files `0600` under POSIX;
  under Windows the profile ACLs apply.
- **Bind exposure (Task #0079):** Every surface defaults to bind host
  `0.0.0.0`. Set `--host`, `--web-host` or `--bridge-host` explicitly to
  restrict a listener to loopback or a specific interface. Use TLS, firewall
  rules and the optional allowlists below for network exposure.
- **Network allowlists (Task #0079):** Optional exact allowlists apply to HTTP
  and WebSocket requests on every listener. Host-header hostnames are matched
  case-insensitively without a port or trailing dot; client IPs are matched as
  normalized IP addresses. Configure repeatable `--allowed-hostname` and
  `--allowed-ip` options, or comma-separated `LLMPROXY_ALLOWED_HOSTNAMES` and
  `LLMPROXY_ALLOWED_IPS`. Empty/unset lists allow all; when both lists are
  present, both checks must pass. Rejected HTTP requests answer 403; rejected
  WebSockets close with 4403. These checks do not replace proxy/bridge
  authentication or TLS.
- **Pipeline security (STD-005/STD-006):** gitleaks (secrets), semgrep (SAST),
  pip-audit (dependencies), CycloneDX SBOM + grype, trivy (IaC/config); local
  pre-push hook.
- **Bridge token:** A credential class of its own, like the proxy keys: 256
  bits of entropy (`secrets`), stored only as a SHA-256 hash, constant-time
  comparison, plaintext printed exactly once at creation. The token
  authenticates ONLY the bridge connection - it reaches neither `/v1/*`
  (clients) nor `/api/v1/*` (operators). The CLI parameter `-t` puts the
  token in argv (process list/shell history); `--token-env VAR` is the
  recommended delivery.
- **Confidentiality:** Never write provider credentials or proxy key material
  into logs, error messages or exports - exceptions: the client's own proxy
  key in the `openconfig.json` export (REQ-100) and the one-time new key in the
  explicit registration or rotation responses (Tasks #0071/#0099). Bridge frames
  (including the
  hello with the token) are never logged.
- **Vulnerability disclosure (EU CRA, Task #0040):** The manufacturer's CVD
  policy for the RoxyLLM product is `doc/security/cvd-policy.md`
  (info@io-expert.com). Each deployment must supply its own valid
  `security.txt`: RoxyLLM serves it at `/.well-known/security.txt`
  (alias `/security.txt`) from the `LLMPROXY_SECURITY_*` environment
  (chapter 5); without `LLMPROXY_SECURITY_CONTACT` the endpoint answers
  404 - RoxyLLM never invents disclosure data. The full CRA artefact set
  (compliance check, risk assessment, Annex I justification, SBOM policy,
  secure update policy, EU declaration of conformity draft) lives in
  `doc/security/`.

## 12 Troubleshooting

| Symptom | Cause | Remedy |
|---|---|---|
| `ERROR: virtual environment missing. Run: bash install.sh` | `.venv` missing | Run `bash install.sh` in the `project/` folder |
| `ERROR: python3 not found` | Python < 3.11 missing | Install Python 3.11+, then `install.sh` |
| HTTP 401 on an API call | Proxy key missing, wrong or revoked | Rotate a still-valid current key with `roxyllm apikey rotate`; if lost or revoked, create a new key (`roxyllm proxy key add <account_id>` - the plaintext is not stored, printed once) |
| HTTP 403 on `POST /v1/keys` | The presented key is an ordinary key, not an account master | Use the account master or ask the operator to provision/register a key; ordinary keys cannot delegate registration |
| A model is not reachable with a key (404/error) | The model lies outside the account selection (HARD-004) | Fix the selection with `roxyllm proxy account select <account_id> ...` |
| Provider not found: `provider '<id>' is not registered` | Provider not registered | `roxyllm proxy provider add --type ... --name ... --base-url ... --credential-stdin` |
| Port already in use | `serve --port`, `--web-port` or `--bridge-port` address is taken | Choose a different port for the affected surface (every unique host/port listener is bound before start - a busy address aborts startup cleanly) |
| `cannot bind 0.0.0.0:80: ... Permission denied` | Port 80 without root rights (default WebUI port) | Use `--web-port <free>` (e.g. 8080) or start as root/admin |
| HTTP 403 or WebSocket close 4403 | Request hostname or client IP is not in the configured allowlist | Check `LLMPROXY_ALLOWED_HOSTNAMES` / `LLMPROXY_ALLOWED_IPS` or the CLI allowlist flags; empty lists allow all |
| Bridge client cannot connect | A dedicated server-side bridge listener is not reachable or published | Use the returned `bridge_url`; publish `LLMPROXY_BRIDGE_PUBLISH` to `LLMPROXY_BRIDGE_PORT` with the optional Compose override, or share an existing listener |
| Forwarding timeout | Provider answers slowly | The timeout is fixed at 120 s (`FORWARD_TIMEOUT` in `src/roxyllm/proxy/forwarding.py`); check provider reachability |
| Manual model parameters discarded after re-scan | Earlier defect in `persist_scan` (fixed, Task #0003) | Update the project; regression tests cover the case |
| Secret warning on push | Pre-push hook (STD-006) found a finding | Read the message from `scripts/security-check-local.py` and fix the finding |
| Chat request returns HTTP 503 "bridge offline" | The provider's bridge is not connected (off, revoked or reconnecting) | Check `roxyllm proxy bridge list` (status) or `GET /api/v1/bridges`; restart `roxyllm bridge` on the provider machine; for a revoked token create a new one (chapter 7) |
| `roxyllm bridge`: "the proxy rejected the bridge token" | Token revoked or wrong | Check the token (`roxyllm proxy bridge list`), create a new one if needed; the CLI deliberately does not retry this |
| Bridge connects but the proxy does not see the token entry | Token created via CLI after the proxy start (the server cached the directory at start) | Restart the proxy or create the token via the management API (`POST /api/v1/bridges`) |

## 13 Contacts and Responsibilities

| Role | Name / team | Contact |
|---|---|---|
| Project lead / owner | TBD (tracked as lane "TBD (owners)" in `system-model.json`) | TBD |
| Development | RoxyLLM project (MAInu-assisted) | TBD |
| Operation | The project operator (owner of the data directory) | TBD |

## 14 Glossary

| Term | Meaning |
|---|---|
| Proxy key | Client authentication key towards RoxyLLM; stored only as a SHA-256 hash |
| Bridge token | One-time token (256 bits, stored as hash only) with which the `roxyllm bridge` CLI authenticates its outbound connection to the proxy |
| roxyllm bridge | Subcommand of the single CLI tool `roxyllm`: onboard a local LLM provider into the proxy via an outbound WebSocket connection (`-u` proxy URL, `-t` token, `-p` local provider URL) |
| WS /bridge | Server-side WebSocket endpoint on a listener that includes the bridge surface; the `roxyllm bridge` client dials out to it (`ws://`/`wss://` derived from the HTTP listener URL); the relay protocol is documented in `src/roxyllm/bridge/server.py` |
| Account | Mapping of a proxy key to an allowed provider/model set |
| Provider | LLM backend (oMLX, ollama, mtplx, vmlx, llama.cpp, lm-studio, vllm, ...) registered at RoxyLLM |
| Adapter | Provider-specific translator in the `AdapterRegistry` (extensible) |
| Provider credential | The provider's own credentials; only in the SecretsStore (`secrets.json`), write-only |
| openconfig.json | Client export in the opencode config format (`$schema: https://opencode.ai/config.json`) |
| ConfigStore / SecretsStore | The two JSON stores in the data directory (`config.json` and `secrets.json`) |
| LLM | Large Language Model |
| SBOM | Software Bill of Materials (CycloneDX) |
| SAST | Static Application Security Testing (semgrep) |
| CRA / NIS2 | EU Cyber Resilience Act (Regulation (EU) 2024/2847) / Network and Information Security Directive |
