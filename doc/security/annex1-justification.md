# Annex I Justification — RoxyLLM

> Task #0040 (2026-12-16). One row per EU CRA (Regulation (EU) 2024/2847)
> Annex I requirement, with applicability, evidence/rationale and status.
> Required by Annex VII (technical documentation) and Art. 13(3).
> Evidence refers to the artefacts in `doc/security/` and the pipelines
> unless stated otherwise. Status: Compliant / Partial / Gap / N/A.

## Annex I Part I — Product properties

| # | Requirement | Applicable | Evidence or Rationale | Status |
|---|-------------|-----------|----------------------|--------|
| 1 | No known exploitable vulnerabilities at market placement; functionally fit for purpose | Yes | trivy SBOM scan 0 findings + pip-audit clean + semgrep 0 findings (Task #0039, `trivy-report.md`, `cybersec-check-report.md`); CI gates fail on high+ (STD-005); 359 automated tests (HARD-005). Re-run per release. | Compliant |
| 2 | Secure by default: no factory/default credentials, minimal services, protection by default | Yes | No default credentials anywhere; `LLMPROXY_MANAGEMENT_TOKEN` required (401 without, ADR-0002, tested); empty account selection reaches nothing (HARD-004); unknown model → 403 without oracle; at most two ports; no debug endpoints (`cybersec-check-report.md` security-by-default table). | Compliant |
| 3 | Protect data confidentiality/integrity/availability | Yes | Provider credentials: SecretsStore 0600, write-only, never in responses/logs (HARD-001/HARD-003); proxy keys SHA-256 hash-only, constant-time comparison; credential redaction of provider bodies (R-009, regression-tested). TLS in transit: operator termination (documented, R-005); HSTS header sent since Task #0039. | Compliant |
| 4 | Limit attack surface | Yes | Contract-documented endpoint set (`openapi/roxyllm.yaml`); unauthenticated surface limited to `/health`, Web UI shell/forwards, security.txt (public contact data); management/proxy credential classes never overlap. | Compliant |
| 5 | Minimise exposure to DoS | Yes | No rate limiting (R-002, Medium, ACCEPTED): 256-bit high-entropy keys make brute force infeasible; 120 s upstream timeout; operator reverse-proxy recommendation in both manuals; MISSION non-goal. Justified deviation — revisit beyond LAN exposure. | Partial (accepted) |
| 6 | Minimise impact of incidents | Yes | Account scoping isolates clients (HARD-004); bridge token revoke effective on next relayed request; one-time key delivery; fail-secure 401/403/404 defaults; no cascading trust between providers. | Compliant |
| 7 | Record/store security-relevant events | Yes | In-memory client-activity counts per token endpoint with privacy-safe anonymised machine fingerprints (Task #0020/#0038, never raw addresses); uvicorn access logs at process level. Persistent audit log: R-006, ACCEPTED (not a stated requirement, YAGNI) — documented limitation, revisit with multi-operator support. | Partial (accepted) |
| 8 | Be designed to limit the impact of an incident on products/machines | Yes | See row 6: isolation mechanisms, no shared state between accounts, bridge connections re-authenticated per request. | Compliant |
| 9 | Protect data minimisation / privacy by design | Yes | Self-hosted, no telemetry, no external assets/CDN; fingerprints anonymised to 8-hex prefix (Task #0038 privacy decision); no personal data stored by design (prompts pass through to providers). | Compliant |

Note: the BeST checklist lists "automatic security update capability"
separately; for this product it is covered together with the update
distribution obligations in Part II (rows 12-14) and justified in
`secure-update-policy.md`.

## Annex I Part II — Vulnerability handling

| # | Obligation | Applicable | Evidence or Rationale | Status |
|---|-----------|-----------|----------------------|--------|
| 10 | SBOM: process for drafting/maintaining, machine-readable format | Yes | `sbom.json` (CycloneDX 1.7 via trivy, 24 components); policy + CI integration + regeneration-on-dependency-change in `sbom-policy.md`; sbom job in all three pipelines; released as pipeline artefact (30 days). | Compliant |
| 11 | Address and remediate vulnerabilities without delay | Yes | CI security gates (gitleaks, semgrep, trivy sbom/scv, pip-audit) fail on high+ (STD-005); CVD fix timeline Critical/High before next release (`cvd-policy.md`); regression test per fix (HARD-005). | Compliant |
| 12 | Functionally test and validate security (incl. automated testing) | Yes | 359 automated tests in all three pipelines; SAST (semgrep, 200 rules), SCA (trivy, pip-audit), secrets (gitleaks), IaC scan; security-header regression suite (Task #0039). DAST/pentest not yet run — Default class, not mandatory; action #2 in `cra-compliance-check.md`. | Partial |
| 13 | Share information on vulnerabilities and fixes publicly | Yes | Release notes + changelog per release; CVE-request path (CNA) not yet assigned — action #3 in `cra-compliance-check.md`; Art. 14 runbook documented (`cra-compliance-check.md`). | Partial |
| 14 | Provide a Coordinated Vulnerability Disclosure policy + contact | Yes | `cvd-policy.md` (ISO/IEC 29147): contact info@io-expert.com, acknowledgement ≤ 3 business days, safe harbor, scope. Valid for the RoxyLLM PRODUCT. Deployments additionally serve the OPERATOR's disclosure contact at `/.well-known/security.txt` (RFC 9116) from `LLMPROXY_SECURITY_*` env (Task #0040; 404 when unconfigured — never invented data). | Compliant |
| 15 | Secure and timely updates, including automatic security updates where applicable | Yes | Self-hosted server product: updates are operator-driven via version-pinned wheel (pip) / Docker image; dependencies fully pinned; pipeline-published SBOM + signed-by-nothing status documented (R-003, Low, deferred). N/A justification for PUSH automatic updates: the product has no manufacturer-operated update channel; `secure-update-policy.md` documents the delivery, integrity and rollback model. | Partial (justified) |
| 16 | Free-of-charge security updates | Yes | Apache-2.0, no paid tier; security updates carry no charge. | Compliant |

## Support period justification (Art. 13(3), BeST §5)

Support period: **5 years** from first market placement (CRA minimum).
Factors: self-hosted internal tool with expected use ≥ 5 years; pure
Python wheel runs on any supported Python ≥ 3.11 host, so maintenance
cost stays low; security updates remain available for at least the
support period (`secure-update-policy.md`). End-of-support notification:
release notes + README version note at support end.