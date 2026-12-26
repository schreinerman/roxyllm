<p align="center">
  <img src="../logo/icon.png" alt="RoxyLLM" width="100">
</p>

# RoxyLLM Documentation (English)

| Document | Audience | Content |
|---|---|---|
| [Marketing: overview diagram](marketing/overview.md) | Stakeholders / website | One-page graphic: the five connection flows (same-stack service, encrypted local access, OpenAI-compatible clients, outbound bridge, access keys by team group and role) |
| [Marketing: market comparison](marketing/market-comparison.md) | Stakeholders / product owners | Sourced comparison of RoxyLLM with LiteLLM, OpenRouter, Portkey, Kong AI Gateway, and Helicone, including a detailed LiteLLM matrix (Task #0090) |
| [Getting Started: proxy server, local (Python)](getting-started/proxy-server-local.md) | Operator | Install from source or wheel, register a provider, create account + key, serve, smoke-test |
| [Getting Started: proxy server, Docker](getting-started/proxy-server-docker.md) | Operator | Compose stack: `.env`, build/start, verify, operate, backup, troubleshoot |
| [Getting Started: bridge](getting-started/bridge.md) | Operator | Onboard a local LLM provider behind NAT/firewall via the outbound bridge |
| [User Guide](user/UserGuide.md) | Operator + client users | Concepts, Web UI, CLI walkthrough, client endpoints, opencode integration |
| [Operations Manual](operations/OperationsManual.md) | Operator | Installation, configuration, operation, monitoring, backup, security, troubleshooting (English counterpart of `operations/Betriebshandbuch.md`, German) |
| [Security: check report](security/cybersec-check-report.md) | Operator / auditor | OWASP Top 10 + security-by-default check, executed scans, actions (Task #0039) |
| [Security: threat model](security/threat-model.md) | Operator / auditor | STRIDE analysis over the trust boundaries of the current architecture |
| [Security: risk register](security/risk-register.md) | Operator / auditor | CVSS-scored risks with treatment and review triggers |
| [Security: CVD policy](security/cvd-policy.md) | Researcher | Coordinated vulnerability disclosure: reporting, safe harbor, timelines; security.txt configuration for deployments |
| [Security: SBOM](security/sbom.json) | Auditor | CycloneDX software bill of materials (trivy; regenerate on dependency changes) |
| [CRA: compliance check](security/cra-compliance-check.md) | Manufacturer / auditor | EU CRA (Reg. (EU) 2024/2847) self-assessment: scope, class, Annex I/II status, Art. 14 runbook, actions (Task #0040) |
| [CRA: risk assessment](security/cra-risk-assessment.md) | Manufacturer / auditor | Product risk assessment per CRA Art. 13(3): scope, support period, risk summary (Task #0040) |
| [CRA: Annex I justification](security/annex1-justification.md) | Manufacturer / auditor | Requirement-by-requirement Annex I evidence and justifications (Task #0040) |
| [CRA: SBOM policy](security/sbom-policy.md) | Manufacturer / auditor | SBOM generation, currency, scanning and provision (Task #0040) |
| [CRA: secure update policy](security/secure-update-policy.md) | Operator | Update channels, integrity, rollback, support period (Task #0040) |
| [CRA: EU declaration of conformity](security/eu-declaration-of-conformity.md) | Manufacturer | DoC draft per Art. 19 — sign at market placement (Task #0040) |

Project overview and architecture: `project/agent-memory/OVERVIEW.md` and
`project/agent-memory/ARCHITECTURE.md` (confidential agent memory - not part
of the deliverable). API contract: `project/openapi/roxyllm.yaml`.
