# ADR-0010: OpenCode V2 export with a default alias

- Status: accepted
- Date: 2026-12-30
- Task: #0098 (opencode.json)
- Governance: P-001, P-002, P-003, STD-001
- Supersedes: ADR-0009

## Context and Problem Statement

The Task #0093 export emitted both the deprecated legacy `provider` block and
the V2 `providers` block. Model display labels also included alias suffixes,
and the root default referenced the concrete model handle. Task #0098 explicitly
requests one non-duplicated OpenCode V2 provider structure, model names that
match their exported handles, and an additional entry named `default` for the
account default.

## Decision Outcome

1. Export only the V2-native `providers` object. Do not emit the deprecated
   legacy `provider` object.
2. For every concrete reachable model, the models-map key, `name`, and
   `modelID` are the same unique client handle. Backend provider names, raw
   references, and alias suffixes are not exported as model labels.
3. Add one models-map entry keyed `default` with `name: "default"`. Its
   `modelID` is the concrete handle of the reachable account default, and its
   capabilities and limits are copied from that model. The root `model` is
   `<logical-provider-handle>/default`.
4. OpenCode sends the default entry's `modelID` to the proxy. The existing
   account-scoped resolver therefore routes it to the exact backend model
   without a special `default` routing rule or any relaxation of HARD-004.
5. An account with no reachable models exports `providers: {}` and no `model`
   key. Authentication, credential isolation, account scoping, and direct
   chat compatibility for existing selectors remain unchanged.

## Consequences

- The export has one provider definition and one explicit default alias, as
  requested by the user.
- New exports target OpenCode V2; the deprecated V1 export block is no longer
  produced. Direct proxy requests using legacy or full references remain
  compatible.
- The default alias duplicates only the client-facing entry for the selected
  default model; it does not duplicate provider configuration or bypass
  account scoping.
- The OpenAPI contract and regression tests define this serialization before
  the implementation changes.

## Verification

Task #0098 verifies the exported shape and an unmodified OpenCode v2.3.0
configuration with default and explicit model routing. Evidence is recorded in
`project/agent-memory/tasks/logs/0098/` and the Task #0098 Notes.
