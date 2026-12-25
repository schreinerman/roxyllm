# Annex I Justification - RoxyLLM

> Task #0064 refresh (2026-12-25). One row per EU CRA (Regulation (EU) 2024/2847) Annex I requirement, with applicability, evidence/rationale, and status.
> Required by Annex VII and Art. 13(3). This is a technical draft, not a legal compliance determination.
>
> Status vocabulary: **Local evidence** = a local check passed; **Partial** = evidence exists with a gap; **Accepted gap** = an existing documented risk; **Open** = owner, release, or verification work remains.

## Annex I Part I - Product properties

| # | Requirement | Applicable | Evidence or Rationale | Status |
|---|-------------|------------|-----------------------|--------|
| 1 | No known exploitable vulnerabilities at market placement; functionally fit for purpose | Yes | Local pip-audit found no known vulnerabilities on both trees; Semgrep 1.189.0 ran 207 rules on 44 files with 0 findings; Trivy 0.77.0 scanned the Trivy-generated 6-component reference SBOM with 0 vulnerabilities. Source: 406 tests passed; local tag: 401 passed. These checks do not prove exploit absence or exact-release compliance. Seven static-review observations are unscored. DAST/pentest and hosted release scans were not run. | **Open** |
| 2 | Secure by default: no factory/default credentials, minimal services, protection by default | Yes | Management authentication is required and unconfigured `/api/v1/*` returned 401 (ADR-0002); empty account selection reaches nothing (HARD-004). FastAPI documentation routes are disabled (Task #0066). Optional insecure transport (S-005), tag-pinned base image (S-006), and no entropy check for operator-supplied credentials (S-007) remain open. | **Partial** |
| 3 | Protect data confidentiality/integrity/availability | Yes | Proxy keys are SHA-256 hash-only with constant-time comparison; management and proxy credential classes are separated. Provider credentials are plaintext in `secrets.json` with 0600/0700 POSIX permissions (S-004); TLS termination is an operator responsibility (R-005). Openconfig caching and Host-derived URL observations are S-001/S-002. | **Partial** |
| 4 | Limit attack surface | Yes | Contract-documented endpoints and credential classes are present. Task #0066 disables `/openapi.json`, `/docs`, `/docs/oauth2-redirect`, and `/redoc` in both app factories; regression tests require HTTP 404. The earlier Task #0064 HTTP 200 responses are historical; no sensitive-data exposure was established. | **Partial** |
| 5 | Minimise exposure to DoS | Yes | No rate limiting or request-body cap (R-002, Medium, existing accepted gap): generated 256-bit keys make guessing infeasible, the upstream timeout is 120 s, and reverse-proxy guidance is documented. Revisit for exposure beyond a trusted LAN. | **Accepted gap** |
| 6 | Minimise impact of incidents | Yes | Account scoping isolates clients (HARD-004); bridge token revocation is effective on the next relayed request; one-time key delivery and provider-credential redaction have regression tests. Static-review observations still require owner triage. | **Partial** |
| 7 | Record/store security-relevant events | Yes | In-memory client activity counts use privacy-safe anonymised fingerprints (Tasks #0020/#0038); uvicorn access logs are available at process level. No persistent security audit log exists (R-006). Openconfig responses lack explicit `Cache-Control: no-store` (S-001). | **Partial** |
| 8 | Be designed to limit the impact of an incident on products/machines | Yes | See row 6: account isolation, bridge re-authentication, and fail-secure authentication defaults. The breadth of assurance is limited by the open static-review observations. | **Partial** |
| 9 | Protect data minimisation / privacy by design | Yes | Self-hosted design has no external assets/CDN or telemetry. IP-derived activity fingerprints and prompts passed to providers require an owner privacy review; no GDPR compliance claim is made. | **Open** |

Note: automatic security update capability is assessed with the update-distribution obligations in Part II (rows 12-15) and in `secure-update-policy.md`.

## Annex I Part II - Vulnerability handling

| # | Obligation | Applicable | Evidence or Rationale | Status |
|---|------------|------------|-----------------------|--------|
| 10 | SBOM: process for drafting/maintaining, machine-readable format | Yes | `sbom.json` is Trivy-generated CycloneDX 1.7 with 6 components from `requirements.txt`. `sbom-pip-audit.json` is a separate CycloneDX 1.4 inventory with 51 source components (49 in the local tag). No schema validation was run. Trivy reports for pip-audit-generated SBOMs have no `Results`; see `sbom-policy.md`. | **Partial** |
| 11 | Address and remediate vulnerabilities without delay | Yes | CVD and CI processes are documented, but no exact-release hosted pipeline or release remediation verification was performed. Static-review observations require owner triage; no fixes were implemented in Task #0064. | **Open / process documented** |
| 12 | Functionally test and validate security (including automated testing) | Yes | Local evidence: 406 source tests and 401 tagged-clone tests, Ruff clean, pip-audit clean, Semgrep 207 rules/44 files/0 findings, and Trivy filesystem/config reports with 0 failures. DAST, penetration testing, fuzzing, and hosted all-three-pipeline results were not run. | **Partial** |
| 13 | Share information on vulnerabilities and fixes publicly | Yes | Release notes and the CVD workflow are documented. No CVE assignment process or public disclosure of this assessment was verified. | **Partial** |
| 14 | Provide a Coordinated Vulnerability Disclosure policy + contact | Yes | `cvd-policy.md` defines info@io-expert.com and the product workflow. Public availability of the policy and each deployment's operator `security.txt` was not verified; no publication occurred. | **Partial** |
| 15 | Secure and timely updates, including automatic security updates where applicable | Yes | Self-hosted updates are operator-driven through versioned wheels, image tags, or source tags. Artifact signing is deferred (R-003), the base image is tag-pinned (S-006), and hosted pipeline evidence is missing. No manufacturer push channel is provided; see `secure-update-policy.md`. | **Partial / justified** |
| 16 | Free-of-charge security updates | Yes | Apache-2.0, no paid tier; security updates carry no charge. This is a policy statement, not a market-placement verification. | **Documented** |

## Support period justification (Art. 13(3), BeST section 5)

Support period: **5 years** from first market placement (CRA minimum). Factors: self-hosted internal tool with expected use of at least 5 years; a pure Python wheel runs on supported Python 3.11+ hosts; security updates are intended to remain available for at least the support period (`secure-update-policy.md`). No first-market-placement date is asserted in this draft. End-of-support notification remains a release-notes/README process item.
