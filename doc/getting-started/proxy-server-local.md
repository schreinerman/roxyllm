# Getting Started: RoxyLLM Proxy Server, Local (Python Only)

| Version | Date | Author |
|---|---|---|
| 0.1 (RoxyLLM 0.2.0) | 2026-12-16 | RoxyLLM project (MAInu agent, Task #0029) |

This guide starts the RoxyLLM proxy server locally with Python only (no
Docker). For the Docker route see
[proxy-server-docker.md](proxy-server-docker.md); to add a local provider
behind NAT see [bridge.md](bridge.md).

## 1 Prerequisites

- Python 3.11 or newer (`python3`) - developed and tested on 3.13
- git (only for the source-download route)
- A reachable LLM provider to register (e.g. ollama, vllm, lm-studio, ...)
- macOS, Linux or Windows (WSL) - all steps below are cross-platform

## 2 Install

Choose one route. The source route is for development; pip and pipx are for
using the installed CLI.

### Option A: from source (development)

```bash
git clone https://github.com/schreinerman/roxyllm.git
cd llm-proxy
bash install.sh
```

`install.sh` creates `.venv/`, installs the pinned development dependencies
and installs the package editable. This is the MAInu development install
path.

### Option B: pip in a virtual environment

```bash
# macOS / Linux
python3 -m venv .venv && source .venv/bin/activate

# Windows (PowerShell / cmd)
py -m venv .venv && .venv\Scripts\activate

# Current source route:
python -m pip install "git+https://github.com/schreinerman/roxyllm.git"
```

After a future PyPI release, use `python -m pip install roxyllm` instead.
The PyPI command is not needed before that release.

### Option C: pipx (isolated CLI)

With `pipx` installed, no virtual-environment activation or `sudo` is needed:

```bash
# Current source route (pipx also accepts local paths and wheels):
pipx install "git+https://github.com/schreinerman/roxyllm.git"

# After a future PyPI release:
# pipx install roxyllm
```

### Option D: prebuilt wheel

Every pipeline build produces `dist/roxyllm-<version>-py3-none-any.whl`
(pure Python - one file for every architecture/OS with Python >= 3.11).

```bash
python -m pip install roxyllm-0.3.3-py3-none-any.whl
```

Verify the installed CLI (the command is the same for pip, pipx and wheel):

```bash
roxyllm proxy --version      # -> roxyllm 0.3.3
roxyllm proxy --help
roxyllm bridge --help
```

## 3 Configure a Provider

Provider credentials are passed via stdin or an environment variable - never
as a command-line argument.

```bash
# Example: a vLLM server on port 8001 with an API key in $MY_PROVIDER_KEY
printf '%s' "$MY_PROVIDER_KEY" | \
  roxyllm proxy provider add --type vllm --name Local \
    --base-url http://127.0.0.1:8001 --credential-stdin

roxyllm proxy provider list        # note the provider id
```

Supported types: `omlx`, `ollama`, `mtplx`, `vmlx`, `llama-cpp`,
`lm-studio`, `vllm` (plus `bridge` providers created by the bridge flow).
Providers that
expose no model metadata still work - set the parameters manually
(`roxyllm proxy model params ...`).

## 4 Scan Models, Create Account and Key

```bash
# Discover the provider's models:
roxyllm proxy model scan <provider_id>

# Create an account that may use this provider (all of its models):
roxyllm proxy account add --name team-a --provider-id <provider_id>

# Create a proxy key for the account - the plaintext is printed EXACTLY ONCE:
roxyllm proxy key add <account_id> --label client-a
```

Only the SHA-256 hash of the key is stored - if you lose the printed key,
revoke it and create a new one (`roxyllm proxy key revoke <key_id>`).

## 5 Start the Server

`serve` runs the proxy, WebUI and bridge surfaces in one process. Each surface
has an independent bind host and port; the default bind host is `0.0.0.0`.
Local defaults are:

| Surface | Host flag | Port flag | Port environment | Local default |
|---|---|---|---|---|
| Proxy (clients) | `--host` | `--port` | `LLMPROXY_PORT` | `0.0.0.0:8000` |
| WebUI (operators) | `--web-host` | `--web-port` | `LLMPROXY_WEB_PORT` | `0.0.0.0:80` |
| Bridge | `--bridge-host` | `--bridge-port` | `LLMPROXY_BRIDGE_PORT` | `0.0.0.0`; port defaults to the proxy port |

```bash
# Default: proxy :8000, WebUI :80; the bridge shares the proxy listener
roxyllm proxy serve

# Independent WebUI on a non-privileged port; the bridge still shares proxy
roxyllm proxy serve --port 8000 --web-port 8080

# All three surfaces share one listener when the final hosts match
roxyllm proxy serve --port 8000 --web-port 8000 --bridge-port 8000

# Three independent listeners
roxyllm proxy serve --host 0.0.0.0 --web-host 0.0.0.0 --bridge-host 0.0.0.0 \
  --port 8000 --web-port 8080 --bridge-port 8001

# Environment ports; CLI port flags take precedence when present
LLMPROXY_PORT=8000 LLMPROXY_WEB_PORT=8080 LLMPROXY_BRIDGE_PORT=8001 \
  roxyllm proxy serve
```

- Use `--host 127.0.0.1`, `--web-host 127.0.0.1` or `--bridge-host 127.0.0.1`
  to restrict an individual surface to loopback. Binding port 80 may need
  root/admin rights; use `--web-port 8080` otherwise.
- An omitted WebUI or bridge host inherits the host of a surface with a
  matching port; an explicit host always wins. Surfaces share a listener only
  when BOTH final bind host and port match. Equal numeric ports on different
  hosts remain independent. Listeners in one process share stores, the bridge
  registry and activity tracking.
- When proxy and WebUI share a listener, the Web UI is served at `/webui` and
  `/` + `/ui` forward there (307). On an independent WebUI listener, `/` and
  `/ui` serve the page and `/webui` forwards to `/`.
- `WS /bridge` exists only on a listener that includes the bridge surface. A
  dedicated bridge listener must be reachable by bridge clients. The
  bridge-creation response's `bridge_url` is an HTTP listener URL, not a
  `ws://` or `wss://` URL. Shared management/bridge listeners reuse the request
  origin; dedicated listeners use their configured port and explicit bind host,
  with wildcard binds falling back to the request hostname. The WebUI prefers
  it and uses a same-origin fallback when it is null. The bridge CLI converts
  the scheme and appends `/bridge`.
- Optional exact allowlists use repeatable `--allowed-hostname` /
  `--allowed-ip` options or comma-separated `LLMPROXY_ALLOWED_HOSTNAMES` /
  `LLMPROXY_ALLOWED_IPS`; CLI options take precedence. Hostnames are matched
  case-insensitively after removing a port or trailing dot, and client IPs are
  normalized as IP addresses. Empty or unset lists allow all; when both lists
  are present they are ANDed. Rejected HTTP requests answer **403** and
  rejected WebSockets close with application code **4403**.

Open `http://127.0.0.1:8080/` in the second example and log in with the
management token to configure everything through the Web UI (see step 6).

Stop with Ctrl-C; data persists in `LLMPROXY_DATA_DIR` (default
`~/.llmproxy`, files `config.json` + `secrets.json`).

## 6 Set the Management Token (optional but recommended)

The Web UI and the `/api/v1/*` management API authenticate with a dedicated
operator token. Without it, every management request answers 401 (secure by
default) and the Web UI stays locked.

```bash
export LLMPROXY_MANAGEMENT_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
roxyllm proxy serve --port 8000 --web-port 8080
```

(Keep this variable for the server's lifetime; it is never stored.)

## 7 Smoke-Test

```bash
# Liveness (no auth):
curl http://127.0.0.1:8000/health                       # {"status":"ok"}

# The account's reachable models:
curl -H "Authorization: Bearer <proxy-key>" \
     http://127.0.0.1:8000/v1/models

# A chat completion (full ref or unique bare model id):
curl -H "Authorization: Bearer <proxy-key>" -H "Content-Type: application/json" \
     -d '{"model": "<model_id>", "messages": [{"role": "user", "content": "Hello"}]}' \
     http://127.0.0.1:8000/v1/chat/completions

# Download the ready-to-use opencode config:
curl -H "Authorization: Bearer <proxy-key>" \
     http://127.0.0.1:8000/openconfig.json -o opencode.json
```

## 8 Next Steps

- Configure through the Web UI: [User Guide, chapter 4](../user/UserGuide.md)
- Add a provider behind NAT/firewall: [bridge.md](bridge.md)
- Operate the server (backup, monitoring, troubleshooting):
  [Operations Manual](../operations/OperationsManual.md)
