# CRA Risk Assessment - RoxyLLM

> Task #0064 refresh (2026-12-25), per EU CRA Art. 13(3) and BeST `cyber-resilience-act.md` sections 6 and 10. Governance: P-003 (secure by design).
> Task #0079 architecture refresh (2026-12-26) records the listener and network-allowlist controls (ADR-0008).
> Companion documents: `threat-model.md`, `risk-register.md`, `annex1-justification.md`, and `cra-compliance-check.md`.
>
> This is a technical risk-assessment draft, not a legal compliance determination or a release approval.

## 1. Product and intended use

RoxyLLM is a self-hosted reverse proxy in front of heterogeneous LLM providers (oMLX, ollama, mtplx, vmlx, llama.cpp, lm-studio, vLLM, and local providers reached through an outbound WebSocket bridge). Clients authenticate with proxy keys mapped to accounts; the proxy forwards requests with registered provider credentials and exports `openconfig.json` client configurations. Operators configure it through a Web UI, management API, or CLI.

- **Deployment model**: self-hosted, single process with one to three listeners for the WebUI, proxy and bridge surfaces; local Python, Docker Compose configuration, or source. No manufacturer-operated cloud back-end.
- **Listener topology**: surfaces share a listener only when the complete bind host and port pair matches; equal numeric ports on different hosts remain independent. The default bind host is `0.0.0.0`, and a dedicated bridge listener must be reachable and published unless it shares the exact host+port pair with another surface.
- **Network boundary**: optional exact normalized hostname and client-IP allowlists apply to every listener; client IPs are matched against the ASGI client address. Empty lists allow all; rejected HTTP requests return 403 and rejected WebSocket connections close with 4403. Security headers are outside the allowlist middleware and remain on HTTP 403 responses.
- **Bridge placement**: `WS /bridge` is present only on the listener assigned to the bridge surface, either shared with the proxy/WebUI or dedicated. The bridge client still dials out; a dedicated server-side listener does not open an inbound path into the local provider network.
- **Users**: technically skilled operators (B2B/professional) and their API clients.
- **Trust model**: single-tenant; the operator is the trust root (existing risk R-007). Prompts pass through to the chosen provider, and activity fingerprints are derived from request metadata; owner privacy review remains required.

## 2. Scope definition

| Field | Value |
|-------|-------|
| Product | RoxyLLM (distribution name `roxyllm`, wheel `roxyllm-<version>-py3-none-any.whl`, Docker image `llmproxy:<tag>`) |
| Version | **0.3.0 local source and local `v0.3.0` tag**; exact intended release commit is pending Task #0057 |
| Manufacturer | Manuel Schreiner (io-expert), info@io-expert.com |
| Market | EU market placement as open source (Apache-2.0); CRA is conservatively treated as applicable for this draft |
| Product class | Default (unlisted in Annex III), subject to owner/legal confirmation |
| Conformity assessment | Module A (self-assessment), subject to owner/legal confirmation |
| Support period | **5 years** from first market placement (CRA minimum); no market-placement date is asserted here |

## 3. Fresh local evidence

| Evidence | Source tree | Local `v0.3.0` tag | Limit |
|----------|-------------|--------------------|-------|
| pytest | 406 passed, 1 existing warning | 401 passed, 1 existing warning | Local tests only |
| Ruff | All checks passed | All checks passed | Lint only |
| pip-audit 2.10.1 | No known vulnerabilities found | No known vulnerabilities found | No hash-verification claim |
| Semgrep 1.189.0 | 207 rules on 44 files, 0 findings | 207 rules on 44 files, 0 findings | Tracked files only |
| Trivy 0.77.0 reference SBOM | 0 vulnerabilities in the Trivy-generated 6-component SBOM scan | 0 vulnerabilities in the corresponding tag SBOM scan | Not a full container or hosted-pipeline scan |
| Trivy filesystem/config | 27 filesystem successes and 20 config successes; 0 failures | Same result | No DAST, image build, or secret-scan claim beyond the JSON reports |
| pip-audit SBOM | 51 components, CycloneDX 1.4 | 49 components, CycloneDX 1.4 | Trivy reports have no `Results`; not clean-scan proof |

