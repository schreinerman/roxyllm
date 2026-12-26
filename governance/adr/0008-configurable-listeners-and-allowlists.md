# ADR-0008: Configurable listener topology and network allowlists

- Status: accepted
- Date: 2026-12-26
- Task: #0079 (Port for RoxyLLM bridge)
- Governance: P-001, P-002, P-003, STD-001

## Context and Problem Statement

RoxyLLM previously exposed the proxy, WebUI and provider bridge through a
fixed combination of proxy and WebUI ports. Operators need to place the
bridge on its own listener, or deliberately share one listener with either
or both HTTP surfaces. They also need an optional network boundary for
exact request hostnames and client IP addresses without changing the
application authentication model.

The existing shared-port behavior must remain compatible: the bridge port
defaults to the proxy port, and an omitted WebUI or bridge host inherits
the host of a listener it shares. A distinct listener defaults to
`0.0.0.0`.

## Decision Drivers

- Preserve existing shared-port deployments and the bridge CLI URL flow.
- Support independent WebUI, proxy and bridge bind hosts and ports,
  including pairwise sharing and three distinct listeners.
- Share stores, the bridge registry and activity tracking across listeners
  in one process.
- Keep the default bind host `0.0.0.0`; empty hostname and client-IP
  allowlists preserve allow-all behavior.
- Reject disallowed HTTP requests with 403 and disallowed WebSocket
  connections with application close code 4403.
- Give the management API and WebUI a usable URL for a dedicated bridge
  listener.

## Considered Options

1. Independent host/port configuration with exact-pair listener grouping
   (chosen).
2. Port-only listener grouping. Rejected because equal numeric ports on
   different bind hosts must remain independent.
3. Always create three listeners. Rejected because it breaks existing
   shared-port deployments and exposes unnecessary listeners.
4. Separate processes for each surface. Rejected because it duplicates
   service lifecycle and shared-state management without a requirement.
5. Put allowlisting only in a reverse proxy. Rejected because direct
   RoxyLLM listeners also need the optional boundary.

## Decision Outcome

`roxyllm serve` resolves each surface independently. CLI flags take
precedence over `LLMPROXY_PORT`, `LLMPROXY_WEB_PORT` and
`LLMPROXY_BRIDGE_PORT`; the bridge port defaults to the proxy port. The
default bind host is `0.0.0.0`. When a WebUI or bridge host is omitted and
its port matches another surface, it inherits that surface host so the
existing shared-port default is preserved. Explicit hosts always win.

Listeners are grouped by the complete `(bind host, bind port)` pair. A
shared pair uses one app containing the selected surfaces. Other pairs get
separate apps in the same process. All apps receive the same stores, bridge
registry and activity tracker. Every unique socket is bound before any
server starts, preventing a partial startup when an address is busy.

`WS /bridge` is registered only on a listener whose exact host+port group
includes the bridge surface. It can share the proxy or WebUI listener, or
use the dedicated bridge listener. A proxy-only or WebUI-only listener does
not gain the route when the bridge has a distinct pair; the dedicated
bridge app exposes only liveness and `WS /bridge`.

Optional exact allowlists are configured with repeatable CLI options or
`LLMPROXY_ALLOWED_HOSTNAMES` and `LLMPROXY_ALLOWED_IPS`. Hostnames are
normalized case-insensitively and without a port or trailing dot; client
IPs are normalized as IP addresses and matched against the ASGI client
address, not a forwarded-header hint. Both lists are ANDed when present.
Empty lists allow all. The checks apply to HTTP and WebSocket requests on
all surface factories. Rejected HTTP requests return 403 and rejected
WebSocket connections close with application code 4403. Security-header
middleware is outside the allowlist middleware, so HTTP 403 responses
retain the security headers.

The management API returns an optional `bridge_url` based on listener identity.
A shared management/bridge listener reuses the request origin; a dedicated
listener uses its configured port and explicit bind host, with wildcard binds
falling back to the request hostname. This keeps same-port/different-host
configurations correct. The WebUI uses that URL for the bridge command and
retains the same-origin fallback for direct app-factory use.

## Consequences

- Operators can run three distinct listeners, any pairwise shared
  configuration, or one shared host/port for all surfaces.
- Existing deployments keep their previous shared-port defaults.
- Allowlists reduce exposure but do not replace proxy/bridge authentication;
  TLS and credential protection remain required.
- A dedicated bridge listener requires its host/port to be reachable by the
  bridge client and published by the deployment configuration unless it
  shares the exact host+port pair with another surface. The bridge client
  still dials out; no inbound path into the local provider network is
  required. Container host ports and container bind ports remain distinct.
- Listener and allowlist behavior is covered by unit and real-process
  integration tests.

## Verification

Final verification on 2026-12-26:

- Full suite: **516 tests passed**, with one existing
  `StarletteDeprecationWarning`.
- OpenAPI contract tests: **15 passed**.
- Ruff: **all checks passed** for `src`, `tests` and `scripts`.
- Static deployment checks: Compose and OpenAPI YAML parsed; Dockerfile CMD
  expansion passed for defaults, direct-image proxy-port override and Compose
  listener ports; the healthcheck command was preserved. GitHub `actionlint`
  passed. Yamllint completed with warnings only (Azure comment indentation and
  OpenAPI comment spacing); `gitlab-ci-local` was unavailable.
- Browser smoke: **passed**; the WebUI bridge command used the dedicated
  bridge listener URL, with no browser page or console errors.
- PDF rebuilds and content checks passed for OVERVIEW, ARCHITECTURE, both
  operations manuals and the user guide.

Evidence is stored in `project/agent-memory/tasks/logs/0079/`.
