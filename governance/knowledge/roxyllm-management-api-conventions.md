# roxyllm management API conventions

Facts learned while building the management API (Task #0011, REQ-006).
Apply these conventions in Task #0012 (Web UI) and Task #0013 (preview
start/stop).

## Surface and authentication (REQ-006, ADR-0002)

- The management API lives under `/api/v1` and is implemented in
  `roxyllm/proxy/management.py` (`build_management_router`), mounted by
  `create_app(...)` in `roxyllm/proxy/server.py`. It reuses
  `ProviderRegistry` / `AccountService` / `ModelDiscovery` - never
  duplicate their logic in routes.
- Operator authentication is a DEDICATED management token
  (`LLMPROXY_MANAGEMENT_TOKEN` env var or `create_app(management_token=...)`),
  compared in constant time by `ManagementAuth` (ADR-0002). Client proxy
  keys NEVER authenticate on `/api/v1/*`; the management token NEVER
  authenticates on `/v1/*` or `/openconfig.json`.
- Without a configured token every management request answers 401 +
  `WWW-Authenticate: Bearer` (secure by default; the 401 detail never
  reveals whether a token exists). `/health` remains the only endpoint
  that needs no credentials at all (HARD-002).
- The contract keeps ONE `HTTPBearer` security scheme for both surfaces;
  every management operation in `openapi/roxyllm.yaml` declares
  `security: [HTTPBearer: []]` and an explicit `operation_id` matching
  the contract operationId. The contract test pins the management operation
  ids, including `setProviderCredential` and `deleteProviderCredential`.

## Endpoints (all operator-authenticated)

- Providers (REQ-001): `GET/POST /api/v1/providers`,
  `DELETE /api/v1/providers/{provider_id}` (204; cascades models +
  credential), and `PUT/DELETE /api/v1/providers/{provider_id}/credential`
  (set/replace or remove only the credential; the provider and its models
  remain registered; Task #0068).
- Models (REQ-002): `POST /api/v1/providers/{id}/models/scan` (persists,
  returns detected/missing fields; 502 when the provider is unreachable),
  `GET /api/v1/providers/{id}/models`,
  `PATCH /api/v1/providers/{id}/models/{model_id}` (manual parameters,
  only given fields change, marks the model manual).
- Accounts (REQ-004): `GET/POST /api/v1/accounts`,
  `GET/DELETE /api/v1/accounts/{id}`,
  `PUT /api/v1/accounts/{id}/selection` (null keeps a field, `[]` clears
  it; the account's keys survive the change).
- Proxy keys (REQ-003/REQ-004): `GET/POST /api/v1/keys` (GET filters with
  `?account=<id>`), `DELETE /api/v1/keys/{key_id}` (204). Task #0099/ADR-0011
  adds operator-only `is_master` provisioning with one master per account and
  master metadata in secret-free responses; duplicate masters answer 409. The
  Web UI remains unchanged, and account masters never authenticate here.

## Error mapping (management routes)

- 400: unknown provider type, invalid account selection, empty key.
- 401: missing/invalid management token (HARD-002).
- 404: unknown provider/account/model/key id.
- 409: duplicate proxy key ("already registered").
- 422: pydantic validation of request bodies / model parameters.
- 502: provider unreachable during scan (message never contains
  credentials or response bodies - `ProviderHTTPError` guarantees that).

## Secret handling (HARD-003 / REQ-100)

- Provider credentials are WRITE-ONLY: accepted in the registration body or
  the credential update body, stored in the SecretsStore, never returned.
  Responses carry only the `credential_set` boolean (`SecretsStore.has_credential`).
  Blank credentials are rejected; removing an absent credential is idempotent.
- Generated proxy keys are delivered EXACTLY ONCE in the `api_key` field
  of the `POST /api/v1/keys` response (one-time delivery, same pattern as
  the CLI print). Key listings contain NO key material - not even the
  hash (`ProxyKeyRecordPublic` has no hash field).
- The response models (`ProviderPublic`, `ModelPublic`, `AccountPublic`,
  `ProxyKeyRecordPublic`) are the structural proof: they have no field
  for a secret, so one cannot leave the surface by accident.
- The management token itself is never logged and never part of an error
  message; caplog test `test_no_secret_in_management_responses_or_logs`
  proves credential, plaintext keys and the token stay out of logs.

## Testing

- `tests/unit/test_management_api.py` (TestClient + MockTransport stub):
  401 matrix over every management endpoint, client-key separation, unconfigured
  surface, env-var token, every operation, one-time delivery, 409
  duplicate, cascade revocation, caplog.
- `tests/unit/test_openapi_contract.py` pins the management operationIds
  against the contract (P-002 contract-first).
- The Web UI (Task #0012) must build against `openapi/roxyllm.yaml`;
  extend contract + contract test + implementation together.