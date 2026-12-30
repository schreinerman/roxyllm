# ADR-0009: Provider-independent client routing

- Status: superseded by ADR-0010 (2026-12-30)
- Date: 2026-12-29
- Task: #0093 (Provider-independent default model and model identifiers)
- Governance: P-002 (API contract first); project HARD-001, HARD-003 and HARD-004 remain binding
- Supersedes: ADR-0006 (Client model handles and default selection)

## Context and Problem Statement

ADR-0006 hid backend provider labels in client listings, but its opencode
export still used backend-specific provider keys and a full internal
`<provider_id>/<model_id>` reference as the V2 `modelID`. Task #0093 requires
OpenCode default-model and model identifiers to be independent of upstream
providers: clients should see only logical `roxyllm` routing, not backend
provider names or raw provider/model references.

Account scoping, exact backend routing, credential isolation, and compatibility
with existing full references and legacy friendly selectors must remain
unchanged. OpenCode v2.3.0 also needs a reliable root default: a probe showed
that `roxyllm/beta` selected `beta`, while a bare `beta` root default fell back
to `alpha`.

## Considered Options

1. Keep backend-specific provider keys and full V2 references. Rejected because
   it exposes upstream provider identities and does not meet Task #0093.
2. Export one logical provider with provider-independent default and model
   selectors, while resolving those selectors inside the account scope
   (chosen).
3. Use only a bare root default model. Rejected because the OpenCode v2.3.0
   probe did not reliably honor it.
4. Create a new stored provider or naming service. Rejected as unnecessary;
   no storage or credential-class change is required.

## Decision Outcome

1. Both opencode export generations contain exactly one logical provider with
   all account-reachable models. Its handle is normally `roxyllm`. If a
   reachable backend already uses `roxyllm` or its sanitized form as a provider
   id, a deterministic collision-safe handle such as `roxyllm-1` is allocated.
   `/v1/models` reports the same logical handle in `owned_by`.
2. The opencode root `model` is
   `<logical-provider-handle>/<unique-model-handle>`, normally
   `roxyllm/<handle>`. This is the account default when reachable, otherwise
   the deterministic sorted-order fallback.
3. The V2 `modelID` is the bare unique client handle and equals the models-map
   key. OpenCode sends that value as the request `model`; the forwarding
   resolver maps it to the exact backend model inside the account selection.
4. Full internal `<provider_id>/<model_id>` references and legacy backend
   display selectors remain accepted for compatibility, but are not exported
   or listed as client-facing provider identifiers. Existing bare model id,
   alias, alias-binding, ambiguity, and not-reachable behavior remains intact.
5. The OpenAPI contract and user documentation describe this contract. No
   routing, account-selection, credential, or storage behavior is changed.

## Consequences

- Clients see one logical `roxyllm` routing surface and provider-independent
  default/model identifiers, while the proxy retains exact backend routing.
- Client handles remain account-scoped and may change when the reachable
  selection changes; this is intentional and does not alter stored defaults or
  model references.
- Existing configurations using full references or legacy display selectors
  continue to work, but new exports do not reveal those backend identifiers.
- ADR-0006 remains in the repository as history and is marked superseded by
  this ADR; its handle-allocation history is not deleted.

## Verification

On 2026-12-29, the focused Task #0093 regression tests passed (3 tests), the
related suite passed (109 tests), and the full suite passed (560 tests with one
existing Starlette deprecation warning). Ruff passed for `src`, `tests` and
`scripts`. The isolated two-backend OpenCode v2.3.0 probe passed with the
unmodified exported config: only `roxyllm/alpha` and `roxyllm/shared-1` were
listed, the default and explicit selectors reached the correct backends, and
legacy/full-reference compatibility, account scoping, and credential isolation
were preserved. Evidence is in
`project/agent-memory/tasks/logs/0093/`.
