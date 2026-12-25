# CRA Compliance Check - 2026-12-25

> Task #0064 refresh of the `/mainu-check-cra` technical self-assessment for RoxyLLM 0.3.0.
> Reference: EU Cyber Resilience Act (Regulation (EU) 2024/2847), BeST `cyber-resilience-act.md`, and governance rules P-003, STD-001, STD-004, STD-005.
>
> **Draft disclaimer:** this is not a legally reviewed compliance determination, official conformity assessment, or permission to place the product on the market. A qualified legal and cybersecurity review remains required.
>
> **Version and release scope:** the local source tree and the standalone clone's local `v0.3.0` tag were checked independently. Task #0057 has not defined the exact intended release commit. No hosted pipeline, tag publication, or market-placement claim is made.

**Product**: RoxyLLM (self-hosted LLM proxy; Python package and Docker configuration)
**Version assessed**: 0.3.0 local source and local `v0.3.0` tag
**Manufacturer**: Manuel Schreiner (io-expert), info@io-expert.com
**CRA Scope**: Conservatively treated as **in scope** for this draft assessment; see below
**Product Class**: **Default** (unlisted in Annex III)
**Conformity Assessment**: **Module A** (internal control / self-assessment), subject to owner and legal review

## Scope determination

- Direct/indirect network connection: **yes** - the product is an HTTP proxy, WebSocket bridge, and Web UI service.
- Market activity: the product is Apache-2.0 open source. Non-monetised FOSS may be out of CRA scope while no commercial activity attaches to it; this draft conservatively prepares for full CRA compliance. Paid support, a hosted offering, or other commercial activity requires a new scope decision.
- Exclusions (medical, motor, aviation, marine, defence): none identified.
- Radio equipment: none identified; RED is not assessed as applicable to this software product.

## Product class

RoxyLLM is an application-layer proxy for LLM APIs and does not match the listed identity/PAM, browser, antivirus, VPN, network-management, SIEM, OS, router, hypervisor, container-runtime, firewall, IDS/IPS, HSM, smart-meter, or smart-card categories. The draft classification is **Default**, with **Module A** self-assessment. This classification requires owner and legal confirmation before use in a declaration.

## Status vocabulary

- **Local evidence**: a command or source check passed in the stated local scope.
- **Partial**: evidence exists, but a documented gap or unresolved scope remains.
- **Accepted gap**: an existing documented risk accepted by the project; not a new acceptance by this run.
- **Open**: owner, legal, release, or verification work is still required.

## Annex I Part I - Product Properties

