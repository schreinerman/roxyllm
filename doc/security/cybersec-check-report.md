# Cybersecurity Check Report — 2026-12-16

> Task #0039. Produced by the `/mainu-check-cyber-sec` flow against
> OWASP Top 10 and the MAInu BeST security standards
> (`MAInu/BeST/security.md`), governance rules P-003, STD-001, STD-004,
> STD-005, STD-006 (resolved via `governance_resolve.py --goal
> "cybersecurity"`).
>
> Evidence folder: `project/agent-memory/tasks/logs/0039/`
> (`pytest.xml`, `pytest-after-fix.xml`, `pip-audit.txt`, `ruff.txt`,
> `ruff-after-fix.txt`, `semgrep.txt`).

## Checks executed (commands + results)

| Check | Command | Result |
|-------|---------|--------|
| Automated tests (HARD-005) | `.venv/bin/python -m pytest tests` | 333 passed before fix → **345 passed after fix** (+12 security-header tests) |
| Lint | `ruff check src tests scripts` | All checks passed |
| Dependency CVEs (pip) | `pip-audit -r requirements.txt -r requirements-dev.txt --no-deps` | No known vulnerabilities found |
| SBOM | `trivy fs --format cyclonedx --output doc/security/sbom.json project/` | Generated (CycloneDX, 4 language-specific files) |
| SBOM scan | `python3 MAInu/scripts/cra-run-trivy.py --sbom doc/security/sbom.json` | **Critical=0, High=0, Medium=0, Low=0** (`trivy-report.md`) |
| SAST (local) | `semgrep scan --config p/python --config p/security-audit src/` | 200 rules, 41 targets, **0 findings** |
| Secret scan (source) | grep sweep for hardcoded credentials in `src/` + `scripts/` | No findings; `.env.example` carries empty values only |
| CI security gates | GitLab pipeline #1423 (gitleaks, semgrep, trivy sbom/scv, iac-scan, pytest) | All 10 jobs green (PROJECT.md, Task #0022/#0028) |
| Local pre-push mirror | `scripts/security-check-local.py` | Requires Docker — not runnable in this container; CI remains the authoritative gate (STD-006 §6) |

## Security-by-Default

| Principle | Status | Finding |
|-----------|--------|---------|
| No default credentials | Pass | Management token required; without it every `/api/v1/*` request answers 401 (ADR-0002, tested). Keys are 256-bit `secrets`-generated, hash-only storage. No demo/factory keys anywhere. |
| Minimum attack surface | Pass | Two ports at most (proxy + web interface); `/health` is the only unauthenticated data endpoint; the Web UI shell is a static, data-free HARD-002 exception documented in the contract. No debug/dev endpoints. |
| Deny by default | Pass | Account with empty selection reaches nothing (`Account.allows`, HARD-004); unknown model → 403 without existence oracle; no management token → all 401. |
| Least privilege | Pass | Docker runtime user non-root; data dir 0700, `secrets.json` 0600; bridge token re-checked per request; management token never authenticates on `/v1/*` and vice versa. |
| Secure configuration defaults | **Fixed (Task #0039)** | Security response headers were missing on all HTTP responses (BeST `security.md` §8). Added `SecurityHeadersMiddleware` (CSP, nosniff, X-Frame-Options DENY, Referrer-Policy, Permissions-Policy, HSTS) to BOTH app factories + 12 regression tests. |
| No opt-in security | Pass | Authentication, credential isolation, redaction and hashing are structural (response models have no secret field), not configuration options. |

## OWASP Top 10

| # | Category | Status | Finding |
|---|----------|--------|---------|
| A01 | Broken Access Control | Pass | Server-side enforcement everywhere: proxy key → account scoping (HARD-002/004), operator token strictly separated from client keys (ADR-0002), 401 matrix tested. |
| A02 | Cryptographic Failures | Pass (note) | Keys/credentials: SHA-256 hash-only storage + constant-time compare (appropriate for high-entropy tokens, not passwords — ADR-0001). TLS termination is the operator's deployment concern (risk R-005, documented in both operations manuals). |
| A03 | Injection | Pass | JSON object validation + pydantic on every boundary; no SQL, no shell execution; Web UI HTML-escapes all dynamic values (`esc()`); redirects are fixed literals (no open redirect). |
| A04 | Insecure Design | Pass (closed gap) | Threat model was missing → **created** (`threat-model.md`, STRIDE over all 5 trust boundaries); ADR-0001..0004 document the security-relevant decisions. |
| A05 | Security Misconfiguration | **Fixed** | Security headers added (see Security-by-Default above). Dockerfile hardened (non-root, pinned base, healthcheck). `.gitignore` covers secrets/caches. |
| A06 | Vulnerable Components | Pass | All dependencies pinned; pip-audit + trivy SBOM scan 0 findings; CI gates pip-audit/semgrep/trivy on every MR (STD-005). |
| A07 | Auth & Session Failures | Pass (note) | High-entropy tokens, constant-time comparison, no lockout oracle, one-time plaintext delivery. No MFA/lockout/rate limit — MISSION non-goal, accepted risks R-001/R-002. Web UI token in sessionStorage (R-004, mitigated by CSP + escaping). |
| A08 | Software Integrity Failures | Partial (documented) | Pipelines pin dependencies/images and publish the wheel + SBOM; artefact signing (cosign) not implemented → risk R-003 (low, deferred with rationale). |
| A09 | Logging Failures | Pass | Credentials never logged: response bodies credential-redacted (echoing-stub regression test), adapter errors exclude bodies, response models have no secret field; activity tracker stores counts only. No persistent audit log (R-006, accepted). |
| A10 | SSRF | Pass (note) | Outbound URLs are operator-configured only, never client-controlled; bridge is outbound-only; relay allowlisted to two endpoints. Malicious-operator scenario accepted (R-007, trusted principal). |

## Missing Artifacts

All four were missing; all four created in this task (Task #0039):

- [x] `doc/security/threat-model.md` — STRIDE over the current architecture
- [x] `doc/security/risk-register.md` — 10 CVSS-scored entries
- [x] `doc/security/sbom.json` — CycloneDX via trivy (regenerate on dependency changes)
- [x] `doc/security/cvd-policy.md` — ISO 29147-aligned disclosure policy
- [x] `doc/security/trivy-report.md` + `trivy-report.json` — scan reports (cra-run-trivy.py)

## Actions Required

| Priority | Finding | Recommended Fix | Status |
|----------|---------|-----------------|--------|
| ~~Medium~~ | Security headers missing on all HTTP responses (A05) | `SecurityHeadersMiddleware` in both app factories + tests | **DONE (Task #0039)** |
| ~~Medium~~ | Threat model / risk register / SBOM / CVD policy missing (A04, CRA Art. 13) | Created in `doc/security/` | **DONE (Task #0039)** |
| Low | No release artefact signing (A08, STD-005 §6) | Add cosign/signing to the pipelines — needs registry decision | Deferred → risk R-003 |
| Low | No persistent audit log (A09) | Add only with multi-operator support | Accepted → risk R-006 |
| Low | No rate limiting / body-size cap | Reverse proxy in front (documented); revisit if exposed beyond LAN | Accepted → risks R-001/R-002 |

## Summary

`Cybersecurity check complete. Critical: 0, High: 0, Medium: 0 open (2 fixed in this task), Low: 0 open (3 accepted, documented in the risk register).`

No known vulnerabilities are open: pip-audit, trivy (SBOM + filesystem),
semgrep and the CI gates are all green, and the two process findings
(missing headers, missing security artifacts) were fixed/created in this
task. Remaining items are accepted risks with documented rationale in
`risk-register.md`.
