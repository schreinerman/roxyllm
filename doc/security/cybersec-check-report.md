# Cybersecurity Check Report - 2026-12-25

> Task #0064 refresh of the `/mainu-check-cyber-sec` baseline against OWASP Top 10 and the MAInu BeST security standards.
> Governance context: P-003, STD-001, STD-004, STD-005, STD-006.
> Evidence folder: `/workspace/project/agent-memory/tasks/logs/0064/`.
>
> This is a local technical assessment, not a penetration test, hosted-pipeline result, or legal compliance certification.
> The source tree and the standalone clone's local `v0.3.0` tag were assessed separately because Task #0057 has not defined the exact intended release scope.

## Checks executed

| Check | Command | Result |
|-------|---------|--------|
| Automated tests | `/workspace/project/.venv/bin/python -m pytest tests -o addopts='' --tb=short` | Source: **406 passed, 1 existing warning**. Local tag: **401 passed, 1 existing warning**. Raw JUnit XML is archived in the evidence folder. |
| Lint | `/workspace/project/.venv/bin/ruff check src tests scripts` | **All checks passed** on both trees. |
| Dependency CVEs | `/workspace/project/.venv/bin/pip-audit -r requirements.txt -r requirements-dev.txt` | **No known vulnerabilities found** on both trees. pip-audit 2.10.1; no `--no-deps`; no hash-verification claim. |
| SAST | `/opt/mainu/.venv/bin/semgrep scan --config p/python --config p/security-audit --metrics=off src` | Semgrep **1.189.0**, **207 rules on 44 files, 0 findings** on both trees; scans were limited to tracked files. |
| Trivy filesystem/config | `trivy fs` and `trivy config` with Trivy **0.77.0** | Filesystem reports: **27 successes, 0 failures** for Dockerfile configuration; no vulnerability or secret findings in the JSON. Config reports: **20 successes, 0 failures**. |
| Reference SBOM | Trivy-generated from `requirements.txt` explicitly | `/workspace/project/doc/security/sbom.json`: CycloneDX **1.7**, **6 components**. Trivy SBOM scans of source and tag reference SBOMs reported **0 vulnerabilities**. |
| Dependency inventories | pip-audit CycloneDX output | Source: **51 components**, CycloneDX **1.4**; tag: **49 components**, CycloneDX **1.4**. Trivy reports for these pip-audit SBOMs have no `Results` section and are **not** clean-scan proof. |
| Route probes | FastAPI app-factory route/status probes | Task #0064 baseline: both trees returned **200** for `/openapi.json`, `/docs`, `/docs/oauth2-redirect`, `/redoc`. Task #0066 follow-up: both current app factories return **404** for all four (8 regression cases passed). Unconfigured `/api/v1/providers` returned **401**. |
| Hosted pipelines | GitHub Actions, GitLab CI, Azure Pipelines | **Not run for the exact release commit**. No push or publication was performed. |
| DAST / pentest / compose build | OWASP ZAP, penetration test, Docker Compose | **Not run**. Docker is forbidden in this environment. |

## Security-by-Default

`Verified` means supported by the local evidence above. `Open` means an observation needs owner triage; it is not an exploit-verified finding.

