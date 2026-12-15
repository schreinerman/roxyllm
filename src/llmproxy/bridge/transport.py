"""httpx transport that relays provider requests through a bridge (Task #0015).

A bridge provider's ``base_url`` points at the LOCAL provider, which is
only reachable from the bridge's machine - never from the proxy. This
transport makes that transparent to the whole existing stack: the
adapters (model discovery) and the forwarder keep making plain httpx
calls; the transport relays them over the live bridge WebSocket
connection instead of a network socket.

Threading model: the transport runs in a worker thread (FastAPI sync
routes / ``run_in_threadpool``); the bridge connection lives in the
server's event loop. The relay coroutine is therefore handed to the
server loop with ``asyncio.run_coroutine_threadsafe``.

Security design (HARD-001, HARD-003):

- The relay carries only what the proxy itself constructs (model list and
  chat completion requests). No client header or proxy key ever travels
  through a bridge - the client key authenticates at the proxy only.
- Bridge-side error details and response bodies never enter exception
  messages: a failed relay raises ``BridgeUnavailable`` (an
  ``httpx.ConnectError`` subclass) or ``httpx.ReadTimeout`` with fixed
  messages, so nothing leaks through error paths.
"""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from typing import Any, Callable

import httpx

from llmproxy.bridge.registry import (
    RELAY_TIMEOUT,
    BridgeConnection,
    BridgeRelayError,
    BridgeTimeout,
)


class BridgeUnavailable(httpx.ConnectError):
    """The bridge connection is gone (offline, revoked, or replaced).

    An ``httpx.ConnectError`` subclass: the forwarder maps it to 503
    ("bridge offline"), the discovery path maps it through
    ``request_json`` to a ``ProviderHTTPError`` (502). The message is
    fixed - it never contains response bodies or token material.
    """


class BridgeTransport(httpx.BaseTransport):
    """Relays httpx requests through a live bridge connection."""

    def __init__(
        self,
        *,
        get_connection: Callable[[], BridgeConnection | None],
        is_token_active: Callable[[str], bool],
        timeout: float = RELAY_TIMEOUT,
    ) -> None:
        self._get_connection = get_connection
        self._is_token_active = is_token_active
        self._timeout = timeout

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        """Relay one provider request; runs in a worker thread."""
        connection = self._get_connection()
        if connection is None:
            raise BridgeUnavailable("the bridge for this provider is offline")
        if not self._is_token_active(connection.token_id):
            # The token was revoked (e.g. through the CLI, which cannot
            # reach the in-memory registry): the tunnel stays but stops
            # serving - revocation takes effect on the next request.
            raise BridgeUnavailable("the bridge token for this provider is revoked")
        body = bytes(request.content) if request.content else None
        path = request.url.path
        if request.url.query:
            # httpx exposes the query as bytes (newer httpx releases);
            # decode it so the frame carries a plain string.
            query = request.url.query
            if isinstance(query, bytes):
                query = query.decode("utf-8")
            path = f"{path}?{query}"
        try:
            result = asyncio_run_coroutine(
                connection.request(request.method, path, body, timeout=self._timeout),
                connection.loop,
                self._timeout,
            )
        except BridgeTimeout as exc:
            raise httpx.ReadTimeout(str(exc)) from exc
        except BridgeRelayError as exc:
            raise BridgeUnavailable(str(exc)) from exc
        return httpx.Response(
            result.status_code,
            content=result.body,
            headers={"content-type": result.content_type},
        )


def asyncio_run_coroutine(
    coro: Coroutine[Any, Any, Any],
    loop: asyncio.AbstractEventLoop,
    timeout: float,
) -> Any:
    """Run a coroutine on ``loop`` from this (worker) thread and wait.

    Isolated in a function so the threading handoff has one home; the
    wait budget is the relay timeout plus a small grace period for the
    loop handoff itself.
    """
    future = asyncio.run_coroutine_threadsafe(coro, loop)
    try:
        return future.result(timeout=timeout + 5.0)
    except TimeoutError:
        future.cancel()
        raise BridgeTimeout("bridge relay timed out") from None


def make_bridge_client(
    *,
    get_connection: Callable[[], BridgeConnection | None],
    is_token_active: Callable[[str], bool],
    timeout: float = RELAY_TIMEOUT,
) -> httpx.Client:
    """Build an httpx client whose traffic is relayed through a bridge.

    Used for bridge providers in the forwarder and the discovery service
    (``create_app`` wires the callables to the live registry and the token
    store). Same timeout/redirect posture as ``make_client``.
    """
    return httpx.Client(
        transport=BridgeTransport(
            get_connection=get_connection,
            is_token_active=is_token_active,
            timeout=timeout,
        ),
        timeout=timeout,
        follow_redirects=False,
    )
