# RoxyLLM User Guide (English)

| Version | Date | Author |
|---|---|---|
| 0.1 (RoxyLLM 0.2.0) | 2026-12-16 | RoxyLLM project (MAInu agent, Task #0029) |
| 0.3 (RoxyLLM 0.3.0) | 2026-12-25 | RoxyLLM project (MAInu agent, Task #0071) |
| 0.4 (RoxyLLM 0.3.1) | 2026-12-26 | RoxyLLM project (MAInu agent, Task #0078) |
| 0.5 (RoxyLLM 0.3.2) | 2026-12-26 | RoxyLLM project (MAInu agent, Task #0086) |
| 0.6 (RoxyLLM 0.3.3) | 2026-12-26 | RoxyLLM project (MAInu agent, Task #0091) |
| 0.7 (RoxyLLM 0.3.4) | 2026-12-30 | RoxyLLM project (MAInu agent, Task #0101: publish RoxyLLM 0.3.4) |

This guide explains how to USE RoxyLLM: the concepts, the Web UI, the CLI,
and how clients (humans and AI agents such as opencode) connect to it.
For installation see the getting-started guides
(`project/doc/getting-started/`); for operations (backup, monitoring,
security, troubleshooting) see the
[Operations Manual](../operations/OperationsManual.md).

## 1 What RoxyLLM Does

RoxyLLM is a reverse proxy in front of your LLM providers (oMLX, ollama,
mtplx, vmlx, llama.cpp, lm-studio, vllm, ...):

- ONE endpoint for all your providers - clients authenticate with RoxyLLM
  keys, never with provider credentials.
- Per-key scoping - every key maps to an account; an account selects which
  providers/models its key may reach.
- Credential isolation - RoxyLLM forwards requests using the registered
  provider credentials; the client key never leaves the proxy.
- Ready-to-use client config - an authenticated `openconfig.json` download
  configures opencode (and other clients) in one step.
- Local providers - machines behind NAT/firewall dial OUT to the proxy with
  the `roxyllm bridge` CLI; the bridge machine needs no inbound port, while a
  dedicated server-side bridge listener must still be reachable or published
  unless it shares an existing listener.

RoxyLLM performs no inference itself - it sits in front of providers you
already run.

## 2 Concepts

| Concept | Meaning |
|---|---|
| Provider | A registered LLM backend: type (oMLX, ollama, mtplx, vmlx, llama.cpp, lm-studio, vllm, bridge), base URL, and the provider's own credentials (stored write-only) |
| Model | A model a provider exposes; discovered by scanning, with parameters (input/output modalities, attachment, context/output limits) |
| Account | A selection of providers (and optionally explicit models) plus its proxy keys |
| Proxy key | The credential a CLIENT presents to RoxyLLM (`Authorization: Bearer <key>`); stored as a SHA-256 hash only, generated keys are delivered exactly once at creation, registration, or rotation |
| Management token | The OPERATOR credential for the Web UI and `/api/v1/*` (`LLMPROXY_MANAGEMENT_TOKEN`); separate from proxy keys |
| Bridge token | A one-time credential (256-bit, hash-only) with which the `roxyllm bridge` CLI authenticates its outbound connection |
| openconfig.json | The client export in the opencode config format: proxy baseURL, the client's own key, all reachable models with their parameters, and a `default` model alias for the account's default-model pick when set (Task #0051, Task #0098) |

Security model in one sentence: clients see only their account's models and
the proxy keys explicitly issued to them; providers see only RoxyLLM's
forwarded requests; credentials are never forwarded between parties.

## 3 Install

Pick one route:

1. **From source (development):** `bash install.sh` in `project/` (creates
   `.venv`, installs pinned dependencies, installs the package editable).
   See [Getting Started: proxy server, local (Python)](../getting-started/proxy-server-local.md).
2. **pip in a virtual environment:** activate `.venv`, then run
   `python -m pip install "git+https://github.com/schreinerman/roxyllm.git"`.
   After a future PyPI release, use `python -m pip install roxyllm`.
3. **pipx (isolated CLI):** run
   `pipx install "git+https://github.com/schreinerman/roxyllm.git"`.
   After a future PyPI release, use `pipx install roxyllm`. pipx puts `roxyllm`
   on your PATH without activating a virtual environment.
4. **Prebuilt wheel:** `python -m pip install roxyllm-<version>-py3-none-any.whl`
   (pure Python - one file for every architecture/OS with Python >= 3.11).
5. **Docker:** the compose stack (`docker compose up -d --build`).
   See [Getting Started: proxy server, Docker](../getting-started/proxy-server-docker.md).

The Python package routes install ONE console script, `roxyllm`, with five
subcommands: `roxyllm proxy ...` (proxy/management), `roxyllm bridge ...`
(bridge client), `roxyllm download ...` (client configuration),
`roxyllm apikey ...` (current-key rotation and invalidation), and
`roxyllm opencode ...` (OpenCode skill installation). The module entries are
`python -m roxyllm ...` for the proxy/management surface and
`python -m roxyllm.bridge ...` for the bridge client. Use `roxyllm proxy ...`,
not `python -m roxyllm proxy ...`. The PyPI commands above are future release
instructions; they are not needed for the current Git or wheel routes.

## 4 The Web UI

The proxy process serves a self-contained Web UI (no external assets, no build
step) on its WebUI listener:

- URL: `http://<host>:<web-port>/` (also `/ui`; when proxy and WebUI share a
  final bind host/port pair, the UI is served at `/webui` and `/` + `/ui`
  forward there. On an independent WebUI listener, `/webui` forwards to `/`).
  The Docker image and the web preview use the shared-listener mode by default.
- Login: the **management token** (`LLMPROXY_MANAGEMENT_TOKEN`), kept in
  sessionStorage only. Without a configured token every management request
  answers 401 (secure by default).

With the Web UI you can:

- open or close each provider, account, proxy key, and bridge group; all groups start closed (Task #0067),
- register/unregister providers (type, base URL, credentials - write-only),
- set, replace, or remove a provider credential without unregistering the
  provider or deleting its models (Task #0068),
- scan a provider's models and set model parameters manually,
- manage accounts, their provider/model selections, and proxy keys,
- manage bridge tokens in the **Bridges** section - create (token shown
  exactly once, with a ready-to-copy `roxyllm bridge ...` command), list with
  live online/offline status, revoke,
- watch the status page (providers, models, accounts, keys, live bridge
  connections, per-token client activity, and persistent PP/TG token usage)
  - clicking a token highlights its complete backward path (account,
  providers, reachable models) and lists the reachable models and the
  anonymized machine ids connected to it (Task #0038),
- reset persistent token statistics for one model or one provider with a
  confirmed Web UI control; resets require the management token (Task #0087),
- download `openconfig.json`.

Persistent PP/TG counters are stored in `usage.json` and survive restarts.
Only successful provider responses with valid usage counts are recorded. The
store contains identifiers and aggregate counts, not key material or provider
credentials. Provider and model resets affect only the selected scope
(Task #0087).

## 5 CLI Walkthrough (proxy / management)

All management commands run under `roxyllm proxy`. Provider credentials go
in via stdin or an environment variable - never as argv.

```bash
# 1. Register a provider (credential via stdin, one line):
printf '%s' "$MY_PROVIDER_KEY" | \
  roxyllm proxy provider add --type vllm --name Local --base-url http://127.0.0.1:8001 \
    --credential-stdin
roxyllm proxy provider list                 # note the provider id

# 2. Discover its models (or set parameters manually if the provider
#    exposes none):
roxyllm proxy model scan <provider_id>
roxyllm proxy model params <provider_id> <model_id> \
  --input text --output text --context-limit 32768 --output-limit 4096
#    optionally give the model an alias (repeatable): clients may then
#    use the alias as the bare "model" name in chat completions:
#roxyllm proxy model params <provider_id> <model_id> --alias coder

# 3. Create an account and select providers/models:
roxyllm proxy account add --name team-a --provider-id <provider_id>
#    without --model-ref the account reaches ALL models of the selected
#    providers; with --model-ref <provider_id>/<model_id> (repeatable) it
#    reaches only those; an EMPTY selection reaches NOTHING.
roxyllm proxy account select <account_id> --provider-id <provider_id> ...

#    In the Web UI (Accounts section) the model checkboxes are GROUPED by
#    provider and show each model's aliases. When several selected models
#    share a name (the same alias on two models), an "Ambiguous names"
#    drop-down appears per name: pick the provider + model the name routes
#    to (Task #0044, ADR-0005). Without a pick, a chat request using that
#    name answers 400 listing the full references; the binding is stored
#    with the account selection and only works while the bound model stays
#    reachable.

# 3a. Define the account's DEFAULT model (Task #0051): the "Default model"
#     drop-down in the Web UI (Accounts section) - or the CLI:
 roxyllm proxy account select <account_id> --default-model <provider_id>/<model_id>
 roxyllm proxy account select <account_id> --clear-default-model
#     The pick becomes the "model" entry of the account's openconfig.json
#     export (the model every client of the account gets as its default).
#     It must be reachable under the account's selection; a selection
#     change that makes it unreachable drops it (the export then falls
#     back to the first reachable model in sorted order).

# 4. Create proxy keys for the account - printed EXACTLY ONCE:
roxyllm proxy key add <account_id> --label client-a
# Optional operator-provisioned account master (one per account):
roxyllm proxy key add <account_id> --master --label account-master
roxyllm proxy key list                      # records only, master=true/false, no key material

# 5. Serve:
roxyllm proxy serve --port 8000 --web-port 8080
#    Local defaults: proxy 0.0.0.0:8000, WebUI 0.0.0.0:80; the bridge
#    defaults to the proxy port. Use --host/--web-host/--bridge-host and
#    --port/--web-port/--bridge-port for independent listeners. Surfaces
#    share only when BOTH final host and port match; binding port 80 may
#    need root/admin rights.
#    Environment ports: LLMPROXY_PORT, LLMPROXY_WEB_PORT and
#    LLMPROXY_BRIDGE_PORT; CLI port flags take precedence:
#      LLMPROXY_PORT=8000 LLMPROXY_WEB_PORT=8080 LLMPROXY_BRIDGE_PORT=8001 \
#        roxyllm proxy serve
#    Optional exact hostname/client-IP allowlists use
#    LLMPROXY_ALLOWED_HOSTNAMES/LLMPROXY_ALLOWED_IPS (or repeatable CLI
#    options). Empty lists allow all; HTTP rejection is 403 and WebSocket
#    rejection closes with 4403.
```

## 6 Using the Proxy as a Client

### 6.1 Endpoints

| Endpoint | Auth | Purpose |
|---|---|---|
| `GET /health` | none | Liveness (`{"status": "ok"}`) |
| `GET /v1/models` | proxy key | The account's reachable models |
| `POST /v1/chat/completions` | proxy key | OpenAI-compatible chat completion, forwarded to the provider |
| `GET /openconfig.json` | proxy key | Ready-to-use opencode config for this key |
| `POST /v1/keys` | account master key | Register an ordinary key for the master's own account; returns the new key once |
| `POST /v1/apikey/rotate` | current proxy key | Rotate only the current key; returns the new key once |
| `DELETE /v1/apikey` | current proxy key | Invalidate only the current key |

### 6.2 Calling a model

The `model` field of `/v1/chat/completions` accepts:

- the **provider-independent selector** `roxyllm/<handle>` returned by the
  opencode export (or the deterministic collision-safe provider handle such as
  `roxyllm-1/<handle>`),
- a **bare unique client handle** such as `qwen3` or `coder`,
- the **full internal reference** `<provider_id>/<model_id>` for compatibility,
- a **legacy backend display selector** such as `Backend A/coder`, which remains
  accepted but is not exported, or
- a **bare model id or alias** that is unique inside the account's reachable set.

`GET /v1/models` uses bare client handles as `id`, the logical provider handle
as `owned_by` (normally `roxyllm`), shows aliases, and marks the account default.
It does not expose backend provider names or raw provider ids.

A bare name that matches nothing answers 403 ("not reachable" - no existence
oracle); several matches answer 400 listing the account's own full references.

```bash
curl -H "Authorization: Bearer <proxy-key>" \
     http://127.0.0.1:8000/v1/models

curl -H "Authorization: Bearer <proxy-key>" -H "Content-Type: application/json" \
     -d '{"model": "qwen3", "messages": [{"role": "user", "content": "Hello"}]}' \
     http://127.0.0.1:8000/v1/chat/completions
```

Notes: requests are buffered (no streaming yet), the forward timeout is
120 s, and the client's key is never forwarded to the provider.

### 6.3 opencode integration (openconfig.json)

On the client machine, download the export with the client's own key and point
opencode at it:

```bash
curl --fail --show-error -H "Authorization: Bearer <proxy-key>" \
     http://127.0.0.1:8000/openconfig.json -o opencode.json
```

The RoxyLLM CLI can perform the same download and install it as OpenCode's
global configuration. The key is read from an environment variable (preferred)
or stdin, never from argv:

```bash
export ROXYLLM_PROXY_KEY='<proxy-key>'
roxyllm download opencode-config \
  --url http://127.0.0.1:8000 \
  --key-env ROXYLLM_PROXY_KEY
```

The default target is `$XDG_CONFIG_HOME/opencode/opencode.json`, or
`~/.config/opencode/opencode.json` when `XDG_CONFIG_HOME` is unset. Use
`-f/--file` for a specific file. An existing target is copied to
`opencode.json-roxyllm-backup-<date>` before the new export replaces it; the
command does not merge unrelated settings. The downloaded file is written
with owner-only permissions on POSIX. Use `--key-stdin` instead of
`--key-env` if preferred.

### OpenCode skills (Task #0072)

When RoxyLLM is installed with `install.sh`, the installer checks for
`opencode`. If it is present, it installs two skills in OpenCode's global
`skills` directory:

- `roxyllm`: download and use an account-scoped `opencode.json` configuration.
- `roxyllm-cli`: manage providers, models, accounts, keys, bridges, and client
  configuration with the `roxyllm` CLI.

After a pip or wheel installation, run the same installer explicitly:

```bash
roxyllm opencode install-skills
```

The command checks for OpenCode and does nothing when it is absent. It writes
only the packaged skill files below `$XDG_CONFIG_HOME/opencode/skills` (or
`~/.config/opencode/skills`), leaves `opencode.json` unchanged, and refuses to
overwrite a different existing skill. No proxy key, provider credential, or
bridge token is needed or handled by this command.

The export contains the proxy's `baseURL` (with `/v1`), the client's own
key, and all reachable models with their parameters. Exactly one logical V2
`providers` block contains every reachable model; its key is normally `roxyllm`
(or a deterministic collision-safe suffix such as `roxyllm-1`). For each
concrete model, the map key, `name`, and `modelID` are the same unique client
handle, not a backend provider name, raw provider id, or alias suffix. An
additional entry named `default` has `name: "default"` and its `modelID` is the
concrete handle of the reachable account default; it copies that model's
capabilities and limits. The root `model` is `roxyllm/default` (or the
collision-safe logical provider handle). The deprecated legacy `provider` block
is not emitted. The forwarding resolver maps the default entry's `modelID` to
the exact backend model inside the account's selection, even when several
backends share the same model id. Legacy backend display selectors and full
internal references remain accepted for compatibility but are not exported. An
account with no reachable models gets `providers: {}` and no `model` key.

### 6.4 Register an ordinary key with an account master

An operator provisions one master key per account through the CLI
(`roxyllm proxy key add <account_id> --master`) or the management API
(`is_master: true`). The Web UI and client-facing rotation/download workflows
remain unchanged; only operator key provisioning gains `--master`. A second
master for the same account is rejected.

The master registers an ordinary key for its own account with:

```bash
curl --fail --show-error -X POST \
  -H "Authorization: Bearer <account-master-key>" \
  -H "Content-Type: application/json" \
  -d '{"label": "client-b"}' \
  http://127.0.0.1:8000/v1/keys
```

The `201` response contains the new plaintext key once in `api_key` and sends
`Cache-Control: no-store`; only its SHA-256 hash is stored. The account is
derived from the authenticated master, so the request accepts only an optional
`label`. Caller-supplied account IDs, master flags, key values, or other extra
fields are rejected. Missing or invalid credentials return 401; an ordinary
key returns 403. A master cannot mint another master, list or revoke keys, or
access `/api/v1/*`. Rotation preserves the master role.

### 6.5 Rotate or invalidate the current API key

A client can rotate or invalidate the key it is currently using. The old key
stops working immediately; other keys of the same account and the operator
management API are unchanged. The new plaintext key is returned exactly once,
and only its SHA-256 hash is stored. Rotation preserves `is_master`, so a
master key retains its registration capability.

The CLI reads the current key from `ROXYLLM_PROXY_KEY` (or another variable
selected with `--key-env`), or from stdin with `--key-stdin`; do not put the
key in argv:

```bash
export ROXYLLM_PROXY_KEY='<current-proxy-key>'

# Rotate and print the new key once:
roxyllm apikey rotate --url http://127.0.0.1:8000 \
  --key-env ROXYLLM_PROXY_KEY

# Rotate and replace only matching apiKey values in opencode.json:
roxyllm apikey rotate --url http://127.0.0.1:8000 \
  --key-env ROXYLLM_PROXY_KEY --update-opencode \
  -f /path/to/opencode.json

# Invalidate the current key:
roxyllm apikey invalidate --url http://127.0.0.1:8000 \
  --key-env ROXYLLM_PROXY_KEY
```

With `--update-opencode`, `-f/--file` selects the file; without it the default
OpenCode global configuration is used. The file must already contain the old
key in an `apiKey` field. Unrelated settings and other credentials are kept,
and an existing file is backed up before the atomic update. If the local update
fails after rotation, the new key has already been printed so it is not lost.

The equivalent curl requests are:

```bash
# Rotate the current key; the response contains {"api_key": "<new-key>"}.
curl --fail --show-error -X POST \
  -H "Authorization: Bearer <current-proxy-key>" \
  http://127.0.0.1:8000/v1/apikey/rotate

# Invalidate the current key (204 No Content).
curl --fail --show-error -X DELETE \
  -H "Authorization: Bearer <current-proxy-key>" \
  http://127.0.0.1:8000/v1/apikey
```

After invalidation, use the account master's `POST /v1/keys` workflow or the
operator key-creation workflow to issue a replacement key; the invalidated key
cannot be used for another self-service request.

## 7 Bridging a Local Provider

Local providers behind NAT/firewall (laptop, home server) connect OUTBOUND
to the proxy with a one-time bridge token - the bridge machine needs no
inbound port, and the channel is encrypted (`wss://`) whenever the proxy URL
is https. A dedicated server-side bridge listener must still be reachable or
published unless it shares a proxy or WebUI listener. The management API's
`bridge_url` is an HTTP listener URL (not `ws://`/`wss://`). Shared
management/bridge listeners reuse the request origin; dedicated listeners use
their configured port and explicit bind host, with wildcard binds falling back
to the request hostname. The WebUI prefers it with a same-origin fallback, and
the bridge CLI appends `/bridge` after converting the scheme. Only the requests
RoxyLLM itself builds travel through
the bridge; no client key, credential stored on the proxy or bridge token
reaches the local provider. If the local provider itself requires an API key,
pass it to the bridge with `--provider-key-env` (it stays on the bridge machine
and is sent as `Authorization: Bearer`).

```bash
# On the proxy machine - create a bridge token (printed exactly once;
# alternatively via the Web UI "Bridges" section, also while running):
roxyllm proxy bridge add --label laptop

# On the machine running the local provider:
export ROXYLLM_BRIDGE_TOKEN=<bridge-token>
roxyllm bridge -u https://proxy.example.com \
  --token-env ROXYLLM_BRIDGE_TOKEN -p http://127.0.0.1:8000/

# If the local provider requires an API key (optional):
# export ROXYLLM_LOCAL_PROVIDER_KEY=<local-provider-key>
# add: --provider-key-env ROXYLLM_LOCAL_PROVIDER_KEY

# Optional (Task #0034): save all parameters as a config file and run the
# bridge from it, optionally as a background daemon:
# roxyllm bridge -w bridge.json -u https://proxy.example.com \
#   --token-env ROXYLLM_BRIDGE_TOKEN -p http://127.0.0.1:8000/
# roxyllm bridge -c bridge.json -d   # daemon; logs to ./roxyllm-bridge.log

# Back on the proxy machine - use it like any other provider:
roxyllm proxy model scan bridge-<token_id>
```

Full guide: [Getting Started: bridge](../getting-started/bridge.md).

## 8 Troubleshooting Quick Reference

| Symptom | Fix |
|---|---|
| HTTP 401 on `/v1/*` | Wrong/revoked proxy key; rotate a still-valid current key with `roxyllm apikey rotate`, or create a new key with the account master or operator CLI |
| HTTP 403 on `POST /v1/keys` | Ordinary key used for delegated registration | Use the account master or ask the operator to register a key |
| HTTP 401 on `/api/v1/*` or locked Web UI | Management token missing/wrong (`LLMPROXY_MANAGEMENT_TOKEN`) |
| Model not reachable (403) | Model outside the account selection - fix with `account select` |
| HTTP 503 "bridge offline" | Bridge not connected - check `roxyllm proxy bridge list`, restart the bridge |
| HTTP 403 or WebSocket close 4403 | Check the exact hostname/client-IP allowlists; empty lists allow all |
| Port in use / permission denied | Choose a free `--port` / `--web-port` / `--bridge-port` (port 80 may need root) |

The full table is in the [Operations Manual, chapter 12](../operations/OperationsManual.md).