| Principle | Status | Finding |
|-----------|--------|---------|
| No default credentials | Verified with an open observation | Management authentication is required and unconfigured management requests returned 401. Generated keys use `secrets`; operator-supplied keys have no entropy check (S-007). Provider credentials are plaintext in `secrets.json` with 0600/0700 permissions (S-004). |
| Minimum attack surface | **C-21 closed; other observations open** | FastAPI documentation routes are disabled in both app factories (Task #0066; 8 regression cases passed). No sensitive-data exposure was established by the route probes. |
| Deny by default | Verified | Account scoping and management authentication have regression coverage; empty account selection reaches nothing. |
| Least privilege | Verified with an open observation | Non-root container configuration and 0600/0700 POSIX file modes are present. The at-rest provider-credential storage observation remains S-004. |
| Secure configuration defaults | **Open** | Security headers are present, but optional insecure bridge transport (S-005) and a tag-pinned rather than digest-pinned base image (S-006) need owner decisions. |
| No opt-in security | **Open** | Authentication and credential separation are structural, but insecure transport is optional and operator-supplied credential entropy is not checked. |

## OWASP Top 10

`Pass` is limited to the stated local check. `Open` identifies an unscored static-review candidate or an unverified release-level control.

| # | Category | Status | Finding |
|---|----------|--------|---------|
| A01 | Broken Access Control | Pass | Server-side account scoping and separate management/proxy credential classes are covered by tests; unconfigured management access returned 401. |
| A02 | Cryptographic Failures | Open | TLS termination remains an operator deployment concern. Plaintext provider credentials at rest (S-004) and optional insecure local-provider transport (S-005) require triage. |
| A03 | Injection | Pass with open observations | No Semgrep findings were reported. Host-derived export URLs (S-002) and URL validation/error handling (S-003) remain static-review candidates, not exploit-verified findings. |
| A04 | Insecure Design | Open | The threat model and risk register exist, but the seven static-review observations require owner triage and possible reassessment. |
| A05 | Security Misconfiguration | **C-21 closed; other observations open** | FastAPI documentation routes are disabled in both app factories (Task #0066); insecure transport and base-image pinning observations remain open. |
| A06 | Vulnerable Components | Pass with scope limits | pip-audit and the Trivy-generated reference SBOM scans found no known vulnerabilities in the checked scope. The pip-audit SBOM Trivy reports have no `Results`; hosted scans are unverified. |
| A07 | Auth & Session Failures | Open | High-entropy generation and constant-time comparison are present, but operator-supplied credential entropy (S-007), lockout/rate limiting, and sessionStorage risk remain documented owner decisions. |
| A08 | Software Integrity Failures | **Fail / open** | Artifact signing is not implemented. Hosted pipeline evidence for the exact release commit is missing, and the base image is tag-pinned (S-006). |
| A09 | Logging Failures | **Fail / open** | No persistent security audit log is implemented. Explicit `Cache-Control: no-store` is absent on openconfig responses (S-001). |
| A10 | SSRF | Open | Outbound URLs are operator-configured, but prefix-only validation and full URLs in errors (S-003), plus Host-derived export URLs (S-002), need triage. |

## Static review observations

Seven sanitized observations are recorded in `/workspace/project/agent-memory/tasks/logs/0064/static-review.md` with source references. They are **unscored and not exploit-verified**. They are not included in the existing CVSS-scored R-001 through R-010 entries and require owner triage. Task #0064 implemented no fixes; Task #0066 separately closed C-21, while the other observations remain unchanged.

## Artifacts

- [x] `threat-model.md` - refreshed with current attack-surface observations.
- [x] `risk-register.md` - existing scored entries retained; unscored observations recorded separately.
- [x] `sbom.json` - refreshed Trivy-generated reference SBOM, CycloneDX 1.7, 6 components.
- [x] `sbom-pip-audit.json` - refreshed pip-audit-generated dependency inventory, CycloneDX 1.4, 51 source components.
- [x] `cvd-policy.md` - product policy retained; public deployment/publication is not verified.
- [x] `trivy-report.md` + `trivy-report.json` - refreshed reference-SBOM scan report and raw Trivy output.

## Actions required

| Priority | Finding | Recommended action | Status |
|----------|---------|--------------------|--------|
| High | Exact release scope is unresolved | Resolve Task #0057, then rerun the complete verification on the exact intended commit. | Open |
| High | Documentation routes were live | Task #0066 disabled all four routes in both app factories and added regression coverage. | Done |
| High | Hosted pipeline evidence is missing | After authorized synchronization, run GitHub, GitLab, and Azure pipelines for the exact release commit and archive results. | Open |
| Medium | Seven static-review observations | Owner triage, authorized reproduction where needed, and documented fix/accept decisions. | Open |
| Medium | No DAST or penetration test | Run an authorized baseline DAST/pentest before a public release claim. | Not run |
| Medium | No compose/container build | Run the compose build in a Docker-enabled environment. | Not run |
| Medium | DoC is unsigned | Fill the manufacturer address and sign only after the compliance review is complete. | Open |
| Low | Artifact signing and persistent audit logging | Retain as documented risks or plan separately; no new implementation was made here. | Open |

## Summary

Local tests, Ruff, pip-audit, Semgrep, and the Trivy-generated reference SBOM scans completed with the results above. These results do not establish exact-release compliance, hosted-pipeline health, DAST/pentest coverage, or exploit absence. Seven static-review observations remain unscored and require owner triage.
