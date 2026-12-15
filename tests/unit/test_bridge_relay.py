"""Unit tests for the bridge relay path (Task #0015).

Proves the threading/relay design without a real socket:

- ``BridgeConnection.request`` sends a request frame and resolves it from
  a ``response``/``error`` frame (correlation over ``request_id``);
- ``BridgeTransport`` (running in a worker thread, like the real proxy)
  relays httpx calls onto the connection's event loop via
  ``asyncio.run_coroutine_threadsafe``;
- offline bridge, revoked token, bridge-side errors and timeouts map to
  ``BridgeUnavailable`` (an ``httpx.ConnectError`` subclass) or
  ``httpx.ReadTimeout`` with FIXED messages - never frame content
  (HARD-003);
- the registry replaces/detaches connections and tears a connection down
  on revocation (``disconnect``).
"""

from __future__ import annotations

import asyncio
import base64
import json
import threading
import time
from collections.abc import Callable

import httpx
import pytest

from llmproxy.bridge.registry import (
    BridgeConnection,
    BridgeRegistry,
    BridgeRelayError,
)
from llmproxy.bridge.transport import (
    BridgeTransport,
    BridgeUnavailable,
    make_bridge_client,
)

LOCAL_URL = "http://local-provider.example"
ANSWER_BODY = b'{"data":[{"id":"local-model"}]}'


# --- Test scaffolding: an event loop in its own thread (the server side) ----------------


@pytest.fixture()
def server_loop():
    """A dedicated event loop in a daemon thread - the bridge's 'server'."""
    loop = asyncio.new_event_loop()
    started = threading.Event()

    def _run() -> None:
        asyncio.set_event_loop(loop)
        started.set()
        loop.run_forever()

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    assert started.wait(timeout=5)
    yield loop
    loop.call_soon_threadsafe(loop.stop)
    thread.join(timeout=5)
    loop.close()


def _connection(
    server_loop: asyncio.AbstractEventLoop,
    responder: Callable[[BridgeConnection, dict], None] | None = None,
    *,
    token_id: str = "tok-1",
    provider_id: str = "bridge-tok-1",
    close_log: list[bool] | None = None,
) -> tuple[BridgeConnection, list[dict]]:
    """Build a connection whose ``send`` optionally triggers a responder.

    The responder runs INSIDE ``send`` (already on the server loop thread),
    which mirrors the wire: the frame goes out, the bridge answers.
    """
    frames: list[dict] = []
    holder: dict[str, BridgeConnection] = {}

    async def send(frame: dict) -> None:
        frames.append(frame)
        if responder is not None:
            responder(holder["connection"], frame)

    async def close() -> None:
        if close_log is not None:
            close_log.append(True)

    connection = BridgeConnection(
        token_id=token_id,
        provider_id=provider_id,
        provider_url=LOCAL_URL,
        loop=server_loop,
        send=send,
        close=close,
    )
    holder["connection"] = connection
    return connection, frames


def _ok_responder(connection: BridgeConnection, frame: dict) -> None:
    connection.handle_message(
        {
            "type": "response",
            "request_id": frame["request_id"],
            "status": 200,
            "content_type": "application/json",
            "body": base64.b64encode(ANSWER_BODY).decode("ascii"),
        }
    )


def _error_responder(connection: BridgeConnection, frame: dict) -> None:
    connection.handle_message(
        {"type": "error", "request_id": frame["request_id"], "detail": "ProviderConnectError"}
    )


def _client(
    connection: BridgeConnection | None, *, active: bool = True, timeout: float = 5.0
) -> httpx.Client:
    transport = BridgeTransport(
        get_connection=lambda: connection,
        is_token_active=lambda _token_id: active,
        timeout=timeout,
    )
    return httpx.Client(transport=transport, timeout=timeout)


# --- Relay round trips --------------------------------------------------------------------


def test_bridge_unavailable_is_a_connect_error_subclass() -> None:
    assert issubclass(BridgeUnavailable, httpx.ConnectError)


def test_relay_round_trip_returns_provider_response(server_loop: asyncio.AbstractEventLoop) -> None:
    connection, frames = _connection(server_loop, _ok_responder)
    with _client(connection) as client:
        response = client.get(f"{LOCAL_URL}/v1/models")
    assert response.status_code == 200
    assert response.json() == {"data": [{"id": "local-model"}]}
    frame = frames[0]
    assert frame["type"] == "request"
    assert frame["method"] == "GET"
    assert frame["path"] == "/v1/models"
    assert "body" not in frame  # GET without a body sends no body field


def test_relay_carries_method_path_and_body(server_loop: asyncio.AbstractEventLoop) -> None:
    connection, frames = _connection(server_loop, _ok_responder)
    payload = {"model": "local-model", "messages": [{"role": "user", "content": "hi"}]}
    with _client(connection) as client:
        response = client.post(f"{LOCAL_URL}/v1/chat/completions?x=1", json=payload)
    assert response.status_code == 200
    frame = frames[0]
    assert frame["method"] == "POST"
    assert frame["path"] == "/v1/chat/completions?x=1"  # query string preserved
    assert json.loads(base64.b64decode(frame["body"])) == payload


