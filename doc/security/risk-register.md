# Risk Register — RoxyLLM

> Task #0039 (2026-12-16). CVSS v3.1 base scores; entries per governance
> STD-004 / BeST `cybersecurity-risk-assessment.md`. Findings at or above
> `high` block release (STD-005); `medium`/`low` are documented here.
> Companion documents: `threat-model.md`, `cybersec-check-report.md`,
> `trivy-report.md`, `sbom.json`, `cvd-policy.md`.

| ID | Risk | CVSS (vector) | Score | Severity | Status | Treatment |
|----|------|---------------|-------|----------|--------|-----------|
| R-001 | No rate limiting / account lockout on proxy-key and management-token authentication → offline-rate brute force is infeasible (256-bit keys) but online guessing has no throttle | CVSS:3.1/AV:N/AC:H/PR:N/UI:N/S:U/C:L/I:N/A:N | 3.7 | Low | Accepted | 256-bit high-entropy keys make guessing infeasible; constant-time comparison; no existence oracle. Rate limiting is a MISSION non-goal (REQUIREMENT.md > Out of Scope). Revisit if the proxy is exposed to untrusted networks. |
| R-002 | Denial of service: no request rate limit or body-size cap on `/v1/chat/completions` | CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:U/C:N/I:N/A:L | 4.3 | Medium | Accepted | Out of scope per MISSION (no quotas/rate limiting). Upstream timeout 120 s bounds hung requests; deploy behind a reverse proxy for limits (documented in the operations manuals). |
| R-003 | Release artefacts (wheel, container image) are not cryptographically signed (STD-005 §6 suggests e.g. cosign) | CVSS:3.1/AV:N/AC:H/PR:N/UI:R/S:U/C:N/I:L/A:N | 3.6 | Low | Deferred | CI pipelines pin dependencies and publish SBOMs (GitLab pipeline green incl. sbom/sca jobs); signing needs registry/infra decisions — propose as a follow-up task. |
| R-004 | Web UI keeps the management token in `sessionStorage`; an XSS could read it | CVSS:3.1/AV:N/AC:H/PR:N/UI:R/S:C/C:L/I:L/A:N | 5.0 | Medium | Mitigated | All dynamic values HTML-escaped (`esc()`); CSP added in Task #0039 (`script-src 'unsafe-inline'` is required by the self-contained-page design — a nonce would need per-request templating, rejected per KISS); zero external assets/CDN; token never in localStorage/cookies/URLs. Residual: a future unescaped `innerHTML` insertion would re-open this — the CSP + escaping convention is pinned in the webui knowledge file. |
| R-005 | Traffic is not encrypted by the proxy itself (TLS termination is a deployment concern) | CVSS:3.1/AV:A/AC:H/PR:N/UI:N/S:U/C:L/I:L/A:N | 3.6 | Low | Accepted | Self-hosted LAN tool; TLS documented as the operator's responsibility (reverse proxy / ingress) in Betriebshandbuch + OperationsManual. HSTS header sent since Task #0039 so TLS deployments get it for free. |
| R-006 | No persistent audit log of authentication/management events | CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:U/C:N/I:L/A:N | 4.3 | Medium | Accepted | In-memory client activity counts only (privacy-safe fingerprint, Task #0020); uvicorn access logs remain available at the process level. Persistent audit logging is not a stated requirement (YAGNI); revisit with multi-operator support. |
| R-007 | A malicious/compromised OPERATOR can register any provider base URL (SSRF-shaped, trusted principal) and read the operator's own data | CVSS:3.1/AV:N/AC:L/PR:H/UI:N/S:U/C:L/I:L/A:N | 2.7 | Low | Accepted | The operator is the trust root by design (single-tenant self-hosted tool). Clients cannot influence outbound URLs (see threat-model.md §4). |
| R-008 | Dependency CVEs | — | — | Closed | Monitored | All dependencies pinned (requirements.txt / pyproject.toml); pip-audit clean, trivy SBOM scan 0 findings (Task #0039), CI gates: pip-audit, semgrep, trivy sbom/scv, gitleaks — pipeline #1423 all 10 jobs green. SBOM: `sbom.json` (regenerate on every dependency change). |
| R-009 | Provider echoes its credential in an error body | CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:L/I:N/A:N | 5.3 | Medium | Mitigated | `redact_credential` removes every occurrence of the registered credential before any body reaches a client; adapter errors never include response bodies; regression test with an echoing stub proves it (HARD-003). |
| R-010 | Bridge token plaintext exposure at creation | CVSS:3.1/AV:L/AC:H/PR:N/UI:R/S:U/C:L/I:N/A:N | 2.5 | Low | Mitigated | One-time delivery to the operator's terminal only; hash-only storage; token never logged, listed, or re-shown; revoke effective on the next relayed request. |

## Severity distribution

- Critical: 0
- High: 0
- Medium: 4 (R-002, R-004, R-006, R-009 — all mitigated or accepted with rationale)
- Low: 5 (R-001, R-003, R-005, R-007, R-010)

## Review triggers

Re-score on: architecture change (P-003), new credential class, exposure
beyond the LAN, multi-operator support, or any new CVE affecting a pinned
dependency (pipeline SCA gate is the automatic trigger).
