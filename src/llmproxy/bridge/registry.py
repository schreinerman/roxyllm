"""In-memory registry of live bridge connections (Task #0015).

A bridge connection is the outbound WebSocket session between the proxy
and a running ``llm-proxy-bridge`` CLI. Connections are inherently
ephemeral: they live only while the bridge runs and is connected, so they
are held in memory here - the provider RECORDS they create are persistent
(``ConfigStore``, via ``BridgeService.upsert_bridge_provider``).

Relay model:

- The WebSocket handler (``llmproxy/bridge/server.py``) owns the receive
  loop and calls ``handle_message`` for every frame the bridge sends.
- Relay callers (the httpx transport of ``llmproxy/bridge/transport.py``,
  running in a worker thread) call ``request``; the request/response
  correlation runs over ``request_id`` futures. Because the caller lives
  in another thread, ``request`` is scheduled onto the connection's event
  loop with ``asyncio.run_coroutine_threadsafe`` by the transport.
- Sends are serialized with a per-connection lock: starlette WebSockets
  must not be written to by concurrent tasks.

Security design (HARD-003): error and timeout messages never contain frame
content, response bodies, or token material.
"""

from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Awaitable, Callable
from uuid import uuid4

#: Timeout for one relayed provider request. Mirrors
#: ``llmproxy.proxy.forwarding.FORWARD_TIMEOUT`` (LLM answers can be slow);
#: defined here to keep the bridge package free of proxy imports.
RELAY_TIMEOUT = 120.0

#: Timeout for the best-effort close handoff in ``BridgeConnection.request_close``.
CLOSE_TIMEOUT = 5.0


class BridgeRelayError(Exception):
    """Relaying a request through a bridge failed.

    Raised for bridge-side errors, lost connections and revocations. The
    message never contains frame content or response bodies (HARD-003).
    """


class BridgeTimeout(BridgeRelayError):
    """The bridge did not answer a relayed request in time."""


@dataclass(frozen=True)
class BridgeResponse:
    """One provider response relayed back through a bridge connection."""

    status_code: int
    body: bytes
    content_type: str


