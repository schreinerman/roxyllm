# ADR-0003: Provider bridge - outbound WebSocket channel for local LLM providers

- Status: accepted
- Date: 2026-12-15
- Task: #0015 (Proxy Bridge Local LLM Provider)
- Governance: P-003 (secure by design), STD-001 (secure by default), STD-005/STD-006 (contract-first, tested), REQ-100, HARD-001..HARD-004

## Context and Problem Statement

Task #0015 must let a LOCAL LLM provider (llama.cpp, vLLM, LM Studio, oMLX on
a laptop or home server) be used through the llm proxy, even though the local
provider sits behind NAT/firewall and is only reachable from its own machine.
The task fixes the operator-facing shape: a one-time-generated bridge token and
a CLI `llm-proxy-bridge -u <proxy-url> -t <token> -p <local-provider-url>`.

Three constraints shape the design:

- The proxy must gain NO inbound path into the local network (the bridge runs
  behind NAT; nothing may be opened there). This constrains the bridge
  machine, not the proxy's ability to expose a configured server-side bridge
  listener (ADR-0008).
- The bridge token is a NEW credential class: it authenticates the bridge
  connection only - never clients on `/v1/*`, never operators on `/api/v1/*`
  (the surfaces of ADR-0002 stay disjoint).
- The bridged provider must be a FIRST-CLASS provider: accounts select it
  (HARD-004), models scan through it (REQ-002), it appears in the proxy key
  flow, the openconfig export (REQ-005) and the Web UI like any other
  provider.

## Decision Drivers

- Least privilege (STD-001): the bridge may only serve requests the proxy
  constructs itself (model list, chat completions) to the local URL it
  declared; no client header, proxy key, or bridge token may travel through
  the tunnel (HARD-001, HARD-003).
- No plaintext secret at rest (REQ-100): the token is stored as a SHA-256
  hash only and delivered exactly once - the established proxy-key pattern.
- KISS / YAGNI (P-001, Hard Rule #15): no new protocol or service; the
  original shared-listener topology used no new port. Reuse httpx,
  FastAPI/WebSocket, and the existing provider stack. ADR-0008 (Task #0079)
  later permits a dedicated server-side bridge listener when configured.
- Testability in all three pipelines (STD-003/STD-005, HARD-005): the relay
  must be unit-testable without sockets (transport injection).

## Considered Options

1. Outbound WebSocket bridge with a one-time bridge token (chosen).
2. Inbound connections: the proxy dials the local provider directly.
3. Reverse SSH tunnel per local provider.
4. Local provider polls the proxy for queued requests (no persistent
   channel).

## Decision Outcome

Option 1: the `llm-proxy-bridge` CLI dials OUT to `WS /bridge` on the
configured proxy or bridge listener (`wss://` when the proxy URL is https -
the channel is encrypted in transit) and authenticates with the bridge token
in its `hello` frame:

- **Token class** (same pattern as proxy keys, ADR-0001/ADR-0002): generated
  with `secrets` (256 bits), stored only as a SHA-256 hash in the
  `bridge_tokens` ConfigStore section, resolved in constant time, plaintext
  delivered exactly once (CLI `llmproxy bridge add` / management API
  `POST /api/v1/bridges`). Revocation removes the record; a live connection
  is torn down immediately by the management API, and the CLI-only revoke
  path takes effect on the next relayed request (per-request token check in
  the transport).
- **First-class provider record**: a connecting bridge creates/updates the
  provider `bridge-<token_id>` (type `"bridge"`, deterministic id derived
  from the token). Reconnects update the record IN PLACE
  (`ConfigStore.update_provider`) so scanned models survive. Accounts,
  scanning, forwarding, openconfig and the Web UI work unchanged.
- **Relay transport**: `BridgeTransport` (an `httpx.BaseTransport`) relays
  the proxy's httpx calls over the live WebSocket connection via
  `asyncio.run_coroutine_threadsafe` (the transport runs in a worker thread;
  the connection lives in the server event loop). Frames are JSON with
  base64 bodies; bodies never carry client headers or credentials.
- **Failure mapping**: offline/revoked/lost bridge -> `BridgeUnavailable`
  (an `httpx.ConnectError` subclass) -> forwarder answers 503
  (`BridgeOffline`); bridge-side errors and timeouts get FIXED messages -
  frame content never leaks (HARD-003).
- **CLI hardening**: `-t <token>` works as specified, but `--token-env VAR`
  is recommended (argv is world-readable on most systems); the token is
  never logged in any mode; reconnect uses exponential backoff (1s..30s) and
  a rejected token ends the run immediately (no retry loop on 4401).

### Listener topology clarification (Task #0079/ADR-0008)

The original no-new-port constraint applied only to the original
shared-listener topology. The bridge client still dials OUT to `WS /bridge`.
A dedicated server-side bridge listener must be reachable by that client and
published by the deployment unless it shares the exact host+port pair with
another surface. This does not require an inbound path into the local
provider network.

Option 2 was rejected: it violates the NAT premise and opens inbound surface
on the proxy per provider (security + operations). Option 3 was rejected:
SSH keys/tunnels per provider are heavy operator burden and duplicate what
the token + WebSocket already provide (KISS). Option 4 was rejected: polling
adds latency, idle load, and a queue state machine for no requirement gain.

### Positive Consequences

- Local providers behind NAT work with zero inbound configuration on the
  bridge/local-provider machine. A dedicated proxy-side bridge listener must
  still be reachable/published unless shared (ADR-0008).
- One credential class, one storage pattern, one delivery pattern - the
  bridge introduces no new security concepts.
- The whole existing stack (accounts, scanning, forwarding, UI, export)
  serves bridge providers without modification.

### Negative Consequences

- Live connections are in-memory: a proxy restart drops bridges until the
  CLI reconnects (by design - the CLI reconnects automatically).
- Streaming (SSE) chat completions are not relayed yet (buffered responses
  only); revisit when a requirement asks for it.
- Bridge management in the Web UI is deferred (bridge providers appear as
  normal providers; token management is CLI/API).
- A dedicated bridge listener adds a proxy-side reachability and publication
  requirement; sharing the exact host+port pair avoids an additional listener
  (ADR-0008).

## Verification

`tests/unit/test_bridge_tokens.py` (hash-only storage, one-time delivery,
in-place provider update, CLI), `tests/unit/test_bridge_server.py` (WS
protocol: 4400/4401/hello timeout, reconnect, credential-class separation,
log hygiene), `tests/unit/test_bridge_relay.py` (relay round trips, timeout,
offline/revoked mapping, registry), `tests/integration/test_bridge_stub_server.py`
(real uvicorn + real bridge CLI + stub local provider: scan, chat, account
scoping, revoke -> 503, CLI gives up on revoked token),
`tests/unit/test_openapi_contract.py` pins the bridge management operations
(P-002). Smoke evidence: `agent-memory/tasks/logs/0015/`.
