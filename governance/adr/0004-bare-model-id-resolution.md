# ADR-0004: Bare model id resolution in chat completions

- Status: accepted
- Date: 2026-12-15
- Task: #0019 (Error accessing LLM Proxy)
- Governance: P-003 (secure by design), STD-001 (secure by default), REQ-100,
  HARD-001, HARD-003, HARD-004

## Context and Problem Statement

Task #0019 reports: `Error: request body field "model" must have the format
<provider_id>/<model_id>` when a client calls `POST /v1/chat/completions`.

Reproduced against the reporter's live proxy (2026-12-15):

- The account reaches one model: `44e258f48c254cf7a4e3f826bc19550c/Qwen4-35B-A3B-oQ8e-mtp`.
- The `openconfig.json` export (REQ-005) keys its model entries by the BARE
  model id (`"models": {"Qwen4-35B-A3B-oQ8e-mtp": {...}}`).
- OpenCode sends the `models` map key as the request's `model` field (its
  docs: "The map key is the model ID used by OpenCode; `modelID` changes the
  ID sent to the provider"). The export sets no `modelID`.
- The forwarder accepted only `<provider_id>/<model_id>` -> the exported
  configuration could NEVER work end-to-end (mission success criterion:
  "download openconfig.json, point opencode at the proxy, call a model
  end-to-end"). The full reference, by contrast, forwards correctly
  (verified live: oMLX answered).

The proxy must therefore accept the bare model id that OpenAI-compatible
clients (and the proxy's own export) naturally send.

## Decision Drivers

- HARD-004: a bare id may only resolve to models INSIDE the account's
  selection - the resolution is scoped by `Account.allows`, never by the
  whole inventory.
- STD-001 / no existence oracle: an unresolvable bare id must answer exactly
  like any other unreachable model (403 "not reachable"), never confirm or
  deny what exists.
- HARD-003: error messages must not leak credentials; listing the ambiguous
  model's full references is safe because they belong to the CALLING
  account's own selection (the client already sees them via `GET /v1/models`
  with the same key).
- KISS / YAGNI (Hard Rule #15): no new endpoint, no per-account setting, no
  change to the account-selection format (`model_refs` stay full references).

## Considered Options

1. Resolve a bare model id to the UNIQUE reachable model; ambiguous -> 400
   with the account's own full references; unknown -> 403 (chosen).
2. Keep the strict `<provider_id>/<model_id>` format and only fix the
   openconfig export (add a per-model `modelID` / change the export shape).
3. First-provider-wins on bare ids (route to the first registered provider
   exposing the id).
4. A per-account "allow bare ids" setting.

## Decision Outcome

Option 1, implemented in `RequestForwarder` (`src/llmproxy/proxy/forwarding.py`):

- `model` = `<provider_id>/<model_id>` works exactly as before (full
  reference, rewritten to the provider's own model id upstream).
- `model` = a bare id (no `/`) resolves over the account's REACHABLE models
  (`ConfigStore.list_models()` filtered by `Account.allows`):
  - exactly one match -> forward to that provider (HARD-001 credential
    isolation unchanged);
  - no match -> 403 "model is not reachable for this account" (same answer
    as an unknown provider/ref - no oracle);
  - several matches (same model id on several reachable providers) -> 400
    listing the account's own full references to choose from.
- Malformed references with a slash but an empty part (`/x`, `x/`) stay 400.
- Matching is exact (case-sensitive) - no fuzzy matching.

Option 2 alone would leave every manually configured OpenAI-compatible client
broken and cannot disambiguate same-named models. Option 3 routes silently
to a provider the account may not have chosen semantics for (and is
surprising). Option 4 adds configuration surface for no concrete requirement
(YAGNI).

Note: the openconfig export keeps its current shape (bare model keys). With
this resolution it works as-is for accounts whose reachable model ids are
unique - the reported scenario. For accounts with the SAME model id on
several reachable providers, clients get the 400 with the full references;
an export-side `modelID` per model is a possible follow-up (Task #0017
area), not required by this fix.

## Consequences

- The exported openconfig.json works end-to-end with OpenCode for unique
  model ids (verified: unit + server tests, and a live OpenCode run against
  a local proxy + stub provider - see the task log folder).
- HARD-004 is unchanged in force: bare ids resolve ONLY inside the account
  selection; tests prove selection and `model_refs` scoping, plus case
  sensitivity.
- Error semantics are part of the OpenAPI contract
  (`openapi/llmproxy.yaml`, `/v1/chat/completions` 400/403 descriptions) -
  contract-first (P-002) updated together with the code.
- The deployed proxy must be restarted/upgraded for the fix to take effect
  on a running instance.