class BridgeConnection:
    """One live bridge WebSocket connection (server side).

    ``send`` and ``close`` are the handler's primitives (they wrap the
    WebSocket); everything else in this class is loop/thread-agnostic so
    the relay can be unit-tested without a real socket.
    """

    def __init__(
        self,
        *,
        token_id: str,
        provider_id: str,
        provider_url: str,
        loop: asyncio.AbstractEventLoop,
        send: Callable[[dict], Awaitable[None]],
        close: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self.token_id = token_id
        self.provider_id = provider_id
        self.provider_url = provider_url
        self.connected_at = datetime.now(timezone.utc)
        self._send = send
        self._close = close
        self._loop = loop
        self._send_lock = asyncio.Lock()
        self._pending: dict[str, asyncio.Future] = {}

    @property
    def loop(self) -> asyncio.AbstractEventLoop:
        """The event loop this connection lives in (for the thread handoff)."""
        return self._loop

    async def request(
        self,
        method: str,
        path: str,
        body: bytes | None = None,
        *,
        timeout: float = RELAY_TIMEOUT,
    ) -> BridgeResponse:
        """Relay one provider request and wait for the bridge's answer.

        The body travels base64-encoded (the relay is transport-agnostic
        about the payload). Raises ``BridgeTimeout`` when the bridge does
        not answer in time and ``BridgeRelayError`` when the connection is
        lost or the bridge reports an error.
        """
        request_id = uuid4().hex
        future: asyncio.Future = self._loop.create_future()
        self._pending[request_id] = future
        frame: dict = {
            "type": "request",
            "request_id": request_id,
            "method": method,
            "path": path,
        }
        if body is not None:
            frame["body"] = base64.b64encode(body).decode("ascii")
        try:
            async with self._send_lock:
                await self._send(frame)
            return await asyncio.wait_for(future, timeout)
        except TimeoutError:
            raise BridgeTimeout(f"bridge relay timed out after {timeout:g}s") from None
        finally:
            self._pending.pop(request_id, None)

    def handle_message(self, message: dict) -> bool:
        """Dispatch one frame received from the bridge.

        ``response`` frames resolve the matching pending request; ``error``
        frames reject it. Returns True when the frame was consumed (never
        echo frame content back - it may carry provider data).
        """
        message_type = message.get("type")
        request_id = message.get("request_id")
        if message_type not in ("response", "error") or not isinstance(request_id, str):
            return False
        future = self._pending.get(request_id)
        if future is None or future.done():
            return False
        if message_type == "response":
            try:
                status_code = int(message.get("status", 502))
                body = base64.b64decode(message.get("body", ""))
            except (TypeError, ValueError):
                future.set_exception(BridgeRelayError("the bridge sent a malformed response"))
                return True
            future.set_result(
                BridgeResponse(
                    status_code=status_code,
                    body=body,
                    content_type=str(message.get("content_type", "application/json")),
                )
            )
        else:
            future.set_exception(BridgeRelayError("the bridge reported a relay error"))
        return True

    def fail_all(self, exc: BaseException) -> None:
        """Reject every pending request (connection lost, revoked, replaced)."""
        for future in self._pending.values():
            if not future.done():
                future.set_exception(exc)
        self._pending.clear()

    def request_close(self) -> None:
        """Ask the server loop to close this connection (best effort).

        Must be called from OUTSIDE the event loop (the management surface
        runs sync routes in a worker thread). A closed loop means the
        connection is already dead - the call then silently does nothing.
        Use ``close_soon`` from INSIDE the loop.
        """
        if self._close is None:
            return

        async def _locked_close() -> None:
            async with self._send_lock:
                await self._close()

        try:
            asyncio.run_coroutine_threadsafe(_locked_close(), self._loop).result(
                timeout=CLOSE_TIMEOUT
            )
        except Exception:
            # The loop is gone or the close failed: the connection is dead
            # either way. Never let cleanup errors mask the revocation.
            pass

    def close_soon(self) -> None:
        """Schedule the close on this connection's own loop (non-blocking).

        For calls from INSIDE the loop (a reconnecting bridge replaces its
        old connection in the WebSocket handler); ``request_close`` would
        deadlock there.
        """
        if self._close is None:
            return

        async def _locked_close() -> None:
            async with self._send_lock:
                await self._close()

        try:
            self._loop.create_task(_locked_close())
        except RuntimeError:
            pass  # loop closed - the connection is dead anyway


class BridgeRegistry:
    """Live bridge connections, keyed by token id (in memory).

    One token has at most one live connection: a reconnecting bridge
    REPLACES its previous connection (the old one is detached and its
    pending requests fail). ``fail_all``/``detach`` keep the registry
    consistent when a connection drops.
    """

    def __init__(self) -> None:
        self._by_token: dict[str, BridgeConnection] = {}

    def attach(self, connection: BridgeConnection) -> BridgeConnection | None:
        """Register a live connection; returns the replaced one (or None).

        The caller is responsible for closing the replaced connection
        (``request_close``) - the registry only manages the mapping.
        """
        previous = self._by_token.get(connection.token_id)
        self._by_token[connection.token_id] = connection
        return previous

    def detach(self, connection: BridgeConnection) -> bool:
        """Remove a connection if it is still the current one for its token."""
        current = self._by_token.get(connection.token_id)
        if current is connection:
            del self._by_token[connection.token_id]
            return True
        return False

    def get_for_token(self, token_id: str) -> BridgeConnection | None:
        return self._by_token.get(token_id)

    def get_for_provider(self, provider_id: str) -> BridgeConnection | None:
        return next(
            (connection for connection in self._by_token.values()
             if connection.provider_id == provider_id),
            None,
        )

    def list_connections(self) -> list[BridgeConnection]:
        """All live connections, oldest first (deterministic order)."""
        return sorted(self._by_token.values(), key=lambda item: item.connected_at)

    def disconnect(self, token_id: str) -> BridgeConnection | None:
        """Tear down the connection of a token (revocation): detach, fail
        the pending requests and ask the server loop to close the socket.
        """
        connection = self._by_token.pop(token_id, None)
        if connection is not None:
            connection.fail_all(BridgeRelayError("the bridge connection was closed"))
            connection.request_close()
        return connection
