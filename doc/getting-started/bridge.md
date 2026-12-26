# Getting Started: RoxyLLM Bridge (Local LLM Providers)

| Version | Date | Author |
|---|---|---|
| 0.1 (RoxyLLM 0.2.0) | 2026-12-16 | RoxyLLM project (MAInu agent, Task #0029) |

The bridge onboards an LLM provider running on a machine behind
NAT/firewall (laptop, home server - e.g. llama.cpp, vLLM, LM Studio) into a
RoxyLLM proxy running elsewhere. The bridge CLI connects **outbound** via
WebSocket (`WS /bridge`; encrypted `wss://` whenever the proxy URL is
https). The bridge machine needs no inbound port and nothing has to be
installed in the local network. A dedicated server-side bridge listener must
still be reachable or published unless it shares a proxy or WebUI listener.
Only the requests the proxy itself builds travel through the bridge; no client
proxy key, proxy-stored provider credential or bridge token reaches the local
provider. An operator-supplied local-provider key is sent only to that local
provider, as described below.

Prerequisites:

- A running RoxyLLM proxy (see
  [proxy-server-local.md](proxy-server-local.md) or
  [proxy-server-docker.md](proxy-server-docker.md))
- A local LLM provider reachable on the local machine (e.g.
  `http://127.0.0.1:8000/` for llama.cpp)
- RoxyLLM installed on BOTH machines (the proxy machine and the local
  provider machine - the wheel installs anywhere with Python >= 3.11)

## Listener and bridge URL

The proxy process has independent proxy, WebUI and bridge listeners. The
bridge port defaults to the proxy port; an omitted bridge host inherits the
host of a surface with a matching port. Surfaces share a listener only when
BOTH final bind host and port match. `WS /bridge` is present only on a
listener that includes the bridge surface. A dedicated listener must be
reachable by bridge clients; the outbound bridge connection does not publish
that listener for them.

The management API's `bridge_url` is an **HTTP listener URL**, not a `ws://`
or `wss://` URL and it does not include `/bridge`. Shared management/bridge
listeners reuse the request origin; a dedicated listener uses its configured
port and explicit bind host, with wildcard binds falling back to the request
hostname. This preserves listener identity when another surface has the same
numeric port on a different host. The WebUI prefers this value and uses a
same-origin fallback when it is null. The bridge CLI derives the WebSocket URL
from the HTTP scheme and appends `/bridge`.

Optional exact allowlists can restrict normalized Host-header hostnames and
client IP addresses. Empty or unset lists allow all; when both lists are set
they are ANDed. Rejected HTTP requests answer **403**, and rejected
WebSockets close with application code **4403**. These checks do not replace
bridge authentication or TLS.

## 1 Create a Bridge Token (proxy machine)

```bash
roxyllm proxy bridge add --label laptop
```

The plaintext token is printed **exactly once** - only its SHA-256 hash is
stored (like proxy keys). Note the `token_id` from the record.

Alternatively create the token in the **Web UI** (Bridges section, login with
the management token): the token is shown exactly once there, together with a
ready-to-copy `roxyllm bridge ...` command; the list shows each token's live
online/offline status and a Revoke button.

Important: a RUNNING proxy server caches the data directory at construction.
Create the token BEFORE starting the server - or create it through the
management API / Web UI (`POST /api/v1/bridges`, operator token) while the
server runs, which the running server sees immediately.

## 2 Start the Bridge (local provider machine)

```bash
export ROXYLLM_BRIDGE_TOKEN='<bridge-token>'
roxyllm bridge -u https://proxy.example.com \
  --token-env ROXYLLM_BRIDGE_TOKEN \
  -p http://127.0.0.1:8000/
```

| Flag | Meaning |
|---|---|
| `-u, --url` | Bridge listener URL (`http://` or `https://`; https gives the encrypted `wss://` channel). Use the HTTP `bridge_url` shown by the WebUI when it is available |
| `--token-env VAR` | Read the bridge token from environment variable VAR (RECOMMENDED - `-t TOKEN` puts the token in argv, which is world-readable and lands in the shell history) |
| `-p, --provider-url` | The LOCAL provider URL the bridge serves |
| `--name` | Display name of the bridged provider (default: the token label) |
| `--provider-insecure` | Do not verify the TLS certificate of the LOCAL provider only (self-signed certs; the proxy connection stays verified) |
| `--provider-key-env VAR` | Read an API key for the LOCAL provider from environment variable VAR (RECOMMENDED - `--provider-key KEY` puts the key in argv). The bridge then sends `Authorization: Bearer <key>` to the local provider - use this when the local provider requires authentication (Task #0033) |
| `--timeout` | Per-request timeout in seconds (default 120) |
| `--rotation-interval SECONDS` | Automatically rotate the dedicated bridge token when the token comes from the config file; default `0` disables rotation. The CLI value overrides the config file (Task #0089) |
| `-c, --config PATH` | Bridge config JSON file with all parameters (see below); command-line options override its values (Task #0034) |
| `-w, --write-config PATH` | Write the effective config (all parameters) to the JSON file PATH and exit (Task #0034) |
| `-d, --daemon` | Daemonize: run the bridge in the background (Task #0034) |
| `--daemon-log PATH` | Log file of the daemonized bridge (default `./roxyllm-bridge.log`, Task #0034) |

The CLI reconnects automatically (backoff 1 s to 30 s). On a revoked token
it gives up immediately (no endless retry). The token is never logged.

The provider key (if given) stays on the bridge machine: it is never sent
to the proxy, never stored there, and never logged.

## 2a Config File and Daemon Mode (Task #0034)

Instead of passing all flags every time, write a bridge config JSON file
once and run the bridge from it - optionally as a background daemon:

```bash
# 1. Write the config from all parameters (the file gets mode 0600):
roxyllm bridge -w bridge.json \
  -u https://proxy.example.com \
  --token-env ROXYLLM_BRIDGE_TOKEN \
  -p http://127.0.0.1:8000/ --name laptop

# 2. Run the bridge from the config file:
roxyllm bridge -c bridge.json

# 3. Or daemonize it (runs in the background; logs to ./roxyllm-bridge.log):
roxyllm bridge -c bridge.json -d --daemon-log /var/log/roxyllm-bridge.log
# -> "bridge daemon started (pid 12345); log: /var/log/roxyllm-bridge.log"
#    Stop it with: kill 12345
```

Config file format (all keys optional except the three required ones;
command-line options override the file's values):

```json
{
  "proxy_url": "https://proxy.example.com",
  "token_env": "ROXYLLM_BRIDGE_TOKEN",
  "provider_url": "http://127.0.0.1:8000/",
  "name": "laptop",
  "provider_insecure": false,
  "provider_key_env": "ROXYLLM_LOCAL_PROVIDER_KEY",
  "timeout": 120,
  "rotation_interval": 3600
}
```

- `token` / `provider_key` (plaintext values) are accepted as an
  alternative to `token_env` / `provider_key_env` - each pair is mutually
  exclusive. Unknown keys and wrong types are rejected with a clear error.
- `-w` writes environment-based credentials as env var NAMES (the values
  are NOT read, so the file can be written from any shell); a plaintext
  `-t`/`--provider-key` value IS written to the file (mode 0600) with a
  warning on stderr - prefer `--token-env` / `--provider-key-env`.
- `-d` daemonizes (POSIX: double fork, own session, stdio to the log
  file; Windows: detached re-exec). The bridge keeps the automatic
  reconnect loop, so it survives proxy restarts and network outages.

### Automatic bridge token rotation (Task #0089)

`rotation_interval` is a finite number of seconds greater than or equal to
`0`; the default `0` disables rotation. A positive value starts the
interval-based rotation schedule. `--rotation-interval SECONDS` overrides
the config value, including an explicit `0` to disable it.

Rotation applies only when the bridge was started with `-c` and its bridge
token came from that config file (`token` or `token_env`). A CLI `-t` or
`--token-env` value remains authoritative: the config is not rewritten and
automatic rotation is disabled for that invocation.

At each interval the client generates a new token, atomically updates the
config while preserving its other settings and owner-only mode `0600`, and
then requests rotation on the existing authenticated WebSocket. The proxy
replaces only the dedicated bridge token hash. The token ID, provider ID
`bridge-<token_id>`, scanned models, and account routing remain unchanged.
A config-backed `token_env` becomes a plaintext `token` in the config so the
new credential survives reconnects; rollback restores the original
`token_env` form. Token material is never logged or exposed.

If the config write fails, no rotation request is sent and the current
credential remains active. An explicit proxy rejection restores the old
credential, including the environment-based config form. If rotation cannot
be confirmed because of a timeout or disconnect, the new config token is
retained and the previous token is kept as a one-time fallback during
reconnect; an accepted reconnect clears that fallback. Another rotation
waits until this fallback state is resolved.

This mechanism rotates only the dedicated bridge token. It does not use or
change the proxy client API key endpoint `/v1/apikey/rotate`, which belongs
to a separate credential class.

## 3 Use the Bridged Provider (proxy machine)

The bridged machine is now a first-class provider with the deterministic id
`bridge-<token_id>` and type `bridge`:

```bash
roxyllm proxy model scan bridge-<token_id>       # discover its models
roxyllm proxy bridge list                        # token records + live status
```

Then select it in an account and serve it like any other provider (proxy
key, account scoping, `openconfig.json`):

```bash
roxyllm proxy account select <account_id> --provider-id bridge-<token_id>
```

A new bridge connection refreshes the provider record underneath; scanned
models are preserved.

## 4 Revoke a Bridge Token

```bash
roxyllm proxy bridge revoke <token_id>
```

Or via the management API: `DELETE /api/v1/bridges/<token_id>` - this
disconnects a live bridge immediately. A revoked bridge answers chat requests
with HTTP 503 ("bridge offline"); the provider record is preserved. Create a
new token (step 1) to onboard the machine again.

## 5 Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Chat returns HTTP 503 "bridge offline" | The bridge is not connected - check `roxyllm proxy bridge list` (proxy side) or `GET /api/v1/bridges`; restart the bridge CLI |
| `roxyllm bridge`: "the proxy rejected the bridge token" | Token wrong or revoked - check `roxyllm proxy bridge list`, create a new token; the CLI deliberately does not retry this |
| Bridge connects but the proxy does not see the token entry | Token was created via CLI after the proxy start (server caches the data dir) - restart the proxy or create the token via the management API |
| Bridge connection refused or cannot reach the listener | A dedicated server-side bridge listener must be reachable or published unless it shares an existing listener |
| HTTP 403 or WebSocket close 4403 | Check the exact normalized hostname/client-IP allowlists; empty lists allow all |
| Local provider unreachable through the bridge | Check the local provider URL (`-p`) and that the provider is up on that machine |
