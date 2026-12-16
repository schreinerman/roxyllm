# CRA Risk Assessment — RoxyLLM

> Task #0040 (2026-12-16), per EU CRA Art. 13(3) and BeST
> `cyber-resilience-act.md` §6/§10 (Annex VII section 3). Governance:
> P-003 (secure by design). Keep current throughout the support period —
> re-run on every architecture change (P-003 step 5) and at least
> annually.
>
> Companion documents: `threat-model.md` (STRIDE), `risk-register.md`
> (CVSS entries), `annex1-justification.md` (requirement-by-requirement
> evidence), `cra-compliance-check.md` (the compliance report).

## 1. Product and intended use

RoxyLLM is a self-hosted reverse proxy in front of heterogeneous LLM
providers (oMLX, ollama, mtplx, vmlx, llama.cpp, lm-studio, vLLM, plus
local providers reached through an outbound WebSocket bridge). Clients
authenticate with proxy keys mapped to accounts; the proxy forwards
requests with the registered provider credentials and exports ready-to-use
`openconfig.json` client configurations. Operators configure it through a
Web UI / management API / CLI.

- **Deployment model**: self-hosted, single process, optionally two ports
  (proxy surface + web interface); local Python (wheel), Docker Compose
  stack, or from source. No cloud back-end operated by the manufacturer.
- **Users**: technically skilled operators (B2B/professional) and their
  API clients.
- **Trust model**: single-tenant; the operator is the trust root
  (risk R-007). No end-user personal data is processed by the product
  itself (prompts pass through to the chosen provider).

## 2. Scope definition

| Field | Value |
|---|---|
| Product | RoxyLLM (distribution name `roxyllm`, wheel `roxyllm-<version>-py3-none-any.whl`, Docker image `llmproxy:<tag>`) |
| Version | 0.2.x (see `roxyllm.__version__` / wheel name) |
| Manufacturer | Manuel Schreiner (io-expert), info@io-expert.com |
| Market | EU market placement as open source (Apache-2.0); CRA treated as applicable (conservative — see `cra-compliance-check.md` scope section) |
| Product class | Default (unlisted in Annex III) |
| Conformity assessment | Module A (self-assessment) |
| Support period | **5 years** from first market placement (CRA minimum, BeST §5). Expected lifetime of a self-hosted internal tool ≥ 5 years; security updates remain available for at least the support period (see `secure-update-policy.md`). |

## 3. Risk summary

Full entries with CVSS v3.1 scores: `risk-register.md`.

| Severity | Count | IDs |
|----------|------:|-----|
| Critical | 0 | — |
| High | 0 | — |
| Medium | 4 | R-002 (DoS, accepted), R-004 (XSS/sessionStorage, mitigated), R-006 (no persistent audit log, accepted), R-009 (provider credential echo, mitigated) |
| Low | 5 | R-001, R-003, R-005, R-007, R-010 |

No Critical/High risk is open; nothing blocks Module A self-assessment.
The pipeline SCA gate (trivy/pip-audit, fail on high+) is the automatic
re-assessment trigger for dependency CVEs.

## 4. Annex I mapping

Requirement-by-requirement status with evidence: `annex1-justification.md`.
Summary: 14 of 16 Annex I points compliant; 2 partial with documented
justification (automatic update capability — operator-driven updates for
a self-hosted server product; public disclosure — informal until the CVE
path is assigned, action #3 in `cra-compliance-check.md`); DoS resilience
and persistent audit logging are accepted, documented limitations
(MISSION non-goals / YAGNI), with operator mitigations.

## 5. Vulnerability handling process

1. **Intake**: `cvd-policy.md` (info@io-expert.com) for the product;
   deployments expose the operator's own contact via
   `/.well-known/security.txt` (`LLMPROXY_SECURITY_*` environment,
   Task #0040).
2. **Triage**: reproduce, CVSS v3.1 score, entry in `risk-register.md`.
3. **Fix**: test-first (HARD-005), full pipeline (secrets, SAST, SCA,
   tests) green; Critical/High fixed before the next release.
4. **Disclose**: release notes + changelog; Art. 14 reporting per the
   runbook in `cra-compliance-check.md` (24 h / 72 h / 14 d).
5. **SBOM**: regenerate `sbom.json` on every dependency change
   (`sbom-policy.md`).

## 6. Review triggers

Re-assess on: architecture change, new credential class, exposure beyond
the LAN, multi-operator support, monetisation of the product (loses the
FOSS exemption), or any new CVE affecting a pinned dependency.