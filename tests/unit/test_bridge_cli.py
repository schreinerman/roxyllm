"""Unit tests for the bridge CLI provider key (Task #0033).

Proves that ``roxyllm bridge`` can authenticate at a LOCAL LLM provider
that requires an API key:

- ``--provider-key KEY`` / ``--provider-key-env VAR`` are accepted
  (mutually exclusive, both optional);
- ``BridgeClient._handle_request`` (the real relay path) sends
  ``Authorization: Bearer <key>`` when a key is configured - and NO
  Authorization header when it is not;
- the provider key is never written to the logs, not even on the error
  path (HARD-003);
- ``resolve_provider_key`` rejects empty values with messages that never
  contain the key, and ``main`` exits 1 for an unset/empty env var.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging

import httpx
import pytest

from roxyllm.bridge.cli import (
    BridgeClient,
    BridgeTokenError,
    build_parser,
    main,
    resolve_provider_key,
)

PROVIDER_KEY = "local-provider-secret-key-0123456789"


# --- Parser -----------------------------------------------------------------------------------


def _base_argv() -> list[str]:
    return ["-u", "http://proxy.example", "-t", "bridge-token", "-p", "http://127.0.0.1:8000"]


def test_parser_accepts_provider_key_and_env_var() -> None:
    args = build_parser().parse_args(_base_argv() + ["--provider-key", PROVIDER_KEY])
    assert args.provider_key == PROVIDER_KEY
    assert args.provider_key_env is None

    args = build_parser().parse_args(_base_argv() + ["--provider-key-env", "MY_KEY"])
    assert args.provider_key is None
    assert args.provider_key_env == "MY_KEY"


def test_provider_key_is_optional() -> None:
    args = build_parser().parse_args(_base_argv())
    assert args.provider_key is None
    assert args.provider_key_env is None


def test_provider_key_flags_are_mutually_exclusive() -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args(
            _base_argv() + ["--provider-key", PROVIDER_KEY, "--provider-key-env", "MY_KEY"]
        )


# --- Relay path: the Authorization header on the real request -----------------------------------


class _RecordingTransport(httpx.AsyncBaseTransport):
    """Captures the outgoing request and answers 200."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(200, json={"data": [{"id": "local-model"}]})


class _FakeWebSocket:
    """Collects the frames the client sends."""

    def __init__(self) -> None:
        self.frames: list[str] = []

    async def send(self, data: str) -> None:
        self.frames.append(data)


def _client(provider_key: str = "", transport: _RecordingTransport | None = None) -> BridgeClient:
    client = BridgeClient(
        proxy_url="http://proxy.example",
        token="bridge-token",
        provider_url="http://127.0.0.1:8000",
        provider_key=provider_key,
    )
    if transport is not None:
        client._http = httpx.AsyncClient(transport=transport)  # noqa: SLF001 - test double
    return client


async def _relay(client: BridgeClient, *, method: str = "GET", body: bytes | None = None) -> dict:
    """Drive one real ``_handle_request`` relay against a recording transport."""
    ws = _FakeWebSocket()
    message = {"type": "request", "request_id": "r-1", "method": method, "path": "/v1/models"}
    if body is not None:
        message["body"] = base64.b64encode(body).decode("ascii")
    await client._handle_request(ws, message)  # noqa: SLF001 - testing the relay path itself
    return json.loads(ws.frames[0])


def test_relay_sends_bearer_provider_key() -> None:
    transport = _RecordingTransport()
    client = _client(provider_key=PROVIDER_KEY, transport=transport)
    frame = asyncio.run(_relay(client))
    assert frame["type"] == "response"
    assert frame["status"] == 200
    assert len(transport.requests) == 1
    assert transport.requests[0].headers["authorization"] == f"Bearer {PROVIDER_KEY}"


def test_relay_sends_bearer_provider_key_on_post_too() -> None:
    transport = _RecordingTransport()
    client = _client(provider_key=PROVIDER_KEY, transport=transport)
    body = json.dumps({"model": "local-model"}).encode()
    frame = asyncio.run(_relay(client, method="POST", body=body))
    assert frame["status"] == 200
    request = transport.requests[0]
    assert request.headers["authorization"] == f"Bearer {PROVIDER_KEY}"
    assert request.headers["content-type"] == "application/json"


def test_relay_without_key_sends_no_authorization() -> None:
    transport = _RecordingTransport()
    client = _client(provider_key="", transport=transport)
    asyncio.run(_relay(client))
    assert "authorization" not in transport.requests[0].headers


def test_provider_key_is_never_logged(caplog: pytest.LogCaptureFixture) -> None:
    class _FailingTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("boom")

    client = _client(provider_key=PROVIDER_KEY)
    client._http = httpx.AsyncClient(transport=_FailingTransport())  # noqa: SLF001
    with caplog.at_level(logging.DEBUG, logger="roxyllm.bridge"):
        frame = asyncio.run(_relay(client))
    # The error frame carries the exception TYPE only (HARD-003) ...
    assert frame["type"] == "error"
    assert PROVIDER_KEY not in caplog.text
    assert PROVIDER_KEY not in json.dumps(frame)


# --- resolve_provider_key / main -----------------------------------------------------------------


def test_resolve_provider_key_variants() -> None:
    assert resolve_provider_key(None, None) == ""  # not configured
    assert resolve_provider_key("  abc ", None) == "abc"  # argv value stripped
    assert resolve_provider_key(None, "") == ""  # empty flag value: no lookup


def test_resolve_provider_key_reads_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MY_LOCAL_KEY", "env-key-value")
    assert resolve_provider_key(None, "MY_LOCAL_KEY") == "env-key-value"


def test_resolve_provider_key_rejects_empty_values() -> None:
    with pytest.raises(BridgeTokenError, match="empty"):
        resolve_provider_key("   ", None)
    # The error messages never contain key material (HARD-003).
    with pytest.raises(BridgeTokenError) as exc_info:
        resolve_provider_key(None, "DEFINITELY_UNSET_VAR_0033")
    assert "unset or empty" in str(exc_info.value)
    assert PROVIDER_KEY not in str(exc_info.value)


def test_main_exits_1_when_provider_key_env_is_empty(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    monkeypatch.delenv("EMPTY_PROVIDER_KEY", raising=False)
    exit_code = main(
        _base_argv() + ["--provider-key-env", "EMPTY_PROVIDER_KEY"]
    )
    assert exit_code == 1
    captured = capsys.readouterr()
    assert "EMPTY_PROVIDER_KEY" in captured.err
    assert "bridge" in captured.err.lower() or "provider key" in captured.err.lower()
