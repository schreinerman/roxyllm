# RoxyLLM User Guide (English)

| Version | Date | Author |
|---|---|---|
| 0.1 (RoxyLLM 0.2.0) | 2026-12-16 | RoxyLLM project (MAInu agent, Task #0029) |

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
  the `roxyllm bridge` CLI; no inbound port needed.

RoxyLLM performs no inference itself - it sits in front of providers you
already run.

## 2 Concepts

| Concept | Meaning |
|---|---|
| Provider | A registered LLM backend: type (oMLX, ollama, mtplx, vmlx, llama.cpp, lm-studio, vllm, bridge), base URL, and the provider's own credentials (stored write-only) |
| Model | A model a provider exposes; discovered by scanning, with parameters (input/output modalities, attachment, context/output limits) |
| Account | A selection of providers (and optionally explicit models) plus its proxy keys |
| Proxy key | The credential a CLIENT presents to RoxyLLM (`Authorization: Bearer <key>`); stored as a SHA-256 hash only, generated keys are printed exactly once |
| Management token | The OPERATOR credential for the Web UI and `/api/v1/*` (`LLMPROXY_MANAGEMENT_TOKEN`); separate from proxy keys |
| Bridge token | A one-time credential (256-bit, hash-only) with which the `roxyllm bridge` CLI authenticates its outbound connection |
| openconfig.json | The client export in the opencode config format: proxy baseURL, the client's own key, all reachable models with their parameters, and a default `model` entry (the account's default-model pick when set, Task #0051) |

Security model in one sentence: clients see only their account's models and
their own key; providers see only RoxyLLM's forwarded requests; nobody ever
sees another party's credentials.

## 3 Install

Three ways - pick one:

1. **From source (development):** `bash install.sh` in `project/` (creates
   `.venv`, installs pinned dependencies, installs the package editable).
   See [Getting Started: proxy server, local (Python)](../getting-started/proxy-server-local.md).
2. **Prebuilt wheel:** `pip install roxyllm-<version>-py3-none-any.whl`
   (pure Python - one file for every architecture/OS with Python >= 3.11).
3. **Docker:** the compose stack (`docker compose up -d --build`).
   See [Getting Started: proxy server, Docker](../getting-started/proxy-server-docker.md).

All three install ONE console script, `roxyllm`, with two subcommands:
`roxyllm proxy ...` (proxy/management) and `roxyllm bridge ...` (bridge
client). The module entries `python -m roxyllm` and `python -m roxyllm.bridge`
work identically.

## 4 The Web UI

The proxy serves a self-contained Web UI (no external assets, no build
step):

- URL: `http://<host>:<web-port>/` (also `/ui`; in shared-port mode the UI
  is served at `/webui` and `/` + `/ui` forward there - the Docker image
  and the web preview use this mode; Task #0035).
- Login: the **management token** (`LLMPROXY_MANAGEMENT_TOKEN`), kept in
  sessionStorage only. Without a configured token every management request
  answers 401 (secure by default).

With the Web UI you can:

- register/unregister providers (type, base URL, credentials - write-only),
- scan a provider's models and set model parameters manually,
- manage accounts, their provider/model selections, and proxy keys,
- manage bridge tokens in the **Bridges** section - create (token shown
  exactly once, with a ready-to-copy `roxyllm bridge ...` command), list with
  live online/offline status, revoke,
- watch the status page (providers, models, accounts, keys, live bridge
  connections, per-token client activity) - clicking a token highlights
  its complete backward path (account, providers, reachable models) and
  lists the reachable models and the anonymized machine ids connected
  to it (Task #0038),
- download `openconfig.json`.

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

# 4. Create a proxy key for the account - printed EXACTLY ONCE:
roxyllm proxy key add <account_id> --label client-a
roxyllm proxy key list                      # records only, no key material

# 5. Serve:
roxyllm proxy serve --port 8000 --web-port 8080
#    defaults: proxy 127.0.0.1:8000, Web UI 127.0.0.1:80;
#    equal --port/--web-port runs ONE server (shared-port mode: the Web UI
#    is served at /webui, / and /ui forward there); binding port 80 needs
#    root/admin rights.
#    The ports also come from the environment (Task #0035) - assign
#    different ports for webui and proxy in an environment file:
#      LLMPROXY_PORT=8000 LLMPROXY_WEB_PORT=8080 roxyllm proxy serve
#    (CLI flags override the environment).
```

`run.sh` wraps the same CLI: `bash run.sh serve ...`,
`bash run.sh provider add ...`, etc.

## 6 Using the Proxy as a Client

### 6.1 Endpoints

| Endpoint | Auth | Purpose |
|---|---|---|
| `GET /health` | none | Liveness (`{"status": "ok"}`) |
| `GET /v1/models` | proxy key | The account's reachable models |
| `POST /v1/chat/completions` | proxy key | OpenAI-compatible chat completion, forwarded to the provider |
| `GET /openconfig.json` | proxy key | Ready-to-use opencode config for this key |

### 6.2 Calling a model

The `model` field of `/v1/chat/completions` accepts:

- the **full reference** `<provider_id>/<model_id>` (e.g. `local-qwen/qwen3`),
- a **bare model id or alias** that is unique inside the account's reachable
  set (e.g. `qwen3` or `coder`), or
- a **friendly selector** such as `Backend A/coder`, as returned by the
  opencode export. `GET /v1/models` uses bare client handles as `id`, shows
  aliases and marks the account default; it does not use raw provider ids.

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

Download the export with the client's own key and point opencode at it:

```bash
curl -H "Authorization: Bearer <proxy-key>" \
     http://127.0.0.1:8000/openconfig.json -o opencode.json
```

The export contains the proxy's `baseURL` (with `/v1`), the client's own
key, and all reachable models with their parameters. Provider and model map
keys are friendly display labels/aliases, not raw provider ids; the root
`model` selects the account default. It carries BOTH the legacy `provider`
block (deprecated but still loaded by opencode v2.3.0) and the V2 `providers`
block (V2 wins per provider when both are present); V2 `modelID` is the full
internal reference, so routing is exact even when the same model id sits on
several reachable providers. An account with no reachable models gets empty
provider blocks and no `model` key.

## 7 Bridging a Local Provider

Local providers behind NAT/firewall (laptop, home server) connect OUTBOUND
to the proxy with a one-time bridge token - no inbound port, encrypted
(`wss://`) whenever the proxy URL is https. Only the requests RoxyLLM itself
builds travel through the bridge; no client key, credential stored on the
proxy or bridge token reaches the local provider. If the local provider
itself requires an API key, pass it to the bridge with `--provider-key-env`
(it stays on the bridge machine and is sent as `Authorization: Bearer`).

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
| HTTP 401 on `/v1/*` | Wrong/revoked proxy key; check `roxyllm proxy key list`, create a new key |
| HTTP 401 on `/api/v1/*` or locked Web UI | Management token missing/wrong (`LLMPROXY_MANAGEMENT_TOKEN`) |
| Model not reachable (403) | Model outside the account selection - fix with `account select` |
| HTTP 503 "bridge offline" | Bridge not connected - check `roxyllm bridge list`, restart the bridge |
| Port in use / permission denied | Choose a free `--port` / `--web-port` (port 80 needs root) |

The full table is in the [Operations Manual, chapter 12](../operations/OperationsManual.md).
