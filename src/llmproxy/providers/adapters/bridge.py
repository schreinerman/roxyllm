"""Bridge provider adapter (Task #0015).

A bridge provider is a LOCAL OpenAI-compatible server (llama.cpp, vLLM,
LM Studio, oMLX, ...) that a running ``llm-proxy-bridge`` connection
brings into the proxy. Its ``base_url`` is only reachable FROM the bridge
- never from the proxy - so every HTTP call this adapter makes travels
through the ``BridgeTransport`` client that ``create_app`` wires for
bridge providers (the transport relays it over the bridge WebSocket).

The adapter itself is the plain OpenAI-compatible listing (``GET
/v1/models`` returns model ids only); the manual parameter path
(REQ-002) applies unless a richer local endpoint is added later.
"""

from __future__ import annotations

from llmproxy.providers.adapters.openai_compatible import OpenAICompatibleAdapter


class BridgeAdapter(OpenAICompatibleAdapter):
    """Adapter for ``bridge`` providers (local providers via a bridge)."""

    type = "bridge"