def test_bridge_error_frame_raises_unavailable_with_fixed_message(
    server_loop: asyncio.AbstractEventLoop,
) -> None:
    connection, _ = _connection(server_loop, _error_responder)
    with _client(connection) as client, pytest.raises(BridgeUnavailable) as exc_info:
        client.get(f"{LOCAL_URL}/v1/models")
    # Fixed message - the bridge-side detail never leaks (HARD-003).
    assert str(exc_info.value) == "the bridge reported a relay error"


def test_offline_bridge_raises_unavailable(server_loop: asyncio.AbstractEventLoop) -> None:
    with _client(None) as client, pytest.raises(BridgeUnavailable, match="offline"):
        client.get(f"{LOCAL_URL}/v1/models")


def test_revoked_token_raises_unavailable(server_loop: asyncio.AbstractEventLoop) -> None:
    connection, _ = _connection(server_loop, _ok_responder)
    with _client(connection, active=False) as client, pytest.raises(
        BridgeUnavailable, match="revoked"
    ):
        client.get(f"{LOCAL_URL}/v1/models")


def test_relay_timeout_raises_read_timeout(server_loop: asyncio.AbstractEventLoop) -> None:
    # No responder: the bridge never answers.
    connection, _ = _connection(server_loop, None)
    with _client(connection, timeout=0.2) as client, pytest.raises(httpx.ReadTimeout):
        client.get(f"{LOCAL_URL}/v1/models")


def test_make_bridge_client_wires_the_transport(server_loop: asyncio.AbstractEventLoop) -> None:
    connection, frames = _connection(server_loop, _ok_responder)
    client = make_bridge_client(
        get_connection=lambda: connection, is_token_active=lambda _token_id: True
    )
    try:
        # Functional proof: the client relays through the live connection.
        response = client.get(f"{LOCAL_URL}/v1/models")
        assert response.status_code == 200
        assert frames[0]["path"] == "/v1/models"
    finally:
        client.close()


# --- Connection failure handling -----------------------------------------------------------


def test_fail_all_rejects_pending_requests(server_loop: asyncio.AbstractEventLoop) -> None:
    connection, frames = _connection(server_loop, None)  # no responder: stays pending
    pending = asyncio.run_coroutine_threadsafe(
        connection.request("GET", "/v1/models"), server_loop
    )
    deadline = time.monotonic() + 5
    while not frames and time.monotonic() < deadline:
        time.sleep(0.01)
    assert frames, "the request frame was never sent"
    # The connection dies (thread-safe handoff onto the server loop).
    server_loop.call_soon_threadsafe(
        connection.fail_all, BridgeRelayError("the bridge connection was closed")
    )
    with pytest.raises(BridgeRelayError):
        pending.result(timeout=5)


# --- Registry --------------------------------------------------------------------------------


def test_registry_attach_detach_and_lookup(server_loop: asyncio.AbstractEventLoop) -> None:
    registry = BridgeRegistry()
    first, _ = _connection(server_loop, token_id="tok-1")
    second, _ = _connection(server_loop, token_id="tok-1")
    other, _ = _connection(server_loop, token_id="tok-2", provider_id="bridge-tok-2")

    assert registry.attach(first) is None  # no previous connection
    assert registry.attach(second) is first  # a reconnect REPLACES the old one
    assert registry.attach(other) is None
    assert registry.get_for_token("tok-1") is second
    assert registry.get_for_provider("bridge-tok-1") is second
    assert registry.get_for_provider("bridge-tok-2") is other
    assert registry.get_for_provider("bridge-ghost") is None

    assert registry.detach(first) is False  # already replaced
    assert registry.detach(second) is True
    assert registry.get_for_token("tok-1") is None


def test_registry_list_connections_is_oldest_first(server_loop: asyncio.AbstractEventLoop) -> None:
    registry = BridgeRegistry()
    first, _ = _connection(server_loop, token_id="t1")
    time.sleep(0.01)  # connected_at has microsecond resolution
    second, _ = _connection(server_loop, token_id="t2")
    registry.attach(second)
    registry.attach(first)
    assert [item.token_id for item in registry.list_connections()] == ["t1", "t2"]


def test_registry_disconnect_tears_down_the_connection(
    server_loop: asyncio.AbstractEventLoop,
) -> None:
    registry = BridgeRegistry()
    close_log: list[bool] = []
    connection, _ = _connection(server_loop, token_id="tok-9", close_log=close_log)
    registry.attach(connection)

    assert registry.disconnect("tok-9") is connection
    # The close ran on the server loop before disconnect returned.
    assert close_log == [True]
    assert registry.get_for_token("tok-9") is None
    assert registry.disconnect("tok-9") is None  # unknown token: no-op


def test_close_soon_closes_from_inside_the_loop(server_loop: asyncio.AbstractEventLoop) -> None:
    close_log: list[bool] = []
    connection, _ = _connection(server_loop, close_log=close_log)

    async def trigger() -> None:
        connection.close_soon()
        await asyncio.sleep(0.05)  # let the scheduled close task run

    asyncio.run_coroutine_threadsafe(trigger(), server_loop).result(timeout=5)
    assert close_log == [True]
