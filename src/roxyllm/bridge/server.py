"""Bridge WebSocket endpoint (Task #0015).

``WS /bridge`` is the outbound channel a running ``roxyllm bridge`` CLI
connects to. The bridge dials OUT to the proxy (no inbound port needed -
the local provider sits behind NAT/firewall); the channel is encrypted in
transit whenever the proxy URL is https (``wss://``). A WebSocket upgrade
is not an HTTP operation, so this endpoint cannot appear in the OpenAPI
contract - the protocol is documented here (the contract's ``info``
description points to this module).

Wire protocol (JSON frames, UTF-8; bodies base64-encoded):

1. Bridge -> proxy: ``{"type": "hello", "token": "<bridge token>",
   "provider_url": "https://127.0.0.1:8000/", "name": "<optional>"}``
   - must arrive within ``HELLO_TIMEOUT`` seconds or the proxy closes the
     connection (4400).
2. Proxy validates the token (constant-time hash compare). On success:
   - the bound provider record ``bridge-<token_id>`` is created or
     updated (type "bridge", base_url = ``provider_url``);
   - Proxy -> bridge: ``{"type": "hello_ok", "provider_id": "<id>"}``.
   On failure the proxy closes with 4401 (bad/revoked token) or 4400 (bad
   hello). The 4401 detail never reveals whether the token exists - no
   oracle. Frame content is never logged (the hello carries the token;
   HARD-003).
3. Relay loop: the proxy sends
   ``{"type": "request", "request_id": "...", "method": "...",
   "path": "...", "body": "<base64>"}``; the bridge forwards the request
   to its local provider and answers
   ``{"type": "response", "request_id": "...", "status": 200,
   "content_type": "...", "body": "<base64>"}`` - or
   ``{"type": "error", "request_id": "...", "detail": "..."}`` when the
   local provider could not be reached.
4. Rotation: on the authenticated connection the bridge may send
   ``{"type": "rotate_token", "token": "<new token>"}``. The proxy replaces
   only that token's hash and answers ``{"type": "token_rotated"}``; invalid
   requests answer ``{"type": "rotation_error"}`` without frame content. The
   token id, provider id and scanned models stay unchanged.
5. Disconnect: pending requests fail; the connection is removed from the
   registry. A reconnecting bridge with the same token REPLACES the old
   connection.

Security design (HARD-002, HARD-003, STD-001):

- The bridge token is a dedicated credential class (like proxy keys and
  the management token): it authenticates the BRIDGE only - it never
  authenticates clients on ``/v1/*`` or operators on ``/api/v1/*``.
- Only the SHA-256 hash is stored; the plaintext token is delivered once
  at creation and never logged, listed, or included in errors.
- The proxy only ever sends the requests it constructs itself (model
  list, chat completions); the bridge only ever talks to the local URL
  it declared - the proxy gains no path into the local network.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from roxyllm.bridge.registry import BridgeConnection, BridgeRegistry, BridgeRelayError
from roxyllm.bridge.service import BridgeError, BridgeService

logger = logging.getLogger(__name__)

#: Seconds to wait for the hello frame after the connection is accepted.
HELLO_TIMEOUT = 10.0

#: WebSocket close codes (application range 4400-4499).
CLOSE_BAD_REQUEST = 4400
CLOSE_UNAUTHORIZED = 4401
CLOSE_INTERNAL = 1011


def build_bridge_router(
    *,
    bridge_service: BridgeService,
    bridge_registry: BridgeRegistry,
    hello_timeout: float = HELLO_TIMEOUT,
) -> APIRouter:
    """Build the router with the ``WS /bridge`` endpoint (Task #0015)."""
    router = APIRouter()

    @router.websocket("/bridge")
    async def bridge_endpoint(websocket: WebSocket) -> None:
        await websocket.accept()
        connection: BridgeConnection | None = None
        try:
            try:
                raw_hello = await asyncio.wait_for(websocket.receive_text(), timeout=hello_timeout)
            except (TimeoutError, WebSocketDisconnect):
                await websocket.close(code=CLOSE_BAD_REQUEST)
                return
            hello = _parse_hello(raw_hello)
            if hello is None:
                # Malformed hello: never echo or log the frame content.
                await websocket.close(code=CLOSE_BAD_REQUEST)
                return
            record = bridge_service.authenticate(hello["token"])
            if record is None:
                await websocket.close(code=CLOSE_UNAUTHORIZED)
                return
            name = hello["name"] or record.label or f"bridge {record.token_id[:8]}"
            try:
                provider = bridge_service.upsert_bridge_provider(
                    token_id=record.token_id,
                    name=name,
                    provider_url=hello["provider_url"],
                )
            except ValueError:
                # Invalid provider URL (pydantic boundary check).
                await websocket.close(code=CLOSE_BAD_REQUEST)
                return

            async def send_frame(frame: dict[str, Any]) -> None:
                await websocket.send_json(frame)

            async def close_connection() -> None:
                await websocket.close()

            loop = asyncio.get_running_loop()
            connection = BridgeConnection(
                token_id=record.token_id,
                provider_id=provider.id,
                provider_url=provider.base_url,
                loop=loop,
                send=send_frame,
                close=close_connection,
            )
            previous = bridge_registry.attach(connection)
            if previous is not None:
                # A reconnecting bridge replaces its old connection.
                previous.fail_all(BridgeRelayError("the bridge connection was replaced"))
                previous.close_soon()
            await websocket.send_json({"type": "hello_ok", "provider_id": provider.id})
            while True:
                raw = await websocket.receive_text()
                try:
                    message = json.loads(raw)
                except ValueError:
                    continue  # ignore malformed frames; never log content
                if isinstance(message, dict):
                    if message.get("type") == "rotate_token":
                        new_token = message.get("token")
                        if not isinstance(new_token, str) or not new_token.strip():
                            await websocket.send_json({"type": "rotation_error"})
                            continue
                        try:
                            record, _ = bridge_service.rotate_token(
                                record.token_id, plaintext=new_token.strip()
                            )
                        except BridgeError:
                            # Never echo the frame or a storage error containing
                            # credential material (HARD-003).
                            await websocket.send_json({"type": "rotation_error"})
                            continue
                        await websocket.send_json({"type": "token_rotated"})
                        continue
                    connection.handle_message(message)
        except WebSocketDisconnect:
            pass
        except Exception as exc:
            # Never log frame content (the hello carries the token): the
            # exception TYPE is enough for operators (HARD-003).
            logger.warning("bridge connection error: %s", type(exc).__name__)
            try:
                await websocket.close(code=CLOSE_INTERNAL)
            except Exception:
                pass
        finally:
            if connection is not None:
                bridge_registry.detach(connection)
                connection.fail_all(BridgeRelayError("the bridge connection was closed"))

    return router


def _parse_hello(raw: str) -> dict[str, str] | None:
    """Validate the hello frame at the system boundary (STD-001).

    Returns the normalized ``{token, provider_url, name}`` fields or None
    when the frame is not a well-formed hello. The frame content is never
    logged or echoed (it carries the plaintext token; HARD-003).
    """
    try:
        hello = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(hello, dict):
        return None
    token = hello.get("token")
    provider_url = hello.get("provider_url")
    if not isinstance(token, str) or not token.strip():
        return None
    if not isinstance(provider_url, str) or not provider_url.strip():
        return None
    name = hello.get("name")
    return {
        "token": token.strip(),
        "provider_url": provider_url.strip(),
        "name": name.strip() if isinstance(name, str) else "",
    }
