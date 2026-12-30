# ADR-0002: Operator authentication for the management API

- Status: superseded by ADR-0011 (narrow account master-token exception)
- Date: 2026-12-14
- Task: #0011 (Management API for Web UI)
- Governance: P-003 (secure by design), STD-001 (secure by default), STD-004 (NIS2/CRA), REQ-006

## Context and Problem Statement

Task #0011 adds an authenticated management API (`/api/v1/*`) so the Web UI
(REQ-006, Task #0012) can configure the proxy: providers, models, accounts
and proxy keys. REQ-006 requires a decision on the operator authentication
model for this surface and an ADR whenever it deviates from the existing
proxy-key scheme - which it does, deliberately.

The existing scheme authenticates CLIENTS: `Authorization: Bearer <proxy
key>` resolves a proxy key hash to an account whose selection scopes the
request (REQ-003/REQ-004, HARD-004). The management surface needs the
opposite: one privileged OPERATOR identity that configures the whole
proxy, independent of any client account.

## Decision Drivers

- Least privilege (STD-001): a client proxy key must never be able to
  register providers, create accounts, or mint new keys.
- Secure by default (STD-001): an unconfigured management surface must
  reject everything - no open administration endpoint.
- REQ-100 / HARD-003: no plaintext secret at rest managed by the proxy;
  the management token must not end up in `config.json` or logs.
- KISS / YAGNI (P-001, MAInu Hard Rule #15): one token, one comparison,
  no session management, no role model.
- Testability in all three pipelines (STD-003/STD-005, HARD-005).

## Considered Options

1. Dedicated management token from the environment (chosen).
2. Reuse client proxy keys for management (no new secret).
3. Hashed management token stored in the ConfigStore, set via a new CLI
   command.
4. mTLS or HTTP Basic auth with a user database.

## Decision Outcome

Option 1: the management API authenticates the operator with a dedicated
management token, presented as `Authorization: Bearer <management token>`
and compared in constant time (`hmac.compare_digest`):

- Source: the `LLMPROXY_MANAGEMENT_TOKEN` environment variable, or an
  explicit `management_token` parameter of `create_app(...)` (tests). The
  token is never stored by the proxy - no plaintext secret at rest
  (REQ-100); the operator injects it into the serve/preview process.
- An empty/whitespace token counts as "not configured".
- When no token is configured, EVERY management request is rejected with
  401 + `WWW-Authenticate: Bearer` - the surface is secure by default and
  the rejection does not reveal whether a token exists (no oracle).
- Client proxy keys NEVER authenticate on `/api/v1/*` and the management
  token NEVER authenticates on `/v1/*` or `/openconfig.json` - the two
  surfaces are disjoint by construction.
- The OpenAPI contract keeps one `HTTPBearer` scheme; its description
  documents which token each surface takes. The token is never logged and
  never part of an error message (HARD-003).

Option 2 was rejected: proxy keys are account-scoped and client-bound;
letting any valid key reach the full configuration surface is privilege
escalation and violates STD-001 (least privilege). Option 3 was rejected
for now: a stored hash needs a CLI setter, migration and rotation story
that no current requirement asks for (YAGNI); the environment variable
covers `llmproxy serve` and the MAInu web preview. Revisit if multi-
operator roles or key rotation become requirements. Option 4 was rejected
as overkill for a loopback-bound single-operator tool (KISS).

### Positive Consequences

- Hard separation of client and operator surfaces; a leaked client key
  cannot configure the proxy.
- No secret material added to the stores; nothing new to back up or leak.
- One constant-time comparison; trivially testable (401 matrix + caplog).

### Negative Consequences

- The operator must provision the token via the environment (no in-band
  "set admin password" flow yet).
- Single operator identity: no per-operator audit trail until roles exist.

## Verification

`tests/unit/test_management_api.py`: 401 + challenge for every management
endpoint without/wrong credentials; client proxy key rejected on
`/api/v1/*`; unconfigured surface rejects everything; token from
environment works; management token never appears in logs (caplog).
`tests/unit/test_openapi_contract.py` pins the management operations
against the contract (P-002).