Raw evidence: `/workspace/project/agent-memory/tasks/logs/0064/`.

## 4. Risk summary

The CVSS-scored register originally contained R-001 through R-010. Task #0099 adds R-011 for compromise of an account master token (ADR-0011). The current distribution is:

| Severity | Count | IDs |
|----------|------:|-----|
| Critical | 0 | - |
| High | 0 | - |
| Medium | 5 | R-002, R-004, R-006, R-009, R-011 |
| Low | 5 | R-001, R-003, R-005, R-007, R-010 |

Seven additional static-review observations, S-001 through S-007, are recorded in `risk-register.md` and `/workspace/project/agent-memory/tasks/logs/0064/static-review.md`. They are **unscored and not exploit-verified** and require owner triage. They are not included in the distribution above.

The Task #0079 architecture refresh does not re-score the existing register; the listener and deployment review is recorded in `risk-register.md`. Task #0099 records the new master-token trust boundary and R-011 mitigations without changing the earlier evidence or claiming hosted verification.

No new exploit-verified Critical or High finding was established by this local scan set. That statement is not a release approval: exact-release scope, hosted pipelines, DAST/pentest, compose builds, artifact signing, and the unsigned DoC remain open.

## 5. Annex I mapping

Requirement-by-requirement status and evidence are in `annex1-justification.md`. The current assessment uses **Local evidence**, **Partial**, **Accepted gap**, and **Open** rather than claiming blanket compliance. In particular:

- SBOM coverage and validation remain partial because the Trivy reference SBOM and pip-audit inventory serve different purposes and Trivy reports no `Results` for the pip-audit-generated SBOMs.
- Documentation routes were an attack-surface gap in the Task #0064 baseline. Task #0066 disables `/openapi.json`, `/docs`, `/docs/oauth2-redirect`, and `/redoc` in both app factories; the earlier gap is closed, while the other risks and release checks remain open.
- Task #0079 adds configurable listener placement and optional network allowlists. These controls limit exposure, but the `0.0.0.0` default and empty allow-all lists require deployment review; a dedicated bridge listener must be published unless shared. This refresh does not assign a new CVSS score or make a legal compliance determination.
- DAST/pentest, hosted pipeline verification, compose builds, artifact signing, and the DoC remain open.
- Existing accepted risks for rate limiting and persistent audit logging remain documented; this run did not newly accept them.
- Task #0099 adds the account master-token registration boundary. R-011 records the residual compromise risk; the management API remains operator-token-only and the new proxy operation is master-only and account-bound.

## 6. Vulnerability handling process

1. **Intake**: `cvd-policy.md` defines the product contact. Deployments may expose an operator contact through `/.well-known/security.txt`; public deployment configuration was not verified.
2. **Triage**: reproduce in an authorized environment before assigning a CVSS v3.1 score. Static-review candidates remain unscored until triage.
3. **Fix**: use test-first changes and rerun the relevant local and hosted verification. No fix was implemented in Task #0064.
4. **Disclose**: update release notes and the risk register; follow the Art. 14 runbook when applicable.
5. **SBOM**: regenerate and validate the appropriate SBOM representation on every dependency change; do not treat an empty Trivy result for a pip-audit-generated SBOM as a clean scan.

## 7. Review triggers

Re-assess on: architecture or listener/allowlist configuration change, new credential class, exposure beyond the LAN, multi-operator support, monetisation, a new CVE affecting a pinned dependency, completion of Task #0057 release-scope decisions, or owner triage of S-001 through S-007. For Task #0079, confirm that every dedicated listener is intentionally reachable/published and that allowlist defaults match the deployment trust boundary.