| Requirement | Status | Gap / Note |
|-------------|--------|-----------|
| No known exploitable vulnerabilities at market placement | **Open** | Local pip-audit, Semgrep, and Trivy-generated reference-SBOM scans found no known vulnerabilities/findings in the checked scope. This does not prove exploit absence or exact-release compliance; seven static-review observations are unscored and need triage. DAST/pentest and hosted release scans were not run. |
| Secure by default configuration | **Partial** | Management authentication is required and unconfigured management requests returned 401; account scoping is tested. FastAPI documentation routes are disabled (Task #0066), and insecure transport, base-image pinning, and credential-entropy observations remain open. |
| Confidentiality / integrity / availability protection | **Partial** | Proxy keys are hash-only and management/proxy credential classes are separated. Provider credentials are plaintext in `secrets.json` with 0600/0700 POSIX permissions (S-004); TLS termination is an operator responsibility. Openconfig caching and Host-derived URL observations are S-001/S-002. |
| Attack surface minimised | **Partial** | The contract-documented surface is the documented HTTP API surface. Task #0066 disables `/openapi.json`, `/docs`, `/docs/oauth2-redirect`, and `/redoc` in both app factories; regression tests require HTTP 404. Other attack-surface observations remain open; no sensitive-data exposure was established. |
| DoS resilience | **Accepted gap** | No rate limiting or request-body cap is implemented (R-002, MISSION non-goal). The 120 s upstream timeout and operator reverse-proxy recommendation are documented. Revisit for exposure beyond a trusted LAN. |
| Minimise impact of incidents | **Partial** | Account scoping, bridge revocation, one-time key delivery, and credential redaction have tests. The static-review observations require owner triage before a broader assurance claim. |
| Record and monitor security events | **Partial** | In-memory activity counts and process access logs exist; there is no persistent security audit log (R-006). Openconfig responses lack an explicit `Cache-Control: no-store` header (S-001). |
| Automatic security update capability | **Partial / justified** | Updates are operator-driven through pinned wheels, image tags, or source tags. There is no manufacturer push channel or artifact signing; see `secure-update-policy.md` and R-003. |
| Privacy by design | **Open** | The design is self-hosted with no external assets or telemetry. IP-derived activity fingerprints and prompts passed to providers still require an owner privacy review; this report does not claim GDPR compliance. |

## Annex I Part II - Vulnerability Handling

| Obligation | Status | Gap / Note |
|-----------|--------|-----------|
| SBOM maintained, machine-readable | **Partial** | `sbom.json` is a Trivy-generated CycloneDX 1.7 reference with 6 components. `sbom-pip-audit.json` is a separate CycloneDX 1.4 inventory with 51 source components. No schema validation was run. Trivy has no `Results` for the pip-audit-generated SBOMs, so those files are not clean-scan proof. |
| Vulnerabilities patched without delay | **Open / process documented** | The CVD and CI processes are documented, but no exact-release hosted pipeline or release remediation verification was performed. Static-review observations require owner triage. |
| Regular security tests | **Partial** | Local evidence: 406 source tests and 401 tagged-clone tests, Ruff clean, pip-audit clean, Semgrep 207 rules/44 files/0 findings, and Trivy filesystem/config reports. No DAST, penetration test, fuzzing, or hosted all-three-pipeline result was run. |
| Fixed vulnerabilities publicly disclosed | **Partial** | Release notes and the CVD workflow are documented. No CVE assignment process or public disclosure of this assessment was verified. |
| CVD policy in place and public | **Partial** | `cvd-policy.md` defines the product contact and workflow. Public availability of the policy and each deployment's `security.txt` was not verified; no publication occurred. |
| Secure update distribution | **Partial** | Versioned wheel/image/source update routes are documented. Artifact signing is deferred (R-003), the base image is tag-pinned (S-006), and hosted pipeline verification is missing. |
| Free security updates | **Documented** | Apache-2.0 with no paid tier; security updates carry no charge. This is a policy statement, not a market-placement verification. |

## Annex VII - Technical Documentation

| Document | Present | Location / Gap |
|----------|---------|----------------|
| Cybersecurity risk assessment | Yes | `cra-risk-assessment.md`, refreshed for the local 0.3.0 assessment |
| Threat model (STRIDE) | Yes | `threat-model.md`, refreshed with current attack-surface observations |
| Risk register | Yes | `risk-register.md`; R-001..R-010 retain existing scores, S-001..S-007 are unscored |
| Annex I justification | Yes | `annex1-justification.md`, refreshed with evidence and open points |
| SBOM and policy | Yes | `sbom.json`, `sbom-pip-audit.json`, `sbom-policy.md`; schema validation and full coverage remain open |
| CVD policy / security.txt | Yes, with limitation | `cvd-policy.md`; runtime operator `security.txt` support exists, but public deployment/configuration was not verified |
| Secure update policy | Yes | `secure-update-policy.md`; signing and hosted evidence remain open |
| EU declaration of conformity | **Draft** | `eu-declaration-of-conformity.md`; unsigned, manufacturer address TBD, exact release version pending Task #0057 |
| Test and scan reports | Yes, local only | `cybersec-check-report.md`, `trivy-report.md`, and `/workspace/project/agent-memory/tasks/logs/0064/` |

## Art. 14 - Reporting Readiness (applies from 11 September 2026)

| Check | Status |
|-------|--------|
| Single point of contact for vulnerability reports | Defined in `cvd-policy.md`: info@io-expert.com; public availability not verified |
| Operator disclosure channel | Runtime support for operator-supplied `LLMPROXY_SECURITY_*` values exists; a configured deployment was not verified |
| ENISA reporting process documented | Yes - runbook below |
| Incident runbook with 24 h / 72 h deadlines | Yes - runbook below |

### Art. 14 runbook (active exploitation / severe incident)

1. **Awareness**: record the report, CVE, or pipeline signal and the timestamp when awareness begins.
2. **Within 24 h**: submit an ENISA early warning through the single reporting platform to the CSIRT coordinator of the manufacturer's main EU establishment, with product identification, affected Member States if known, and suspicion of active exploitation.
3. **Within 72 h**: provide the vulnerability/incident notification with the nature of the issue, initial assessment, and corrective or mitigating measures available to users.
4. **Fix**: follow `cvd-policy.md`, add regression coverage, and obtain the required pipeline and release verification.
5. **Within 14 days of fix availability** for an exploited vulnerability: provide the final report with description, CVSS if assigned, CVE ID if assigned, affected versions, patch, and remediation. For severe incidents affecting the development/release pipeline, the final report is due within one month.
6. **Users and records**: update release notes, the SBOM on dependency changes, and the risk register.

## Actions Required (ordered by priority)

| # | Gap | Action | Deadline |
|---|-----|--------|----------|
| 1 | Exact intended release commit is unresolved | Resolve Task #0057 and rerun the complete verification on that commit. | Before release verification is claimed |
| 2 | Documentation routes were live | Task #0066 disabled all four routes in both app factories and added regression coverage. | Done |
| 3 | Hosted pipeline evidence is missing | After explicit authorization, synchronize and run GitHub, GitLab, and Azure pipelines for the exact release commit; archive green results. | Before release claim |
| 4 | Seven static-review observations | Owner triage, authorized reproduction where needed, and documented fix/accept decisions. | Before final risk acceptance |
| 5 | No DAST or penetration test | Run an authorized baseline DAST/pentest against a test deployment. | Before first public release claim |
| 6 | No compose/container build | Run the compose build in a Docker-enabled environment. | Before container release claim |
| 7 | DoC is unsigned | Fill the manufacturer address, resolve the exact product version, and sign after legal/technical review. | Before market placement |
| 8 | Artifact signing and persistent audit logging | Retain as documented risks or plan separate work; no implementation was made in this task. | Owner roadmap decision |
| 9 | DoS resilience and public CVD availability | Keep reverse-proxy guidance prominent and verify public disclosure channels before market placement. | Ongoing / before placement |

## Key dates

| Obligation | Applies from |
|------------|--------------|
| Vulnerability and incident reporting (Art. 14) | 11 September 2026 |
| All other obligations (full CRA) | 11 December 2027 |
