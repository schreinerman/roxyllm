# RoxyLLM Market Comparison

Research date: 2026-12-26
Task: #0090
Scope: RoxyLLM 0.3.3 compared with representative LLM gateway and aggregation products.

## Purpose and method

This is a point-in-time market positioning document, not an exhaustive market survey or a hands-on benchmark. It compares product categories and documented capabilities rather than claiming direct feature parity. RoxyLLM facts come from the local 0.3.3 source audit; third-party facts come from official product documentation and official repository license files.

Evidence labels used below:

- **Documented**: supported by the cited official source or the local RoxyLLM source audit.
- **Edition-dependent**: the capability exists, but its open-source, hosted, or enterprise scope is not fully established by the reviewed evidence.
- **Unverified**: the reviewed evidence is insufficient; this does not mean the capability is absent.

## Market overview

| Product | Category and deployment | License or edition evidence | Documented position |
|---|---|---|---|
| **RoxyLLM 0.3.3** | Self-hosted, account-scoped provider proxy; Python wheel and Docker; outbound provider bridge; Web UI and management API. [R1] | Apache-2.0. [R1] | A focused control plane for registered providers, with local JSON storage, proxy keys, account-scoped model access, `openconfig.json` export, and persistent prompt/generated-token counters. It is not a hosted model aggregator or a standalone observability platform. [R1] |
| **LiteLLM** | Self-hosted AI gateway plus Python SDK; Docker, Helm, and Terraform deployment options; Enterprise license on the same gateway image. [L1, L3] | The repository license is MIT outside `litellm/enterprise/`; enterprise modules have separate terms. [L5] | A broad gateway with 100+ providers, virtual keys, budgets, rate limits, spend tracking, load balancing, fallbacks, retries, guardrails, logging, and an Admin UI. Enterprise adds SSO, SCIM, audit logs, delegated administration, secret managers, multi-region deployment, and support. [L1, L3] |
| **OpenRouter** | Hosted model aggregation API; the reviewed documentation does not document a self-hosted gateway. [O1] | No open-source license claim is made here. | A hosted unified API for hundreds of models, with streaming, automatic model fallbacks, organization/key guardrails, budgets, model and provider allowlists, privacy controls, and regional routing options. [O1, O2, O3] |
| **Portkey** | Open-source self-hosted gateway plus hosted Dev/Pro plans and Enterprise private or hybrid deployment options. [P1, P3] | The gateway repository is MIT licensed; the exact open-source versus paid feature split is edition-dependent. [P2, P3] | Routing, retries, fallbacks, load balancing, conditional routing, guardrails, key management, and observability, with hosted and enterprise options. Exact feature scope must be checked per edition. [P1, P3] |
| **Kong AI Gateway 2.x** | AI gateway with on-prem, Konnect, and fully hosted deployment options. [K1] | The reviewed landing page does not establish a simple open-source license claim. | A broader API and AI governance layer with routing, load balancing, streaming, access control, cost and rate controls, prompt/PII guardrails, observability, and MCP/A2A support. [K1] |
| **Helicone** | Hosted AI Gateway plus a self-hostable observability platform; these are separate deployment claims. [H1, H2] | The Helicone project is documented as Apache-2.0; the reviewed documentation does not prove that the AI Gateway itself is self-hostable. [H3] | Unified provider access, intelligent routing, automatic fallbacks, and unified observability. The self-hosted Docker guide explicitly says Jawn no longer proxies LLM traffic and directs users to run the AI Gateway alongside it. [H1, H2] |

## Detailed RoxyLLM versus LiteLLM comparison

The rows below describe documented capabilities, not a claim that every LiteLLM feature is available in every edition.

