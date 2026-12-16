# Getting Started: RoxyLLM Bridge (Local LLM Providers)

| Version | Date | Author |
|---|---|---|
| 0.1 (RoxyLLM 0.2.0) | 2026-12-16 | RoxyLLM project (MAInu agent, Task #0029) |

The bridge onboards an LLM provider running on a machine behind
NAT/firewall (laptop, home server - e.g. llama.cpp, vLLM, LM Studio) into a
RoxyLLM proxy running elsewhere. The bridge CLI connects **outbound** via
WebSocket (`WS /bridge`; encrypted `wss://` whenever the proxy URL is
https) - no inbound port has to be opened and nothing has to be installed in
the local network. Only the requests the proxy itself builds travel through
the bridge; no client proxy key, no provider credential and no bridge token
ever reaches the local provider.

Prerequisites:

- A running RoxyLLM proxy (see
  [proxy-server-local.md](proxy-server-local.md) or
  [proxy-server-docker.md](proxy-server-docker.md))
- A local LLM provider reachable on the local machine (e.g.
  `http://127.0.0.1:8000/` for llama.cpp)
- RoxyLLM installed on BOTH machines (the proxy machine and the local
  provider machine - the wheel installs anywhere with Python >= 3.11)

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
| `-u, --url` | Proxy URL (`http://` or `https://`; https gives the encrypted `wss://` channel) |
| `--token-env VAR` | Read the bridge token from environment variable VAR (RECOMMENDED - `-t TOKEN` puts the token in argv, which is world-readable and lands in the shell history) |
| `-p, --provider-url` | The LOCAL provider URL the bridge serves |
| `--name` | Display name of the bridged provider (default: the token label) |
| `--provider-insecure` | Do not verify the TLS certificate of the LOCAL provider only (self-signed certs; the proxy connection stays verified) |
| `--timeout` | Per-request timeout in seconds (default 120) |

The CLI reconnects automatically (backoff 1 s to 30 s). On a revoked token
it gives up immediately (no endless retry). The token is never logged.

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
| Chat returns HTTP 503 "bridge offline" | The bridge is not connected - check `roxyllm bridge list` (proxy side) or `GET /api/v1/bridges`; restart the bridge CLI |
| `roxyllm bridge`: "the proxy rejected the bridge token" | Token wrong or revoked - check `roxyllm bridge list`, create a new token; the CLI deliberately does not retry this |
| Bridge connects but the proxy does not see the token entry | Token was created via CLI after the proxy start (server caches the data dir) - restart the proxy or create the token via the management API |
| Local provider unreachable through the bridge | Check the local provider URL (`-p`) and that the provider is up on that machine |
