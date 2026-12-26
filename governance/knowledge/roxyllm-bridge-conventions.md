---
id: roxyllm-bridge-conventions
kind: knowledge
level: project
binding: informational
topics: bridge, websocket, relay, bridge token, cli, provider bridge, conventions
title: roxyllm provider bridge conventions
---

# roxyllm provider bridge conventions

Facts learned while building the provider bridge (Task #0015, ADR-0003),
including automatic token rotation (Task #0089).
Apply these in any follow-up work on the bridge (streaming, Web UI bridge
management, multi-connection tokens).

## Wire protocol (WS /bridge)

- Frame flow: bridge sends `{"type":"hello","token",...,"provider_url",...,"name"}`
  within `HELLO_TIMEOUT` (10 s, injectable via `create_app(bridge_hello_timeout=...)`);
  proxy answers `{"type":"hello_ok","provider_id"}`; relay frames carry
  `request_id`, JSON bodies base64-encoded.
- Close codes: 4400 bad hello / hello timeout / invalid provider URL,
  4401 bad or revoked token (no oracle - the detail never reveals whether the
  token exists), 1011 internal. Application range 4400-4499.
- Frame content is NEVER logged (the hello carries the plaintext token);
  error paths log exception type names only (HARD-003).

## Automatic bridge token rotation (Task #0089)

- Rotation uses the existing authenticated WebSocket after `hello_ok`;
  it does not create a new connection or use the proxy client API key
  endpoint. Bridge -> proxy:
  `{"type":"rotate_token","token":"<new-token>"}`. Proxy -> bridge:
  `{"type":"token_rotated"}` on success or `{"type":"rotation_error"}`
  on rejection. Error frames never contain frame content or token material.
- `BridgeService.rotate_token` calls
  `ConfigStore.replace_bridge_token`: only the dedicated token's SHA-256
  hash changes. Token ID, label, creation timestamp, provider ID
  `bridge-<token_id>`, scanned models, and account routing stay intact.
  Plaintext is never stored in `config.json`, logged, listed, or returned
  by the rotation response.
- `rotation_interval` is a finite non-negative number of seconds in the
  bridge config, default `0` (disabled). `--rotation-interval` overrides
  the config value. Only a token sourced from the config file is rotated;
  CLI `-t`/`--token-env` credentials remain authoritative and prevent
  config rewriting.
- The client atomically updates the config before requesting server
  rotation, preserving other settings and mode `0600`. A config-backed
  `token_env` becomes plaintext `token` with mode `0600`; explicit
  rejection restores the environment-based form.
- A config write failure skips the rotation request. Explicit rejection
  rolls back the old credential. An unconfirmed rotation (timeout or
  disconnect) retains the new config token and permits one previous-token
  fallback on reconnect; an accepted reconnect clears it, and overlapping
  rotations wait for that state to resolve.

## Provider record

- A connecting bridge owns the provider record `bridge-<token_id>`
  (`bridge_provider_id`), type `"bridge"` - deterministic id, stable across
  restarts/reconnects, no extra stored reference.
- Reconnects update the record IN PLACE (`ConfigStore.update_provider`);
  remove+add would cascade-delete the scanned models (same reason accounts
  update in place).
- `Provider.base_url` normalizes: strip + drop trailing `/` (pydantic
  validator). The bridge CLI also rstrips its `-p` URL. Compare accordingly
  in tests.

## Threading / relay model

- `BridgeTransport` runs in a worker thread (FastAPI sync routes /
  `run_in_threadpool`); the WebSocket connection lives in the server event
  loop. Handoff is `asyncio.run_coroutine_threadsafe`
  (`bridge/transport.py:asyncio_run_coroutine` - the single home for it).
- Offline/revoked/lost -> `BridgeUnavailable` (subclass of
  `httpx.ConnectError`) -> forwarder 503 `BridgeOffline`; timeouts ->
  `httpx.ReadTimeout`. Messages are fixed - never frame content.
- `RELAY_TIMEOUT` (120 s) mirrors `forwarding.FORWARD_TIMEOUT` but is
  defined in `bridge/registry.py` to keep the package import-free of proxy.

## Gotchas verified the hard way

- **ConfigStore caches at construction.** A running server does NOT see
  records another process writes to `config.json` afterwards (CLI `bridge
  add`/`account add` while `serve` runs = invisible; the smoke test hit
  exactly this). Runtime surface = the management API; CLI-created records
  require a server restart. Plan smoke/e2e flows accordingly: offline
  setup first, then start the server.
- **httpx >= 0.29: `request.url.query` is `bytes`** - decode before putting
  it into a string frame (`transport.py` does).
- **websockets >= 14: the received close frame is `exc.rcvd`**, not the
  legacy `exc.rcvd_close` (object or `(code, reason)` tuple).
  `cli.py:_close_code` handles all three shapes; keep it that way.
- **starlette TestClient WebSockets**: server close codes propagate via
  `WebSocketDisconnect.code`; but a TestClient POST that awaits a bridge
  response DEADLOCKS unless something answers on the same portal - relay
  tests need a real uvicorn server in a thread
  (`tests/integration/test_bridge_stub_server.py`).
- The management revoke (`DELETE /api/v1/bridges/{id}`) removes the token
  record AND disconnects the live bridge; the CLI-only revoke (`roxyllm
  bridge revoke`) takes effect on the next relayed request (the transport
  checks `is_token_active` per request) - it cannot reach the in-memory
  registry of a running server.

## Config file and daemon mode (Task #0034)

- Bridge config JSON (`-c/--config PATH`): keys `proxy_url`,
  `token`/`token_env`, `provider_url`, `name`, `provider_insecure`,
  `provider_key`/`provider_key_env`, `timeout`, `rotation_interval`.
  Unknown keys, wrong types and the two mutually exclusive credential pairs
  are rejected; CLI options override the file's values (`resolve_settings`
  is the single merge point). See the rotation section above for interval,
  credential-source, atomic-update, and reconnect semantics.
- `-w/--write-config PATH` writes the effective config and exits:
  env-based credentials as NAMES (`resolve_env=False` - the values are
  NOT read, so the file can be written from any shell), value-based ones
  as plaintext with mode 0600 + a stderr warning that never echoes the
  value (HARD-003). `-w` wins over `-d` (writes, exits, no fork).
- `-d/--daemon`: POSIX double fork (`_posix_detach` - the parent
  reports the daemon PID via a pipe + `select` timeout and `os._exit`s;
  the daemon child has its own session, stdio to `--daemon-log`
  (default `./roxyllm-bridge.log`, mode 0600), umask 0o077). Windows has
  no `os.fork`: `_windows_detach` re-execs `python -m roxyllm.bridge`
  with `DETACHED_PROCESS` + the hidden `--daemon-child` flag. The daemon
  keeps the reconnect loop, so proxy restarts/outages are survived.
- The token never reaches the daemon log: log lines carry exception type
  names only (verified by the live smoke in `tasks/logs/0034/`).

## Credential-class separation (enforced by tests)

- A bridge token authenticates the WS connection (the initial hello and
  subsequent rotation frames) only: it is rejected (401) on `/v1/*` and
  `/api/v1/*` (`test_bridge_server.py`). It is distinct from a proxy client
  API key; `/v1/apikey/rotate` rotates that client key, not a bridge token.
- Nothing travels through the tunnel except the requests the proxy itself
  constructs: no client proxy key, no bridge token reaches the local
  provider (HARD-001, verified end-to-end in the integration test and the
  smoke evidence `tasks/logs/0015/`).
- LOCAL provider key (Task #0033): the bridge CLI may receive the LOCAL
  provider's own API key (`--provider-key KEY` / `--provider-key-env VAR`,
  mutually exclusive, optional; `resolve_provider_key` rejects empty
  values). `BridgeClient._handle_request` then adds
  `Authorization: Bearer <key>` to EVERY relayed request - the only
  credential the bridge ever adds. The key NEVER crosses the WS tunnel, is
  never stored by the proxy (no ConfigStore/SecretsStore record), never
  logged (error frames carry exception types only; `test_bridge_cli.py`
  proves all of this). A bridge provider record still has no stored
  credential: the e2e test's "no Authorization header" assertion stays
  valid for bridges started without the flag.

## Listener topology and network allowlists (Task #0079, ADR-0008)

- `roxyllm serve` configures proxy, WebUI and bridge bind hosts/ports
  independently. The bridge port defaults to the proxy port;
  `LLMPROXY_BRIDGE_PORT` and `--bridge-port` override it, with CLI taking
  precedence. The default bind host is `0.0.0.0`.
- Listeners share only when both bind host and port match. Equal numeric
  ports on different hosts stay independent. All listeners share the
  stores, bridge registry and activity tracker in one process.
- An omitted WebUI/bridge host inherits the host of a shared surface;
  explicit hosts win. A distinct bridge port defaults to `0.0.0.0`.
- `LLMPROXY_ALLOWED_HOSTNAMES` / `--allowed-hostname` and
  `LLMPROXY_ALLOWED_IPS` / `--allowed-ip` are optional exact allowlists.
  Empty lists allow all. Host matching uses the normalized Host header;
  IP matching uses the ASGI client address, not a forwarded-header hint.
- Rejected HTTP requests return 403. Rejected WebSocket handshakes are
  accepted and closed with 4403 so clients receive the application close
  code; no bridge route or token validation runs for the rejected request.
- The management API returns `bridge_url` for a dedicated bridge listener;
  the WebUI prefers it and falls back to the same origin for direct app
  factory use.