| Criterion | RoxyLLM 0.3.3 | LiteLLM | Comparison |
|---|---|---|---|
| Product scope | A focused reverse proxy for registered providers and accounts. [R1] | A self-hosted AI gateway and SDK for 100+ providers, MCP tools, and A2A agents. [L1] | LiteLLM is a broader gateway; RoxyLLM is a narrower provider-control plane. |
| Deployment and storage | Python wheel and Docker; local JSON stores for configuration, secrets, and usage. [R1] | Docker, Helm, and Terraform; PostgreSQL is used for the full database-backed setup. [L2, L3] | RoxyLLM avoids a database; LiteLLM's full management features have database and operational requirements. |
| License and enterprise layer | Apache-2.0. [R1] | MIT outside `litellm/enterprise/`; Enterprise adds separately licensed capabilities. [L3, L5] | Both have open-source cores, but LiteLLM has an explicit commercial enterprise layer. |
| Client API and response mode | OpenAI-compatible chat forwarding is buffered; no streaming/SSE implementation was found in the audited forwarding path. [R1] | The proxy supports streaming and asynchronous streaming. [L4] | Streaming is a documented LiteLLM capability that RoxyLLM does not currently implement. |
| Provider and model access | Seven named provider adapters plus the bridge provider; model discovery, aliases, and account-scoped selections. [R1] | A broad provider catalog, plus MCP and A2A access through the gateway. [L1] | RoxyLLM is oriented toward the operator's own heterogeneous providers; LiteLLM targets a much broader catalog and agent protocols. |
| Authentication and accounts | Proxy keys are stored as hashes, mapped to accounts, and restricted to selected providers/models; a separate management token protects the management surface. [R1] | Master-key authentication and database-backed virtual keys with model access, budgets, and rate limits. Virtual keys require a database. [L2] | The key and account models are different; LiteLLM's virtual-key controls depend on its database setup. |
| Credential isolation | Registered provider credentials are resolved server-side; the client's proxy key is not forwarded upstream. [R1] | Virtual keys and provider-key management are documented. [L1, L2] | RoxyLLM explicitly implements its credential boundary; no claim of identical LiteLLM semantics is made from the reviewed pages. |
| Reliability controls | One resolved provider receives one chat request; no provider-level fallback, retry, or load-balancing implementation was found. Bridge reconnect is a separate mechanism. [R1] | Load balancing, fallbacks, and retries are documented gateway capabilities. [L1] | LiteLLM documents reliability controls that RoxyLLM does not currently provide. |
| Cost controls and usage telemetry | Persistent prompt-processing and generated-token counters are implemented. Billing, quotas, and rate limiting are approved mission non-goals. [R1] | Spend tracking, budgets, and rate limits are documented; budgets require a database. [L1, L2] | Token counters are telemetry, not quotas or billing. LiteLLM documents stronger cost controls. |
| Guardrails and privacy filtering | No prompt/response PII detection, content moderation, or guardrail pipeline was found. Credential redaction is not content filtering. [R1] | The open-source framework includes custom guardrails and Presidio; several built-in callback integrations require Enterprise. [L3] | RoxyLLM does not currently provide content/PII guardrails; LiteLLM's exact guardrail scope is edition-dependent. |
| Observability | In-memory client/model activity and persistent token counters are exposed through status. No Prometheus, OpenTelemetry, tracing instrumentation, or dedicated audit log was found. [R1] | Logs and metrics can be sent to Langfuse, Datadog, OpenTelemetry, Prometheus, and other tools; Enterprise adds audit logs and team logging. [L1, L3] | RoxyLLM has basic activity and usage telemetry, not a complete observability stack. |
| Management and client configuration | Web UI, management API, CLI, and authenticated `openconfig.json` download with account-scoped models and the client's own proxy key. [R1] | Admin UI for models, virtual keys, spend, and logs. [L1] | RoxyLLM's `openconfig.json` workflow is a differentiator; no equivalent LiteLLM workflow is claimed from the reviewed sources. |
| Local provider bridge | Outbound WebSocket bridge, with WebSocket Secure for HTTPS proxy URLs, bridge tokens, and automatic rotation. [R1] | The reviewed LiteLLM pages do not establish an equivalent bridge. [L1, L2] | This is a RoxyLLM differentiator, not a claim that LiteLLM lacks such a mechanism. |
| Enterprise operations | Listener, host, and client-IP allowlists and other local security controls are implemented. [R1] | Enterprise documents SSO, SCIM, audit logs, delegated admin roles, secret managers, multi-region deployment, and support service-level agreements. [L3] | LiteLLM explicitly packages advanced enterprise administration and support; RoxyLLM's approved scope is smaller. |

## Market position and selection guidance

RoxyLLM occupies a focused self-hosted niche: it provides account-scoped access to registered providers without requiring a database, exports ready-to-use client configurations, and can bridge local providers through an outbound connection. It does not claim to be a hosted aggregation service, a full enterprise AI gateway, or a complete observability platform.

