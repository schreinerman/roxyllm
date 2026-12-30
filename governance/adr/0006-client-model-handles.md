# ADR-0006: Friendly client model handles and default selection

- Status: superseded by ADR-0009 (2026-12-29)
- Date: 2026-12-24
- Task: #0054 (Model listing)
- Governance: P-003, STD-001, P-001, P-002

## Context and Problem Statement

Client model listings and the opencode export exposed raw provider ids in
provider/model selectors. Operators also need to see model aliases and the
account default without losing exact request routing or HARD-004 account
scoping.

## Decision

1. `ClientModelView` is the shared account-scoped representation used by
   `/v1/models`, `openconfig.json`, and request resolution. Provider map
   keys use display labels, never raw provider ids. Model map keys prefer an
   operator alias and otherwise use the model id; labels include aliases.
2. Handles are unique within the account. If a model id or alias is shared
   by several reachable models, the old bare name remains ambiguous unless
   `Account.alias_targets` binds it. Exported handles use a unique model-id
   fallback or deterministic numeric suffixes, and generated suffixes cannot
   collide with an existing model id or alias. This preserves the
   ADR-0004/ADR-0005 routing semantics.
3. `/v1/models` returns the bare client handle as `id`, the display label,
   aliases, and a per-model `default` flag plus a top-level `default` handle.
   The opencode root `model` is the friendly provider/model selector for the
   reachable account default, with the existing deterministic fallback.
4. V2 `modelID` remains the full internal `<provider_id>/<model_id>`
   reference. Legacy opencode sends the bare exported handle; the forwarding
   resolver recognizes that handle and friendly selectors, while full
   references remain supported. Every resolution is rechecked with
   `Account.allows`; unknown or out-of-selection names retain the existing
   403/400 behavior and no provider credentials are exposed.
5. The OpenAPI contract is updated first. No new credential class, storage
   field, endpoint, or speculative naming service is introduced.

## Consequences

- Client listings no longer need to expose raw provider ids, and aliases and
  the default are visible in both API and opencode surfaces.
- Account-scoped handle assignment can change when the reachable selection
  changes; this is intentional and does not alter stored account defaults or
  model references.
- Raw full references remain in V2 `modelID` solely for exact internal
  routing, not as client-facing display labels.
