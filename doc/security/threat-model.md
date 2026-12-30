# Threat Model — RoxyLLM

> Task #0039 (2026-12-16), created per governance P-003 (secure by design)
> and BeST `security.md` §10 (STRIDE). Task #0064 refresh (2026-12-25)
> records the current local attack-surface observations. Re-run this model
> whenever the architecture changes (P-003 step 5).
>
> Task #0079 refresh (2026-12-26) records the one-to-three-listener
> topology and optional network allowlists (ADR-0008).
> Task #0087 refresh (2026-12-26) records the persistent PP/TG usage store,
> its aggregate-only data, and the authenticated provider/model reset routes.
> Task #0099 refresh (2026-12-30) records the account master-token registration
> boundary and its least-privilege mitigations (ADR-0011).
>
> Architecture sources: `project/agent-memory/ARCHITECTURE.md`,
> `project/openapi/roxyllm.yaml`, ADR-0001..0011
> (`project/governance/adr/`).
>
> The seven S-001..S-007 observations are unscored static-review
> candidates, not exploit-verified findings. See
> `/workspace/project/agent-memory/tasks/logs/0064/static-review.md`.

## 1. System description

RoxyLLM is a self-hosted proxy in front of heterogeneous LLM providers.
One process serves one to three listeners for the WebUI, proxy and bridge
surfaces (Task #0079/ADR-0008). A listener is shared only when the complete
bind host and port pair matches; equal numeric ports on different hosts
remain independent. The default bind host is `0.0.0.0`. The bridge port
defaults to the proxy port, and an omitted WebUI or bridge host inherits
the host of a listener it shares; a distinct listener uses `0.0.0.0` unless
explicitly configured.

Task #0087 adds `TokenUsageStore` in `usage.json`. It persists validated
`(key_id, provider_id, model_ref)` records containing only aggregate PP/TG
counts. The management API exposes 22 operations, including authenticated
provider and model usage-reset routes. The store uses atomic writes and
owner-only POSIX file permissions; it contains no plaintext key, key hash, or
provider credential.

- **Proxy surface** (clients): `GET /health`, `GET /v1/models`,
  `POST /v1/chat/completions`, `GET /openconfig.json`,
  `POST /v1/apikey/rotate`, `DELETE /v1/apikey` (Task #0071), and
  `POST /v1/keys` for account master-token registration. The registration
  operation requires a master proxy key; missing or invalid credentials return
  401 and an ordinary account key returns 403 (Task #0099/ADR-0011).
- **Web interface** (operator): the self-contained Web UI (`/webui` or
  `/`), the management API `/api/v1/*` (22 operations), a second
  `GET /openconfig.json` copy pointing at the proxy port.
- **Bridge surface**: a dedicated listener exposes only `GET /health` and
  `WS /bridge`; it does not expose proxy or WebUI routes.
- **Conditional bridge route**: `WS /bridge` is present only on a listener
  whose exact host+port group includes the bridge surface. It can share the
  proxy or WebUI listener, or use the dedicated bridge listener; it is not
  added to a proxy-only or WebUI-only listener when the bridge is separate.
- **Operator disclosure surface**: `security.txt` is served only from
  valid operator-supplied configuration. Task #0066 disables FastAPI's
  automatic documentation surface in the original proxy/WebUI app
  factories; the bridge-only app factory also disables them:
  `/openapi.json`, `/docs`, `/docs/oauth2-redirect`, and `/redoc` return
  HTTP 404. The earlier Task #0064 probes returned HTTP 200; that was
  the C-21 attack-surface finding. No sensitive-data exposure was
  established by the probes.

Generated credentials use high-entropy values from `secrets`. Operator-
supplied keys and tokens have no entropy check (S-007). Provider
credentials are plaintext in `secrets.json` with 0600/0700 POSIX
permissions (S-004); this is an at-rest observation, not evidence that
the file was accessed.

| Class | Storage | Wire |
|---|---|---|
| Client proxy keys | SHA-256 hash only (ConfigStore, 0600) | `Authorization: Bearer`; one-time new-key response on explicit registration or rotation (Tasks #0071/#0099) |
| Provider credentials | SecretsStore, plaintext at rest, file mode 0600, write-only at registration and credential update (S-004; Task #0068) | only to the registered provider |
| Management token | env `LLMPROXY_MANAGEMENT_TOKEN` | `Authorization: Bearer` on `/api/v1/*` |
| Bridge tokens | SHA-256 hash only | WS hello, one-time plaintext delivery |
| OpenCode plugin proxy key | OpenCode native credential store (ADR-0007) | TUI `/connect` secret entry; bearer only to the configured proxy |
| Token usage counters | `usage.json`: key/provider/model identifiers and aggregate PP/TG counts only; no key material or provider credentials | aggregate PP/TG in management-token-authenticated Status responses; authenticated reset routes return 204 with no content |

## 2. Trust boundaries

| # | Boundary | Authentication | Notes |
|---|----------|----------------|-------|
| TB1 | client → proxy surface | proxy key (bearer) | `/health`, the static data-free Web UI shell, and valid operator-configured `security.txt` are unauthenticated exceptions. FastAPI documentation routes are disabled (Task #0066). |
| TB2 | operator → management API | management token | constant-time compare; no token configured → every request 401 (ADR-0002). Task #0064 probe: unconfigured `/api/v1/providers` returned 401. |
| TB3 | proxy → provider | registered provider credential | client key is NEVER forwarded (HARD-001). |
| TB4 | bridge CLI → configured proxy/bridge listener | bridge token over WS | bridge dials OUT; no inbound path into the local provider network. A dedicated server-side listener must be reachable/published unless shared (ADR-0003/ADR-0008). Revoked token effective on the next relayed request. |
| TB5 | bridge → local provider | optional local provider API key | stays on the bridge machine, never crosses the tunnel (Task #0033). Optional insecure transport is S-005. |
| TB6 | operator/OpenCode plugin → proxy | native OpenCode credential + proxy key | Task #0073/ADR-0007: RPC and plugin settings carry no key; rotation reads the active credential server-side and never prints old or new key material. |
| TB7 | network → any listener | optional exact normalized hostname and client-IP allowlist | Empty lists allow all; both lists are ANDed when present. HTTP 403 and WebSocket close 4403; authentication remains required (ADR-0008). |
| TB8 | proxy → persistent usage store | local data-dir permissions; resets require the management token (TB2) | `usage.json` contains identifiers and aggregate counts only, with validated records and atomic writes; no key material or provider credentials (Task #0087). |
| TB9 | account master → `POST /v1/keys` | master proxy key (bearer) | The account is derived server-side from the authenticated master; no caller-supplied account ID is trusted. Ordinary keys return 403, missing/invalid credentials return 401, and the operation creates only an ordinary key (Task #0099/ADR-0011). |

Hostname matching is exact and case-insensitive after removing a port or
trailing dot. Client IPs are normalized and matched against the ASGI client
address, not a forwarded-header hint. Security-header middleware is outside
the allowlist middleware, so HTTP 403 responses retain security headers.

## 3. STRIDE analysis

### Spoofing

| Threat | Mitigation | Status |
|--------|------------|--------|
| Client guesses/brute-forces a proxy key | Generated 256-bit keys (`secrets`), SHA-256 hash-only storage, constant-time comparison; no existence oracle (unknown key and unreachable model both 403/401 without distinguishing detail) | Mitigated for generated keys; no rate limit/lockout — accepted risk R-001. Operator-supplied credential entropy is S-007. |
| Attacker calls the management API | Dedicated operator token, separate credential class; client proxy keys never authenticate on `/api/v1/*` and the token never on `/v1/*` (ADR-0002) | Mitigated; unconfigured access returned 401 in Task #0064. |
| Ordinary key attempts delegated registration | `POST /v1/keys` requires `is_master`; missing/invalid credentials return 401 and an ordinary key returns 403 | Mitigated; Task #0099 regression tests verify this boundary. Evidence: `agent-memory/tasks/logs/0099/`. |
| Rogue bridge connects | 256-bit bridge token, hash-only storage, hello timeout, token re-checked per relayed request | Mitigated for generated tokens; operator-supplied token entropy is S-007. |
| Request uses a disallowed hostname or client IP | Exact normalized Host-header hostname and ASGI client-IP allowlists on every listener; empty lists allow all; HTTP 403 and WebSocket close 4403; security headers wrap allowlist rejections | Mitigated when configured; empty defaults preserve allow-all behavior and require deployment review |

### Tampering

| Threat | Mitigation | Status |
|--------|------------|--------|
| Malformed/injected request bodies | JSON object validation at the boundary; pydantic models on every management operation; unknown bridge-config keys rejected | Mitigated by regression tests; local suites: 406 source / 401 local-tag tests passed. S-002/S-003 remain URL-boundary observations. |
| DOM XSS in the Web UI | All dynamic values pass through the `esc()` HTML escaper; CSP `script-src 'unsafe-inline'` (no external scripts); page has zero external assets | Mitigated (CSP allows inline JS by design — residual risk R-004) |
| Config/secret file tampering on disk | Data dir 0700, `secrets.json` 0600, non-root Docker user configuration | Partial — permissions are present, but plaintext at-rest provider credentials are S-004; no container runtime verification in Task #0064. |
| Open redirect via `/` / `/ui` / `/webui` | Redirect targets are fixed literals, relative Location — no user input reaches Location | Mitigated (tested) |
| Usage counter tampering or unauthorized reset | Validated `TokenUsageRecord` data, atomic writes, owner-only POSIX permissions, management-token authentication, and scoped provider/model resets | Mitigated by Task #0087 regression tests; reset audit logging remains R-006 |

### Repudiation

| Threat | Mitigation | Status |
|--------|------------|--------|
| Untraceable client activity | Client activity tracker records key ID + privacy-safe fingerprint (User-Agent + source address, 300 s window); counts only, no payloads | Partial — no persistent audit log (accepted, R-006) |
| Untraceable usage reset | Provider/model resets require the management token and change only the selected persistent counters | Partial — no persistent audit log of resets (accepted, R-006) |

### Information disclosure

| Threat | Mitigation | Status |
|--------|------------|--------|
| Provider credential leak to clients | Credential resolved server-side only; response bodies credential-redacted before delivery (test proves a provider echoing its credential cannot leak it); adapter errors never contain bodies | Mitigated (HARD-001/HARD-003) |
| Key material in logs/responses | Generated keys are stored as hashes; plaintext is delivered exactly once at creation, explicit registration, or rotation; registration and rotation send `Cache-Control: no-store`; logs carry no key material | Mitigated for the intended one-time delivery (HARD-003, tested); operator-supplied credential entropy remains S-007. |
| OpenCode plugin key disclosure | Native `/connect` credential storage; no RPC key field; non-secret settings only; sentinel-key tests cover RPC, status, logs, errors, and model data (ADR-0007) | Mitigated by design; Task #0073 smoke must prove it before review. |
| Cross-account model access | Account scoping (`Account.allows`) on every model endpoint and export; empty selection reaches nothing (secure by default, HARD-004) | Mitigated |
| Usage metadata disclosure | Status and reset routes require the management token; `usage.json` stores identifiers and aggregate counts only, never plaintext keys, key hashes, or provider credentials | Mitigated by Task #0087 response models and regression tests |
| Openconfig response caching | Responses contain the client's own proxy key; explicit `Cache-Control: no-store` is absent on these responses | Open observation S-001; no exploit claim. |
| Exported URL manipulation | Exported proxy base URLs use the request scheme and Host-derived hostname | Open observation S-002; trusted-proxy/Host policy needs owner review. |
| Provider URL/error disclosure | Provider URL validation is prefix-only and provider HTTP errors include the full URL | Open observation S-003; not proof of safe outbound URL handling. |
| Traffic sniffing | TLS is the operator's deployment concern (reverse proxy / TLS-terminating ingress documented in the operations manuals); the proxy itself speaks HTTP | Accepted (R-005); optional insecure bridge transport is S-005. |

### Denial of service

| Threat | Mitigation | Status |
|--------|------------|--------|
| Request flooding / large bodies | Upstream calls time out after 120 s; blocking work runs in a threadpool | Partial — no rate limiting or body-size cap (out of scope per MISSION, R-002) |
| Bridge tunnel abuse | Per-message allowlist (GET /v1/models, POST /v1/chat/completions only); offline bridge → 503 | Mitigated |

### Elevation of privilege

| Threat | Mitigation | Status |
|--------|------------|--------|
| Client key gains management access | Credential classes are strictly separated (TB1 vs TB2) | Mitigated (tested 401 matrix) |
| Ordinary key mints another master or crosses accounts | The registration route always creates an ordinary key and derives the account from the authenticated master; one-master enforcement is operator-provisioned only (TB9) | Mitigated; Task #0099 regression tests verify this boundary. Evidence: `agent-memory/tasks/logs/0099/`. |
| Account reaches unselected providers/models | Selection enforced server-side per request; no cached decisions | Mitigated (HARD-004) |
| Container escape / host access | Non-root Docker user and named-volume configuration are present | Configuration only in Task #0064; no compose build/runtime test. Base-image digest pinning is S-006. |

## 4. SSRF assessment (A10)

Outbound URLs are **operator-configured** (provider base URLs at
registration, bridge local-provider URL on the bridge machine) — never
client-controlled. A client cannot make the proxy fetch an arbitrary URL:
`/v1/chat/completions` only ever targets the account's reachable, already
registered providers. The bridge client still dials OUT to the configured
proxy or bridge listener; the proxy never dials out to a bridge. A dedicated
server-side bridge listener must be reachable by the bridge and published by
the deployment unless it shares the exact host+port pair with another
surface. This does not create an inbound path into the local provider network
(ADR-0003/ADR-0008). Residual: a malicious OPERATOR can point a provider at
any URL — the operator is a trusted principal by design (R-007).

S-003 records that provider URL validation checks only the `http://` or
`https://` prefix and that provider HTTP errors include the full URL.
S-002 records Host-derived exported URLs. Both require owner triage;
this assessment does not claim that prefix validation proves safe
outbound URL handling.

## 5. Attack surface summary

| Surface | Unauthenticated? | Risk posture |
|---------|------------------|--------------|
| Listener bind/allowlist boundary | optional; empty lists allow all | default `0.0.0.0`; exact host+port sharing; HTTP 403 and WebSocket close 4403 when rejected; security headers remain on 403 |
| `GET /health` | yes | data-free liveness string only on each listener |
| Web UI shell (`/webui`, `/`) | yes | static HTML, no data, no secrets; CSP + nosniff + DENY framing (Task #0039) |
| `security.txt` / `/.well-known/security.txt` | yes when valid operator configuration exists | operator-supplied disclosure data only; 404 when unconfigured/invalid |
| `/openapi.json`, `/docs`, `/docs/oauth2-redirect`, `/redoc` | n/a (not registered) | disabled in all app factories by Task #0066; regression tests require HTTP 404. The earlier Task #0064 HTTP 200 probe is historical |
| `/v1/*`, `/openconfig.json` | no (proxy key; master key only for `POST /v1/keys`) | account-scoped, redacted; openconfig cache/Host observations S-001/S-002 |
| `/api/v1/*` | no (management token) | operator-only, write-only credentials; unconfigured probe returned 401 |
| `WS /bridge` | no (bridge token; optional network allowlist) | present only on the listener whose exact host+port group includes the bridge surface; outbound client dial, allowlisted relay; dedicated listener must be reachable/published unless shared; optional insecure local-provider transport S-005 |
| CLI / config files | local | 0600/0700 modes, non-root container configuration; plaintext at-rest provider credentials S-004 |
| OpenCode plugin RPC/TUI | local operator/OpenCode only | no API-key field or status value; native credential store; rotation disabled at interval zero (Task #0073/ADR-0007) |

## 6. Verification linkage

Existing mitigations have automated tests in `project/tests/` (HARD-005)
and pipeline security gates are configured (gitleaks, semgrep, trivy,
pip-audit — STD-005/STD-006). Task #0064 local evidence: 406 source tests
and 401 local-tag tests passed; Ruff clean; pip-audit 2.10.1 found no
known vulnerabilities; Semgrep 1.189.0 ran 207 rules on 44 files with 0
findings; Trivy 0.77.0 reference-SBOM scans reported 0 vulnerabilities.

These results do not establish exact intended-release compliance or
exploit absence. Hosted GitHub/GitLab/Azure results, DAST/pentest, and
container/compose builds were not run. S-001 through S-007 remain
unscored and require owner triage. Current details: `cybersec-check-report.md`
and `trivy-report.md` in this folder.

Task #0066 adds `tests/unit/test_documentation_routes.py`: eight
factory/path cases verify that all four FastAPI documentation routes
return HTTP 404 in all app factories.

Task #0079 listener and allowlist behavior is covered by the unit and
real-process integration tests referenced in ADR-0008. Its verification
evidence is in `agent-memory/tasks/logs/0079/`.

Task #0099 adds master-only ordinary-key registration. Its focused and
full-suite results, Ruff, OpenAPI/YAML checks, and requirement traceability
are recorded in `agent-memory/tasks/logs/0099/`. These are local non-container
results; hosted pipelines, DAST/pentest, and container/compose verification
remain separate release gates.
