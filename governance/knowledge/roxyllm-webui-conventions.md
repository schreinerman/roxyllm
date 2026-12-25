# roxyllm Web UI conventions

Facts learned while building the Web UI (Task #0012, REQ-006). Apply these
conventions when extending the UI or adding preview control (Task #0013).

## Serving (KISS/YAGNI)

- The UI is served BY THE PROXY ITSELF: `GET /ui` (router in
  `roxyllm/proxy/webui.py`, mounted by `create_app` in
  `roxyllm/proxy/server.py`). No separate frontend server, no build step,
  no bundler - one self-contained page in `roxyllm/proxy/webui/index.html`.
- The page is self-contained on purpose: inline CSS + inline vanilla JS,
  NO framework, NO external assets/CDN (zero supply-chain surface,
  STD-001/STD-004). Keep it that way - do not add npm/CDN dependencies.
- The HTML page is package data: `[tool.setuptools.package-data]` in
  `pyproject.toml` lists `proxy/webui/*.html` (verified in the built wheel).
- `Cache-Control: no-store` on `/ui` so operators always get the current UI
  after an upgrade.

## Authentication (REQ-006, ADR-0002, HARD-002)

- The operator logs in with the DEDICATED management token
  (`LLMPROXY_MANAGEMENT_TOKEN` of the serve process) - never with a client
  proxy key, never with a session/cookie of its own. The UI has no server
  side session: every data request carries `Authorization: Bearer <token>`.
- The token lives in `sessionStorage` ONLY (never `localStorage`, never a
  cookie, never a URL parameter) and is cleared on logout / 401.
- `/ui` is a credential-free STATIC SHELL like `/health`: it carries no
  configuration data, so serving it needs no authentication (contract test
  `UNAUTHENTICATED_PATHS`). All data endpoints stay
  operator-authenticated; without a valid token the UI shows an empty
  locked surface and every API call answers 401 (secure by default).
- The management token authenticates ONLY on `/api/v1/*`; it never
  authenticates on `/v1/*` or `/openconfig.json` (client-key separation,
  proven in `tests/unit/test_webui.py`).

## Data flow and secrets (HARD-003 / REQ-100)

- The page NEVER embeds secrets: no token, no provider credential, no proxy
  key in the HTML (test `test_ui_shell_carries_no_secrets`).
- All data flows through the existing `/api/v1` management API
  (Task #0011 conventions - see `roxyllm-management-api-conventions.md`);
  the UI adds no endpoint logic of its own.
- Provider credentials are write-only inputs at registration and in each
  provider group's credential form. The form sets or replaces a credential
  and can remove it without unregistering the provider or deleting its models;
  the UI never shows the value again, only the `credential_set` badge (Task #0068).
- Generated proxy keys are displayed EXACTLY ONCE (the `api_key` field of
  `POST /api/v1/keys`); the UI warns the operator and pre-fills the key
  into the openconfig download form (the export needs a PROXY key, not the
  management token).

## Structure (single page, section per resource)

- One section per resource, in configuration order: Providers (register,
  scan, parameters, unregister) -> Accounts (create, provider/model
  selection, delete) -> Proxy keys (create with one-time display, revoke)
  -> openconfig.json download.
- All DOM injection goes through the `esc()` helper (no `innerHTML` with
  unescaped server data - XSS defense).
- The seven built-in provider type slugs are hardcoded in the page
  (`PROVIDER_TYPES`: omlx, ollama, mtplx, vmlx, llama-cpp, lm-studio,
  vllm); the adapter registry stays extensible via CLI/API for custom types.

## Status page - token backward paths and machines (Task #0038)

- Clicking a TOKEN (or account) node highlights its COMPLETE backward
  path, not just the direct neighbours: token -> account -> the account's
  providers -> the models reachable through `Account.allows` (HARD-004
  semantics, mirrored client-side in `accountAllows`). The reachable-model
  edges (dashed `reaches`) are drawn for the account behind the selected
  token/account only (they would clutter the default view). Implemented as
  `pathHighlight()` in `index.html`; an edge is highlighted when BOTH of
  its endpoints are on the path.
- `StatusKey` carries a `machines` list (contract-first, P-002): the
  machines seen on the token within the activity window, newest first,
  each as `{machine_id, last_seen}`. `machine_id` is an ANONYMIZED 8-hex
  prefix of the SHA-256 client fingerprint (`ClientActivityTracker
  .machines()`, `MACHINE_ID_LENGTH`) - the raw fingerprint, the
  User-Agent and the source address stay private (extension of the
  Task #0020 counts-only decision, explicitly requested by Task #0038:
  "which machines are used"). The detail panel lists the reachable
  models and the machines; length(`machines`) == `clients_active` always.

## Testing and verification

- Automated: `tests/unit/test_webui.py` (UI served, shell carries no
  secrets, locked without token, full configuration flow smoke through
  the served app) + the contract test pinning `getWebUi` (P-002).
- Manual browser smoke with screenshots:
  `project/scripts/webui-browser-smoke.py` (playwright + system Chromium,
  stub Ollama-style provider, screenshots per step). Task #0068 extends the
  flow with set, replace, upstream-use, and remove checks; its evidence is
  `agent-memory/tasks/logs/0068/` (10 PNG screenshots, credentials masked).