- Choose **RoxyLLM** when the priority is a small self-hosted proxy for your own providers, account/model scoping, local JSON storage, `openconfig.json`, and an outbound local-provider bridge.
- Choose **LiteLLM** when you need streaming, broader provider access, reliability controls, budgets/rate limits, guardrails, external observability integrations, or the documented enterprise administration layer. Budget for the database and operational requirements.
- Choose **OpenRouter** when a hosted aggregation API, cloud-managed guardrails, and regional options fit the data-residency and operating model.
- Choose **Portkey** when you want open-source routing and guardrails with hosted or enterprise options; verify the exact feature edition before purchase or deployment.
- Choose **Kong AI Gateway** when an existing Kong environment and its broader API/AI governance model are the priority; evaluate the deployment and licensing terms separately.
- Choose **Helicone** when observability is the primary requirement; verify the AI Gateway deployment model separately from self-hosting the observability platform.

## Evidence limitations

- This research is based on documentation and source inspection, not independent performance, security, pricing, or compliance testing.
- Product categories differ. A missing row in this table is not proof that a product lacks a capability.
- Portkey's rendered feature-comparison table loses checkmark information in the reviewed text, so exact open-source versus paid feature scope remains edition-dependent.
- Kong's reviewed landing page does not establish a simple open-source license claim.
- Helicone's reviewed documentation proves self-hosting of the observability platform, not self-hosting of its AI Gateway.
- RoxyLLM's approved mission excludes billing, quotas, rate limiting, inference, and model hosting. These are scope decisions, not defects in the proxy.

## Sources

All web sources were accessed on 2026-12-26.

### RoxyLLM local evidence

- [R1] `project/pyproject.toml`, `project/README.md`, `project/src/roxyllm/proxy/forwarding.py`, `project/src/roxyllm/proxy/server.py`, `project/src/roxyllm/proxy/activity.py`, `project/src/roxyllm/proxy/status.py`, `project/src/roxyllm/storage/usage.py`, and the Task #0087/#0089 source audit.

### LiteLLM

- [L1] [LiteLLM AI Gateway](https://docs.litellm.ai/docs/simple_proxy.md)
- [L2] [LiteLLM Docker quickstart and no-database limitations](https://docs.litellm.ai/docs/proxy/docker_quick_start.md)
- [L3] [LiteLLM Enterprise](https://docs.litellm.ai/docs/enterprise.md)
- [L4] [LiteLLM streaming and async documentation](https://docs.litellm.ai/docs/completion/stream.md)
- [L5] [LiteLLM repository license](https://raw.githubusercontent.com/BerriAI/litellm/main/LICENSE)

### OpenRouter

- [O1] [OpenRouter quickstart](https://openrouter.ai/docs/quickstart.md)
- [O2] [OpenRouter model fallbacks](https://openrouter.ai/docs/guides/routing/model-fallbacks.md)
- [O3] [OpenRouter guardrails](https://openrouter.ai/docs/guides/features/guardrails.md)

### Portkey

- [P1] [Portkey gateway README](https://raw.githubusercontent.com/portkey-ai/gateway/main/README.md)
- [P2] [Portkey gateway license](https://raw.githubusercontent.com/portkey-ai/gateway/main/LICENSE)
- [P3] [Portkey feature comparison](https://docs.portkey.ai/docs/product/product-feature-comparison.md)

### Kong

- [K1] [Kong AI Gateway](https://docs.konghq.com/gateway/latest/ai-gateway/)

### Helicone

- [H1] [Helicone AI Gateway overview](https://docs.helicone.ai/gateway/overview.md)
- [H2] [Helicone self-hosted Docker guide](https://docs.helicone.ai/getting-started/self-host/docker.md)
- [H3] [Helicone open-source and license documentation](https://docs.helicone.ai/references/open-source.md)

## Abbreviations

| Abbreviation | Expansion |
|---|---|
| A2A | Agent-to-Agent |
| API | Application Programming Interface |
| CLI | Command-Line Interface |
| HTTPS | HyperText Transfer Protocol Secure |
| IP | Internet Protocol |
| JSON | JavaScript Object Notation |
| LLM | Large Language Model |
| MCP | Model Context Protocol |
| MIT | Massachusetts Institute of Technology (MIT License) |
| PII | Personally Identifiable Information |
| SCIM | System for Cross-domain Identity Management |
| SDK | Software Development Kit |
| SSE | Server-Sent Events |
| SSO | Single Sign-On |
| UI | User Interface |
