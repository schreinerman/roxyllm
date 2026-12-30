# Risk Register — RoxyLLM

> Task #0039 (2026-12-16). CVSS v3.1 base scores; entries per governance
> STD-004 / BeST `cybersecurity-risk-assessment.md`. Findings at or above
> `high` block release (STD-005); `medium`/`low` are documented here.
> Task #0064 refresh (2026-12-25) retains the existing scores without
> re-scoring and adds unscored static-review observations separately.
> Task #0079 architecture refresh (2026-12-26) documents the listener and
> allowlist controls without changing those inventories; see ADR-0008.
> Task #0087 refresh (2026-12-26) documents the persistent usage store and
> authenticated reset controls without changing the existing risk scores.
> Task #0099 refresh (2026-12-30) adds R-011 for account master-token
> compromise and records the verified registration boundary.
> Companion documents: `threat-model.md`, `cybersec-check-report.md`,
> `trivy-report.md`, `sbom.json`, `cvd-policy.md`.

| ID | Risk | CVSS (vector) | Score | Severity | Status | Treatment |
|----|------|---------------|-------|----------|--------|-----------|
| R-001 | No rate limiting / account lockout on proxy-key and management-token authentication → offline-rate brute force is infeasible (256-bit keys) but online guessing has no throttle | CVSS:3.1/AV:N/AC:H/PR:N/UI:N/S:U/C:L/I:N/A:N | 3.7 | Low | Accepted | 256-bit high-entropy keys make guessing infeasible; constant-time comparison; no existence oracle. Rate limiting is a MISSION non-goal (REQUIREMENT.md > Out of Scope). Revisit if the proxy is exposed to untrusted networks. |
| R-002 | Denial of service: no request rate limit or body-size cap on `/v1/chat/completions` | CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:U/C:N/I:N/A:L | 4.3 | Medium | Accepted | Out of scope per MISSION (no quotas/rate limiting). Upstream timeout 120 s bounds hung requests; deploy behind a reverse proxy for limits (documented in the operations manuals). |
| R-003 | Release artefacts (wheel, container image) are not cryptographically signed (STD-005 §6 suggests e.g. cosign) | CVSS:3.1/AV:N/AC:H/PR:N/UI:R/S:U/C:N/I:L/A:N | 3.6 | Low | Deferred | CI pipelines pin dependencies and publish SBOMs. Historical GitLab pipeline #1423 was green; hosted pipelines for the exact 0.3.0 release remain unverified. Signing needs registry/infra decisions — propose as a follow-up task. |
| R-004 | Web UI keeps the management token in `sessionStorage`; an XSS could read it | CVSS:3.1/AV:N/AC:H/PR:N/UI:R/S:C/C:L/I:L/A:N | 5.0 | Medium | Mitigated | All dynamic values HTML-escaped (`esc()`); CSP added in Task #0039 (`script-src 'unsafe-inline'` is required by the self-contained-page design — a nonce would need per-request templating, rejected per KISS); zero external assets/CDN; token never in localStorage/cookies/URLs. Residual: a future unescaped `innerHTML` insertion would re-open this — the CSP + escaping convention is pinned in the webui knowledge file. |
| R-005 | Traffic is not encrypted by the proxy itself (TLS termination is a deployment concern) | CVSS:3.1/AV:A/AC:H/PR:N/UI:N/S:U/C:L/I:L/A:N | 3.6 | Low | Accepted | Self-hosted LAN tool; TLS documented as the operator's responsibility (reverse proxy / ingress) in Betriebshandbuch + OperationsManual. HSTS header sent since Task #0039 so TLS deployments get it for free. |
| R-006 | No persistent audit log of authentication/management events | CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:U/C:N/I:L/A:N | 4.3 | Medium | Accepted | In-memory client activity counts only (privacy-safe fingerprint, Task #0020); uvicorn access logs remain available at the process level. Persistent audit logging is not a stated requirement (YAGNI); revisit with multi-operator support. |
| R-007 | A malicious/compromised OPERATOR can register any provider base URL (SSRF-shaped, trusted principal) and read the operator's own data | CVSS:3.1/AV:N/AC:L/PR:H/UI:N/S:U/C:L/I:L/A:N | 2.7 | Low | Accepted | The operator is the trust root by design (single-tenant self-hosted tool). Clients cannot influence outbound URLs (see threat-model.md §4). Prefix-only URL validation and full URLs in errors remain unscored observation S-003. |
| R-008 | Dependency CVEs | — | — | Closed | Monitored | Task #0064 local evidence: pip-audit 2.10.1 reported no known vulnerabilities on source and local tag; Trivy 0.77.0 scans of the Trivy-generated reference SBOMs reported 0 vulnerabilities; Semgrep reported 0 findings. pip-audit-generated SBOMs have Trivy reports with no `Results`, so they are not clean-scan proof. Hosted exact-release pipelines remain unverified. SBOM: `sbom.json` (regenerate on every dependency change). |
| R-009 | Provider echoes its credential in an error body | CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:L/I:N/A:N | 5.3 | Medium | Mitigated | `redact_credential` removes every occurrence of the registered credential before any body reaches a client; adapter errors never include response bodies; regression test with an echoing stub proves it (HARD-003). |
| R-010 | Bridge token plaintext exposure at creation | CVSS:3.1/AV:L/AC:H/PR:N/UI:R/S:U/C:L/I:N/A:N | 2.5 | Low | Mitigated | One-time delivery to the operator's terminal only; hash-only storage; token never logged, listed, or re-shown; revoke effective on the next relayed request. |
| R-011 | Compromise of an account master token lets an attacker mint additional ordinary keys for that account | CVSS:3.1/AV:N/AC:H/PR:L/UI:N/S:U/C:L/I:L/A:N | 4.2 | Medium | In Progress | ADR-0011: one master per account; `POST /v1/keys` derives the account from the authenticated master; ordinary keys cannot register; masters cannot mint masters or access `/api/v1/*`; hash-only storage, one-time delivery, rotation, and revocation remain enforced. Residual risk requires owner monitoring. Task #0099 verification passed on 2026-12-30: 12 focused tests and the full suite (587 tests) passed, with Ruff and OpenAPI checks green. The risk remains In Progress for owner monitoring, not because verification is pending. |

## Task #0099 account master-token review (2026-12-30)

Task #0099 adds a delegated account-scoped registration capability. The new
endpoint does not expose key listings, revocation, provider configuration, or
the operator management API. The R-011 score covers compromise of a master
token; the mitigations reduce privilege but do not make a leaked master
harmless. No new unauthenticated endpoint or plaintext secret store is added.

## Task #0079 listener and allowlist review (2026-12-26)

RoxyLLM can run one to three listeners for the WebUI, proxy and bridge
surfaces. Surfaces share a listener only when both the bind host and port
match; equal numeric ports on different hosts remain independent. The
default bind host is `0.0.0.0`, and a dedicated listener must be reachable
and published by the deployment unless it shares the exact host+port pair
with another surface.

Optional exact allowlists normalize Host-header hostnames case-insensitively
without a port or trailing dot, and normalize client IP addresses for matching
against the ASGI client address. Empty lists allow all; when present,
hostname and IP lists are ANDed. Rejected
HTTP requests return 403 and rejected WebSocket connections close with 4403.
Security-header middleware is outside the allowlist middleware, so 403
responses retain the security headers. `WS /bridge` is placed only on the
listener assigned to the bridge surface. The bridge client still dials out;
a dedicated server-side listener does not open an inbound path into the
local provider network.

This documentation refresh does not assign a new CVSS score or change the
existing R-001..R-010 and S-001..S-007 inventories. Deployment exposure of
dedicated listeners and the allow-all defaults remain owner review items;
allowlists do not replace authentication or TLS. Task #0079 verification
results and the post-documentation verification note are in ADR-0008.

## Task #0087 persistent usage review (2026-12-26)

`TokenUsageStore` persists only key/provider/model identifiers and aggregate
PP/TG counts in `usage.json`. Records are validated, writes are atomic, POSIX
files are owner-only, and split listeners share one store. Status exposes the
same aggregates at provider, model, and token-endpoint levels. Provider and
model resets require the management token, return 204, and leave configuration,
credentials, keys, and client activity unchanged. Error or malformed provider
usage is not counted.

These controls add no credential class and no unauthenticated data endpoint.
Reset operations are not written to a persistent audit log; this remains
covered by R-006. No new CVSS score or S-001..S-007 observation is assigned in
this documentation refresh. Task #0087 verification: 536 Python tests passed,
Ruff passed, OpenAPI YAML parsed, and Chromium smoke passed at 375/768/1280px
with model reset, provider reset, and restart persistence.

## Severity distribution

- Critical: 0
- High: 0
- Medium: 5 (R-002, R-004, R-006, R-009, R-011 — statuses and treatments are listed above)
- Low: 5 (R-001, R-003, R-005, R-007, R-010)

## Unscored static-review observations — Task #0064

S-001 through S-007 are **not** included in the CVSS distribution above.
They are static-review candidates, not exploit-verified findings, and
require owner triage. No fixes or formal risk acceptances were made.

| ID | Observation | Status |
|----|-------------|--------|
| S-001 | Openconfig responses lack an explicit `Cache-Control: no-store` header | Open — owner triage |
| S-002 | Exported proxy base URLs use request scheme and Host-derived hostname | Open — owner triage |
| S-003 | Provider URL validation is prefix-only and errors include full URLs | Open — owner triage |
| S-004 | Provider credentials are plaintext in `secrets.json` with 0600/0700 POSIX permissions | Open — owner triage |
| S-005 | Bridge supports optional insecure local-provider transport | Open — owner triage |
| S-006 | Dockerfile base image is pinned by tag, not digest | Open — owner triage |
| S-007 | Operator-supplied keys/tokens have no entropy check | Open — owner triage |

Full source references and required owner actions are in
`/workspace/project/agent-memory/tasks/logs/0064/static-review.md`.

## Review triggers

Re-score on: architecture change (P-003), listener/allowlist configuration
change, persistent usage schema or reset-scope change, new credential class,
exposure beyond the LAN, multi-operator support, or any new CVE affecting a
pinned dependency (pipeline SCA gate is the automatic trigger). Also re-assess after Task #0057 defines release
scope and after owner triage of S-001 through S-007.
