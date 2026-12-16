# Threat Model — RoxyLLM

> Task #0039 (2026-12-16), created per governance P-003 (secure by design)
> and BeST `security.md` §10 (STRIDE). Re-run this model whenever the
> architecture changes (P-003 step 5).
>
> Architecture sources: `project/agent-memory/ARCHITECTURE.md`,
> `project/openapi/roxyllm.yaml`, ADR-0001..0004
> (`project/governance/adr/`).

## 1. System description

RoxyLLM is a self-hosted proxy in front of heterogeneous LLM providers.
One process serves (optionally on two ports, Task #0035):

- **Proxy surface** (clients): `GET /health`, `GET /v1/models`,
  `POST /v1/chat/completions`, `GET /openconfig.json`, `WS /bridge`.
- **Web interface** (operator): the self-contained Web UI (`/webui` or
  `/`), the management API `/api/v1/*` (14 operations), a second
  `GET /openconfig.json` copy pointing at the proxy port.

Credential classes (all high-entropy, generated with `secrets`):

| Class | Storage | Wire |
|---|---|---|
| Client proxy keys | SHA-256 hash only (ConfigStore, 0600) | `Authorization: Bearer` |
| Provider credentials | SecretsStore, file mode 0600, write-only | only to the registered provider |
| Management token | env `LLMPROXY_MANAGEMENT_TOKEN` | `Authorization: Bearer` on `/api/v1/*` |
| Bridge tokens | SHA-256 hash only | WS hello, one-time plaintext delivery |

## 2. Trust boundaries

| # | Boundary | Authentication | Notes |
|---|----------|----------------|-------|
| TB1 | client → proxy surface | proxy key (bearer) | `/health` is the only unauthenticated data-free endpoint; the Web UI shell is a static, data-free HARD-002 exception |
| TB2 | operator → management API | management token | constant-time compare; no token configured → every request 401 (ADR-0002) |
| TB3 | proxy → provider | registered provider credential | client key is NEVER forwarded (HARD-001) |
| TB4 | bridge CLI → proxy | bridge token over WS | bridge dials OUT (no inbound port); revoked token effective on the next relayed request (ADR-0003) |
| TB5 | bridge → local provider | optional local provider API key | stays on the bridge machine, never crosses the tunnel (Task #0033) |

## 3. STRIDE analysis

### Spoofing

| Threat | Mitigation | Status |
|--------|-----------|--------|
| Client guesses/brute-forces a proxy key | 256-bit keys (`secrets`), SHA-256 hash-only storage, constant-time comparison; no existence oracle (unknown key and unreachable model both 403/401 without distinguishing detail) | Mitigated (no rate limit/lockout — accepted risk R-001) |
| Attacker calls the management API | Dedicated operator token, separate credential class; client proxy keys never authenticate on `/api/v1/*` and the token never on `/v1/*` (ADR-0002) | Mitigated |
| Rogue bridge connects | 256-bit bridge token, hash-only storage, hello timeout, token re-checked per relayed request | Mitigated |

### Tampering

| Threat | Mitigation | Status |
|--------|-----------|--------|
| Malformed/injected request bodies | JSON object validation at the boundary; pydantic models on every management operation; unknown bridge-config keys rejected | Mitigated (345 automated tests) |
| DOM XSS in the Web UI | All dynamic values pass through the `esc()` HTML escaper; CSP `script-src 'unsafe-inline'` (no external scripts); page has zero external assets | Mitigated (CSP allows inline JS by design — residual risk R-004) |
| Config/secret file tampering on disk | Data dir 0700, `secrets.json` 0600, non-root Docker user | Mitigated |
| Open redirect via `/` / `/ui` / `/webui` | Redirect targets are fixed literals, relative Location — no user input reaches Location | Mitigated (tested) |

### Repudiation

| Threat | Mitigation | Status |
|--------|-----------|--------|
| Untraceable client activity | Client activity tracker records key ID + privacy-safe fingerprint (User-Agent + source address, 300 s window); counts only, no payloads | Partial — no persistent audit log (accepted, R-006) |

### Information disclosure

| Threat | Mitigation | Status |
|--------|-----------|--------|
| Provider credential leak to clients | Credential resolved server-side only; response bodies credential-redacted before delivery (test proves a provider echoing its credential cannot leak it); adapter errors never contain bodies | Mitigated (HARD-001/HARD-003) |
| Key material in logs/responses | Keys stored as hashes; plaintext delivered exactly once at creation; response models have no secret field by construction; logs carry no key material | Mitigated (HARD-003, tested) |
| Cross-account model access | Account scoping (`Account.allows`) on every model endpoint and export; empty selection reaches nothing (secure by default, HARD-004) | Mitigated |
| Traffic sniffing | TLS is the operator's deployment concern (reverse proxy / TLS-terminating ingress documented in the operations manuals); the proxy itself speaks HTTP | Accepted (R-005) |

### Denial of service

| Threat | Mitigation | Status |
|--------|-----------|--------|
| Request flooding / large bodies | Upstream calls time out after 120 s; blocking work runs in a threadpool | Partial — no rate limiting or body-size cap (out of scope per MISSION, R-002) |
| Bridge tunnel abuse | Per-message allowlist (GET /v1/models, POST /v1/chat/completions only); offline bridge → 503 | Mitigated |

### Elevation of privilege

| Threat | Mitigation | Status |
|--------|-----------|--------|
| Client key gains management access | Credential classes are strictly separated (TB1 vs TB2) | Mitigated (tested 401 matrix) |
| Account reaches unselected providers/models | Selection enforced server-side per request; no cached decisions | Mitigated (HARD-004) |
| Container escape / host access | Docker runtime user is non-root, data on a named volume | Mitigated |

## 4. SSRF assessment (A10)

Outbound URLs are **operator-configured** (provider base URLs at
registration, bridge local-provider URL on the bridge machine) — never
client-controlled. A client cannot make the proxy fetch an arbitrary URL:
`/v1/chat/completions` only ever targets the account's reachable, already
registered providers. The bridge is outbound-only (the proxy never dials
out to a bridge). Residual: a malicious OPERATOR can point a provider at
any URL — the operator is a trusted principal by design (R-007).

## 5. Attack surface summary

| Surface | Unauthenticated? | Risk posture |
|---------|------------------|--------------|
| `GET /health` | yes | data-free liveness string only |
| Web UI shell (`/webui`, `/`) | yes | static HTML, no data, no secrets; CSP + nosniff + DENY framing (Task #0039) |
| `/v1/*`, `/openconfig.json` | no (proxy key) | account-scoped, redacted |
| `/api/v1/*` | no (management token) | operator-only, write-only credentials |
| `WS /bridge` | no (bridge token) | outbound dial-in, allowlisted relay |
| CLI / config files | local | 0600/0700 modes, non-root container user |

## 6. Verification linkage

Every mitigation above has an automated test in `project/tests/`
(HARD-005) and the pipeline security gates (gitleaks, semgrep, trivy,
pip-audit — STD-005/STD-006). Current scan state: see
`cybersec-check-report.md` and `trivy-report.md` in this folder.
