# RoxyLLM Marketing Overview - Connections and Bridge

![RoxyLLM marketing overview: local machines, the internet with the RoxyLLM Docker stack, access keys by team group and role, and the five connection flows](roxyllm-marketing-overview.png)

**One endpoint. Every LLM. Your keys stay yours.**

RoxyLLM is the control plane in front of your LLM landscape. This overview
shows how the pieces connect - and why your provider credentials never leave
the server while clients see only the proxy keys explicitly issued to them.

Graphic source: [roxyllm-marketing-overview.svg](roxyllm-marketing-overview.svg)
(scalable vector; the PNG above is rendered from it).

## The five connections

1. **Same-stack service.** Another system on the internet, running in the
   same Docker Compose stack as RoxyLLM, calls the LLM endpoint
   `http://roxyllm:8000/v1` directly over the private Docker network -
   no public hop, no extra credential.
2. **Encrypted access from local machines.** A local machine connects to
   RoxyLLM through the internet, encrypted with TLS (HTTPS), and
   authenticates with its own RoxyLLM access key - never with a provider
   credential.
3. **OpenAI-compatible endpoints.** opencode, IDEs, agents and scripts
   download `openconfig.json` (proxy URL, own key, reachable models) and
   then call the OpenAI-compatible `/v1` API through RoxyLLM.
4. **Bridge - local LLM providers join the fleet.** `roxyllm bridge` runs
   locally and dials OUT to RoxyLLM over an encrypted WebSocket (`wss://`) -
   the bridge machine needs no inbound port or router changes. A dedicated
   server-side bridge listener must still be reachable or published unless it
   shares an existing listener; the local provider key never leaves the machine.
5. **New access keys by team group and role.** RoxyLLM adds an access key
   per team group and role; each key maps to an account with a curated
   provider/model selection. Empty selection reaches nothing - secure by
   default.

## Why this matters

- **One door, governed.** Humans, agents and services share one
  OpenAI-compatible endpoint; every request is authenticated and attributable
  to a single key.
- **Credential isolation by design.** Provider credentials stay server-side
  (or on the bridge machine); client keys never reach providers, and
  provider keys never reach clients.
- **Zero-friction onboarding.** One authenticated download
  (`openconfig.json`) configures a client completely - URL, key, models,
  parameters.
- **Private machines stay private.** The outbound bridge brings laptops and
  home labs into the fleet without opening an inbound port on the bridge
  machine; a dedicated proxy-side bridge listener still needs reachability or
  publication unless it shares an existing listener.
- **Access as a team sport.** Keys are issued per team group and role, with
  a curated model selection per account - and revoked in seconds.

## See also

- [Project README](../../README.md) - value proposition and quickstarts
- [User Guide](../user/UserGuide.md) - concepts, Web UI, CLI walkthrough
- [Getting Started: bridge](../getting-started/bridge.md) - onboarding a local provider
- [Architecture](../../agent-memory/ARCHITECTURE.md) - technical detail (confidential agent memory)