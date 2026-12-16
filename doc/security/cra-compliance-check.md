# CRA Compliance Check — 2026-12-16

> Task #0040. Produced by the `/mainu-check-cra` flow against the EU
> Cyber Resilience Act (Regulation (EU) 2024/2847), BeST
> `cyber-resilience-act.md`, governance rules P-003, STD-001, STD-004,
> STD-005 (resolved via `governance_resolve.py`). Companion documents:
> `cra-risk-assessment.md`, `annex1-justification.md`, `threat-model.md`,
> `risk-register.md`, `sbom.json`, `sbom-policy.md`, `cvd-policy.md`,
> `secure-update-policy.md`, `eu-declaration-of-conformity.md`,
> `trivy-report.md`.
>
> **Draft disclaimer:** this check is a technical self-assessment draft.
> It has NOT been legally reviewed and is not legal advice or official
> compliance proof. Before market placement, a qualified legal and
> cybersecurity review is mandatory.

**Product**: RoxyLLM (self-hosted LLM proxy; Python package + Docker image)
**Version assessed**: 0.2.x (wheel `roxyllm-0.2.0-py3-none-any.whl`)
**Manufacturer**: Manuel Schreiner (io-expert), info@io-expert.com
**CRA Scope**: **In scope** (conservative assessment — see below)
**Product Class**: **Default** (unlisted in Annex III)
**Conformity Assessment**: **Module A** (internal control / self-assessment)

## Scope determination

- Direct/indirect network connection: **yes** — the product IS a network
  service (HTTP proxy, WebSocket bridge, Web UI).
- Placed on the EU market through commercial activity: the product is
  published as free open source (Apache-2.0, GitLab `ai/llm-proxy`).
  Non-monetised FOSS is formally **out of CRA scope** (Art. 2(1),
  BeST `cyber-resilience-act.md` §2) as long as no commercial activity
  attaches to it. The manufacturer nevertheless prepares the product for
  full CRA compliance (this task), so the check treats it **in scope**.
  If RoxyLLM is ever monetised (paid support, hosted offering, data
  collection beyond security), the FOSS exemption is lost immediately.
- Exclusions (medical, motor, aviation, marine, defence): none apply.

## Product class

RoxyLLM appears in none of the Annex III categories (not identity/PAM,
browser, antivirus, VPN, network management for devices, SIEM, OS,
router, hypervisor, container runtime, firewall, IDS/IPS, HSM, smart
meter gateway, smart card). It is an application-layer proxy for LLM
APIs. **Class: Default** → conformity assessment **Module A**
(self-assessment), CE marking + EU declaration of conformity required
before market placement.

## Annex I Part I — Product Properties

