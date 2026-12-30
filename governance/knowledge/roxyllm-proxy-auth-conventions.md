# roxyllm proxy authentication and forwarding conventions

Facts learned while building the proxy HTTP surface (Task #0004). Apply
these conventions in Task #0005 (openconfig export) and later tasks.

## HTTP surface

- The contract lives in `project/openapi/roxyllm.yaml` (contract-first,
  governance P-002). `tests/unit/test_openapi_contract.py` keeps the
  implemented app in sync with it - update BOTH when adding endpoints.
- `create_app()` in `roxyllm/proxy/server.py` is the only app factory;
  stores and the upstream client factory are injectable (tests stub the
  provider with `httpx.MockTransport`).
- `GET /health` is the ONLY unauthenticated endpoint (HARD-002). Every
  new data endpoint must use the `require_session` dependency.
- Authentication is `Authorization: Bearer <proxy key>` (FastAPI
  `HTTPBearer(auto_error=False)`); rejections answer 401 with
  `WWW-Authenticate: Bearer`.
- Endpoints are sync/threadpool where they block on upstream HTTP
  (`run_in_threadpool` for the forwarder) - never block the event loop.

## Account scoping (REQ-004, HARD-004)

- `Account.allows(provider_id, model_ref)`: the provider must be in
  `provider_ids`; if `model_refs` is non-empty the model must be listed
  there, otherwise all models of the selected providers are reachable.
  Empty selection reaches nothing (secure by default).
- `Account.allows_model(model_ref)` (model-list check only) predates
  `allows`; the request path uses `allows`.
- Unreachable models/providers both answer "not reachable" (403) - never
  confirm what exists in the backend landscape.

## Forwarding (REQ-003, HARD-001)

- `RequestForwarder.forward_chat` resolves the provider credential via
  `ProviderRegistry.get_credential` (registration only, server-side) and
  sends NO client header upstream - only the registered credential and
  the content type. The client's proxy key cannot leak upstream.
- The body field `model` is `<provider_id>/<model_id>` (rewritten to the
  provider's own model id before forwarding) or - Task #0019, ADR-0004 -
  a bare model id that resolves to the UNIQUE model of the account's
  selection (`Account.allows` scoping, HARD-004 stays in force). No match
  answers 403 like any unreachable model (no oracle); several matches
  answer 400 listing the account's own full references.
- Task #0032: a bare name may also be an operator-defined ALIAS
  (`ModelInfo.aliases`, non-empty, no `/`), matched like the model id.
- Task #0044, ADR-0005: `Account.alias_targets` (bare name ->
  `<provider_id>/<model_id>`) BINDS an ambiguous name to the operator's
  choice; the binding is checked FIRST in `_resolve_bare_name` and only
  works while `Account.allows` accepts the bound model (otherwise 403, no
  oracle). `AccountService.set_selection` validates bindings at the
  boundary: an explicit map replaces them (unreachable target ->
  `AccountError`), `None` keeps them and DROPS the ones the new selection
  makes unreachable (fail secure). The Web UI account editor groups models
  by provider, lists aliases, and offers one drop-down per ambiguous name.
- Upstream path is the OpenAI-compatible `/v1/chat/completions`
  (`CHAT_COMPLETIONS_PATH`); responses are buffered and passed through
  with the provider's status (no streaming yet).
- Provider response bodies are credential-redacted
  (`redact_credential`) before they reach the client: a provider that
  echoes the Authorization value cannot leak it (HARD-003).
- Forwarding timeout: `FORWARD_TIMEOUT` (120 s), separate from the 10 s
  discovery timeout.

## Proxy keys (REQ-100, HARD-003)

- Keys are generated with `secrets.token_urlsafe(32)` (256 bits) in
  `roxyllm.accounts.service.generate_proxy_key`.
- A generated plaintext key is returned to the caller EXACTLY ONCE at
  creation (key delivery); only the SHA-256 hash is stored. The CLI
  prints it once and warns; it is never logged, listed, or stored.
- Operator-supplied keys use `--key-stdin` / `--key-env VAR` (same
  pattern as provider credentials - never argv).
- Task #0099/ADR-0011: proxy-only `POST /v1/keys` requires
  `require_master_session`; missing/invalid credentials answer 401 and an
  ordinary key answers 403 before body validation. Only an optional label is
  accepted (extra fields forbidden); the account is derived server-side and
  the operation always creates an ordinary key. The response delivers plaintext
  once with `Cache-Control: no-store`. Masters cannot mint masters, list/revoke
  keys, or access `/api/v1/*`; rotation preserves `is_master`.
- `ConfigStore.update_account` replaces an account record WITHOUT
  cascading key deletion (`remove_account` cascades - do not use it to
  update a selection).

## Testing

- Unit: `tests/unit/test_account_service.py`, `test_forwarding.py`
  (MockTransport), `test_proxy_server.py` (TestClient),
  `test_openapi_contract.py` (P-002).
- Integration: `tests/integration/test_proxy_stub_server.py` runs a real
  `ThreadingHTTPServer` stub provider behind the real app.
- REQ-100 proof: `caplog` assertions that no log output contains key
  material; serve smoke test checks the uvicorn log too.

## openconfig.json export (REQ-005, Task #0005)

- `GET /openconfig.json` (Bearer auth, 401 + challenge when missing)
  returns the opencode config document built by
  `roxyllm.proxy.openconfig.build_openconfig`; response carries
  `Content-Disposition: attachment; filename="openconfig.json"`.
- The exported `apiKey` is the client's OWN key, echoed from the
  `Authorization` header of the request - plaintext keys are never
  stored (hash-only), so echoing the presented key is the only way and
  REQ-100 explicitly allows it. No other key material and no provider
  credential is ever part of the document.
- The exported `baseURL` is the PROXY's own base URL derived from the
  request (`str(request.base_url).rstrip("/") + "/v1"`), never an
  upstream provider URL.
- Account scoping (HARD-004) reuses `Account.allows` via
  `openconfig.reachable_models`; only providers with >= 1 reachable
  model get a block. The default `model` entry is the first reachable
  ref in SORTED order (deterministic). An account that reaches nothing
  gets `{"$schema": ..., "provider": {}}` and NO `model` key.
- Provider block key = provider id; model entry key = the provider's
  own model id (so `<block>/<model>` equals the global ref); model
  `name` = display name or model id; `limit` only carries the limits
  the model actually configures (None limits omitted).
- Contract-first (P-002): the endpoint is in `openapi/roxyllm.yaml`
  (schemas `OpenConfig`/`OpenConfigProvider`/`OpenConfigModel`) and the
  contract test picks it up automatically; extend contract + app + test
  together.
- Shape tests validate against the Task #0001 opencode example
  (`tests/unit/test_openconfig_export.py`, `assert_matches_shape`):
  map levels (provider/models) are validated entry-by-entry because the
  example's keys are placeholder ids; only schema constants ($schema
  URL, npm package) are checked by value.
- `model params` CLI requires the model to exist (scan first) - smoke
  tests must run a stub provider scan before setting parameters.