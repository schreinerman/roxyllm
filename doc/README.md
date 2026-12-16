<p align="center">
  <img src="../logo/roxyllm-logo.svg" alt="RoxyLLM" width="100">
</p>

# RoxyLLM Documentation (English)

| Document | Audience | Content |
|---|---|---|
| [Getting Started: proxy server, local (Python)](getting-started/proxy-server-local.md) | Operator | Install from source or wheel, register a provider, create account + key, serve, smoke-test |
| [Getting Started: proxy server, Docker](getting-started/proxy-server-docker.md) | Operator | Compose stack: `.env`, build/start, verify, operate, backup, troubleshoot |
| [Getting Started: bridge](getting-started/bridge.md) | Operator | Onboard a local LLM provider behind NAT/firewall via the outbound bridge |
| [User Guide](user/UserGuide.md) | Operator + client users | Concepts, Web UI, CLI walkthrough, client endpoints, opencode integration |
| [Operations Manual](operations/OperationsManual.md) | Operator | Installation, configuration, operation, monitoring, backup, security, troubleshooting (English counterpart of `operations/Betriebshandbuch.md`, German) |

Project overview and architecture: `project/agent-memory/OVERVIEW.md` and
`project/agent-memory/ARCHITECTURE.md` (confidential agent memory - not part
of the deliverable). API contract: `project/openapi/roxyllm.yaml`.