| Requirement | Status | Gap / Note |
|-------------|--------|-----------|
| No known exploitable vulnerabilities at market placement | Compliant | trivy SBOM scan 0 findings, pip-audit clean, semgrep 0 findings, CI gates green (Task #0039 evidence). Re-run per release. |
| Secure by default configuration | Compliant | No default credentials; management token REQUIRED (all `/api/v1/*` → 401 without it, ADR-0002); empty account selection reaches nothing (HARD-004); no debug endpoints. |
| Confidentiality / integrity / availability protection | Compliant (deployment note) | Credentials hash-only / 0600, constant-time comparison, TLS-protected wire via operator reverse proxy (risk R-005: TLS termination is the operator's duty, documented in both manuals). |
| Attack surface minimised | Compliant | Minimal endpoint set documented in `openapi/roxyllm.yaml`; at most two ports; unauthenticated surface = `/health`, Web UI shell, security.txt (public contact data only). |
| DoS resilience | Accepted gap | No rate limiting / body-size cap (risk R-002, MISSION non-goal). 120 s upstream timeout bounds hung requests; operators deploy behind a reverse proxy (documented). Revisit if exposed beyond the LAN. |
| Minimise impact of incidents | Compliant | Account scoping isolates tenants; bridge token revoke effective on next request; one-time key delivery; provider-credential redaction (R-009). |
| Record and monitor security events | Partial | In-memory client-activity counts (privacy-safe fingerprints, Task #0020/#0038) + uvicorn access logs; no persistent audit log (risk R-006, accepted — not a stated requirement). Documented limitation. |
| Automatic security update capability | Partial | No built-in auto-update: RoxyLLM is self-hosted; updates are operator-driven via pinned wheel / Docker image (see `secure-update-policy.md`). The mechanism to deliver secure updates exists and is documented; automatic push-update is not applicable to a self-hosted server product (justified in `annex1-justification.md`). |
| Privacy by design | Compliant | Self-hosted, no telemetry, no external assets/CDN; machine fingerprints anonymised (8-hex prefix, Task #0038); data minimisation in status/activity features. |

## Annex I Part II — Vulnerability Handling

| Obligation | Status | Gap / Note |
|-----------|--------|-----------|
| SBOM maintained, machine-readable | Compliant | `sbom.json` (CycloneDX 1.7, trivy, 24 components); regeneration policy + CI integration in `sbom-policy.md`; sbom job in all three pipelines. |
| Vulnerabilities patched without delay | Compliant | CI security gates block release on high+ (STD-005); CVD fix timeline: Critical/High fixed before next release (`cvd-policy.md`). |
| Regular security tests | Partial | SAST (semgrep), SCA (trivy, pip-audit), secrets (gitleaks), IaC/container scan and 359 automated tests run in every pipeline. No DAST/pentest yet (Default class — not mandatory; recommended before first public release, see actions). |
| Fixed vulnerabilities publicly disclosed | Partial | Release notes + changelog carry fix information; no CVE assignment process yet (open-source product — CVEs via a CNA if requested; process documented in the Art. 14 runbook below). |
| CVD policy in place and public | Compliant | `cvd-policy.md` (ISO/IEC 29147), contact info@io-expert.com; valid for the RoxyLLM PRODUCT. Operators supply their own `security.txt` — served by RoxyLLM at `/.well-known/security.txt` from `LLMPROXY_SECURITY_*` env (Task #0040). |
| Secure update distribution | Partial | Updates via version-pinned wheel (pip) and Docker image tags; dependency pins + pipeline-published SBOM provide integrity; artefact signing deferred (risk R-003, Low). Details + obligations: `secure-update-policy.md`. |
| Free security updates | Compliant | Apache-2.0; no paid tier; security updates carry no charge. |

## Annex VII — Technical Documentation

| Document | Present | Location |
|----------|---------|----------|
| Cybersecurity risk assessment | Yes | `cra-risk-assessment.md` (Task #0040) |
| Threat model (STRIDE) | Yes | `threat-model.md` (Task #0039) |
| Risk register | Yes | `risk-register.md` (Task #0039) |
| Annex I justification | Yes | `annex1-justification.md` (Task #0040) |
| SBOM (machine-readable) | Yes | `sbom.json` (CycloneDX 1.7) + `sbom-policy.md` |
| CVD policy / security.txt | Yes | `cvd-policy.md` + runtime `/.well-known/security.txt` (Task #0040) |
| Secure update policy | Yes | `secure-update-policy.md` (Task #0040) |
| EU declaration of conformity | Draft | `eu-declaration-of-conformity.md` — sign at market placement |
| Test reports | Yes | Pipeline artefacts + `cybersec-check-report.md`, `trivy-report.md` |

## Art. 14 — Reporting Readiness (applies from 11 September 2026)

| Check | Status |
|-------|--------|
| Single point of contact for vulnerability reports | Yes — info@io-expert.com (`cvd-policy.md`; acknowledgement ≤ 3 business days) |
| Operator disclosure channel | Yes — `/.well-known/security.txt` served from operator-supplied `LLMPROXY_SECURITY_*` fields (Task #0040) |
| ENISA reporting process documented | Yes — runbook below |
| Incident runbook with 24h / 72h deadlines | Yes — runbook below |

### Art. 14 runbook (active exploitation / severe incident)

1. **Awareness** (report, CVE, pipeline signal) → manufacturer confirms awareness (timestamp = clock start).
2. **Within 24 h**: ENISA early warning via the single reporting platform to the CSIRT coordinator of the manufacturer's main EU establishment (Germany → BSI/ENISA platform): product identification, affected Member States (if known), suspicion of active exploitation.
3. **Within 72 h**: vulnerability/incident notification — nature, initial assessment, corrective or mitigating measures available to users.
4. **Fix**: patch per `cvd-policy.md` timeline (Critical/High before next release), regression test (HARD-005), full pipeline green.
5. **Within 14 days of fix availability** (exploited vulnerability): final report — description, CVSS, CVE ID if assigned, affected versions, patch, remediation steps. Severe incidents affecting the development/release pipeline: final report within 1 month.
6. **Users**: release notes + changelog; SBOM regenerated on dependency changes; risk register updated.

## Actions Required (ordered by priority)

| # | Gap | Action | Deadline |
|---|-----|--------|----------|
| 1 | EU declaration of conformity is a draft | Fill manufacturer address; sign before first market placement (Module A self-assessment) | Before market placement |
| 2 | No DAST / pentest | Run an OWASP ZAP baseline scan against a test deployment; consider a pentest before wide public release | Before first public release |
| 3 | Public disclosure process informal | Assign a CVE-request path (CNA) for any security fix that affects released versions; record in changelog | Next security fix |
| 4 | Artefacts unsigned (R-003) | Sign wheel/image (e.g. cosign) or document the accepted risk | Mid-term |
| 5 | No persistent audit log (R-006) | Revisit with multi-operator support | Long-term / on demand |
| 6 | DoS resilience (R-002) | Keep the reverse-proxy recommendation prominent for any non-LAN exposure | Ongoing |

## Key dates

| Obligation | Applies from |
|-----------|-------------|
| Vulnerability and incident reporting (Art. 14) | 11 September 2026 |
| All other obligations (full CRA) | 11 December 2027 |