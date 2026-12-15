"""Provider bridge (Task #0015): local LLM providers behind NAT/firewall.

The bridge brings a LOCAL LLM provider into the proxy:

- ``BridgeService`` manages the bridge tokens (hash-only storage,
  one-time delivery - same security class as proxy keys) and the bound
  ``bridge`` provider records.
- ``BridgeRegistry`` / ``BridgeConnection`` hold the live WebSocket
  connections and correlate relayed requests.
- ``BridgeTransport`` relays httpx calls through a live connection, so
  adapters and the forwarder work with bridge providers unchanged.
- ``build_bridge_router`` (in ``llmproxy.bridge.server``) serves the
  ``WS /bridge`` endpoint; ``llmproxy.bridge.cli`` is the
  ``llm-proxy-bridge`` CLI the operator runs next to the local provider.

The server and CLI modules are imported lazily by their users; this
package init stays free of FastAPI/websockets imports.
"""

from llmproxy.bridge.registry import (
    CLOSE_TIMEOUT,
    RELAY_TIMEOUT,
    BridgeConnection,
    BridgeRegistry,
    BridgeRelayError,
    BridgeResponse,
    BridgeTimeout,
)
from llmproxy.bridge.service import (
    BRIDGE_PROVIDER_TYPE,
    BRIDGE_TOKEN_BYTES,
    BridgeError,
    BridgeService,
    bridge_provider_id,
    generate_bridge_token,
)
from llmproxy.bridge.transport import (
    BridgeTransport,
    BridgeUnavailable,
    make_bridge_client,
)

__all__ = [
    "BRIDGE_PROVIDER_TYPE",
    "BRIDGE_TOKEN_BYTES",
    "CLOSE_TIMEOUT",
    "RELAY_TIMEOUT",
    "BridgeConnection",
    "BridgeError",
    "BridgeRegistry",
    "BridgeRelayError",
    "BridgeResponse",
    "BridgeService",
    "BridgeTimeout",
    "BridgeTransport",
    "BridgeUnavailable",
    "bridge_provider_id",
    "generate_bridge_token",
    "make_bridge_client",
]
