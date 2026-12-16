# ADR-0005: Account-level alias bindings for ambiguous bare names

- Status: accepted
- Date: 2026-12-16
- Task: #0044 (Accounts Sorting)
- Governance: P-003 (secure by design), STD-001 (secure by default),
  HARD-003, HARD-004, P-002 (contract-first)

## Context and Problem Statement

Bare names in `POST /v1/chat/completions` resolve to the UNIQUE model whose
model id or operator-defined alias matches, scoped by the account selection
(Task #0019, ADR-0004; Task #0032). When the SAME name sits on several
reachable models (e.g. the alias `coder` on `provider-a/qwen3` and
`provider-b/mistral`), the request answers 400 with the full references -
the client must then use a full reference.

Task #0044 reports that in the account editor it is unclear which model
comes from which provider, that aliases are not visible there, and asks for
a drop-down in the account to select the provider + concrete model for an
alias shared by several selected models.

## Decision Drivers

- HARD-004: a binding may never route a request outside the account's
  selection - the bound model must stay reachable.
- STD-001 / fail secure: stale or unreachable bindings must not keep
  routing; the default (no binding) keeps the documented 400 behaviour.
- No new oracle (HARD-003): binding errors and 403s keep the existing
  message classes; no new endpoint, no new credential class.
- KISS/YAGNI (P-001): extend the existing `Account` record and the existing
  selection endpoint; no new service, no per-key configuration.

## Decision

1. **Data model:** `Account.alias_targets: dict[str, str]` maps a bare
   name (model id or alias; non-empty, no `/`) to a
   `<provider_id>/<model_id>` reference. Format is validated at the
   boundary (pydantic). Persisted in `config.json` like the other account
   fields; absent in older files = empty (no migration needed).
2. **Resolution (forwarding):** `_resolve_bare_name` checks the binding
   FIRST. A bound name resolves to the bound model when
   `Account.allows` accepts it; a binding pointing outside the selection
   answers 403 like any unreachable model (no existence oracle). Without a
   binding the ADR-0004/Task #0032 semantics are unchanged (unique ->
   resolve, none -> 403, several -> 400).
3. **Selection API (contract-first, P-002):** `PUT
   /api/v1/accounts/{id}/selection` accepts `alias_targets` (null keeps the
   current bindings; an object REPLACES them). Explicit bindings whose
   target is not reachable under the new selection answer 400; kept
   bindings that the new selection makes unreachable are DROPPED
   (fail secure - a stale binding must never route outside the selection).
   `AccountPublic` carries `alias_targets` (no secret material involved).
4. **Web UI (Task #0044):** the account editor groups the model checkboxes
   by provider (labelled groups), shows each model's aliases as badges, and
   renders one drop-down per name shared by several currently reachable
   models ("Ambiguous names"): the operator picks the provider + model the
   name routes to; the pick is saved with the selection. The drop-downs
   re-evaluate on every selection change.
5. **CLI/openconfig/status:** unchanged (YAGNI). The CLI `account select`
   does not expose `alias_targets` yet; the openconfig export keeps its
   routing-exact full `modelID` (Task #0017), so clients that use the
   export never hit the ambiguity.

## Consequences

- Ambiguous aliases become configurable routing instead of a hard 400 -
  but only per account and only inside its selection.
- Changing a selection can silently drop bindings (documented in the
  endpoint description and the service docstring); this is the fail-secure
  trade-off against stale routing.
- The 400 ambiguity answer stays for accounts without bindings - existing
  clients see no change.