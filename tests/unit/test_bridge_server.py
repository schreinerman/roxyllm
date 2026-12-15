"""Unit tests for the bridge WebSocket endpoint ``WS /bridge`` (Task #0015).

Runs the real app with ``TestClient`` and its in-process WebSocket support
and proves the wire protocol of ``llmproxy/bridge/server.py``:

- a valid hello registers the bound provider record and acks ``hello_ok``;
- bad/revoked tokens close with 4401 WITHOUT revealing whether the token
  exists (no oracle); malformed hellos and invalid provider URLs close with
  4400; a missing hello closes after the hello timeout;
- a reconnecting bridge replaces its connection and updates the provider
  record IN PLACE (scanned models survive);
- the plaintext token is never logged (HARD-003);
- a bridge token authenticates the bridge ONLY - it is rejected on the
  management and client surfaces (credential-class separation).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from llmproxy.bridge.service import BRIDGE_PROVIDER_TYPE, BridgeService, bridge_provider_id
from llmproxy.proxy.server import create_app
from llmproxy.storage.models import ModelInfo
from llmproxy.storage.store import ConfigStore, SecretsStore

MGMT_TOKEN = "management-token-bridge-server-0123"
LOCAL_URL = "https://127.0.0.1:8000/"


@pytest.fixture()
def environment(tmp_path: Path) -> SimpleNamespace:
    config = ConfigStore(directory=tmp_path)
    secrets = SecretsStore(directory=tmp_path)
    app = create_app(config=config, secrets=secrets, management_token=MGMT_TOKEN)
    return SimpleNamespace(
        client=TestClient(app), app=app, config=config, service=BridgeService(config)
    )


def _hello(token: str, provider_url: str = LOCAL_URL, name: str = "") -> str:
    return json.dumps(
        {"type": "hello", "token": token, "provider_url": provider_url, "name": name}
    )


# --- Happy path: hello registers the provider and acks --------------------------------


def test_hello_registers_provider_and_acks(environment: SimpleNamespace) -> None:
    record, token = environment.service.create_token(label="laptop")
    with environment.client.websocket_connect("/bridge") as ws:
        ws.send_text(_hello(token, name="Local Laptop"))
        ack = ws.receive_json()
    assert ack["type"] == "hello_ok"
    assert ack["provider_id"] == bridge_provider_id(record.token_id)

    provider = environment.config.get_provider(ack["provider_id"])
    assert provider is not None
    assert provider.type == BRIDGE_PROVIDER_TYPE
    # The Provider model normalizes the URL (no trailing slash).
    assert provider.base_url == LOCAL_URL.rstrip("/")
    assert provider.name == "Local Laptop"

    # The label is the fallback when the hello carries no name.
    record2, token2 = environment.service.create_token(label="phone")
    with environment.client.websocket_connect("/bridge") as ws:
        ws.send_text(_hello(token2))
        ack2 = ws.receive_json()
    assert ack2["type"] == "hello_ok"
    provider2 = environment.config.get_provider(bridge_provider_id(record2.token_id))
    assert provider2.name == "phone"


# --- Rejections: 4401 (token) and 4400 (bad hello / timeout) ---------------------------


def test_invalid_token_closes_with_4401_and_no_provider(environment: SimpleNamespace) -> None:
    environment.service.create_token()  # a valid token exists - this one is not it
    with environment.client.websocket_connect("/bridge") as ws:
        ws.send_text(_hello("wrong-bridge-token", name="X"))
        with pytest.raises(WebSocketDisconnect) as exc_info:
            ws.receive_json()
    assert exc_info.value.code == 4401
    # No provider record was created for the rejected connection.
    assert environment.config.list_providers() == []


def test_revoked_token_closes_with_4401(environment: SimpleNamespace) -> None:
    record, token = environment.service.create_token()
    environment.service.revoke_token(record.token_id)
    with environment.client.websocket_connect("/bridge") as ws:
        ws.send_text(_hello(token))
        with pytest.raises(WebSocketDisconnect) as exc_info:
            ws.receive_json()
    assert exc_info.value.code == 4401


@pytest.mark.parametrize(
    "frame_kind",
    [
        pytest.param("not-json", id="not-json"),
        pytest.param("json-list", id="json-list"),
        pytest.param("missing-fields", id="missing-fields"),
        pytest.param("empty-token", id="empty-token"),
        pytest.param("empty-provider-url", id="empty-provider-url"),
        pytest.param("invalid-provider-url", id="invalid-provider-url"),
    ],
)
def test_malformed_hello_closes_with_4400(environment: SimpleNamespace, frame_kind: str) -> None:
    # The invalid-provider-url case needs a VALID token: only then does the
    # hello reach the provider-record step, where the URL is rejected.
    record, token = environment.service.create_token()
    frames = {
        "not-json": "this is not json",
        "json-list": json.dumps(["not", "a", "dict"]),
        "missing-fields": json.dumps({"type": "hello"}),
        "empty-token": _hello(""),
        "empty-provider-url": _hello("x", provider_url=""),
        "invalid-provider-url": _hello(token, provider_url="ftp://127.0.0.1"),
    }
    with environment.client.websocket_connect("/bridge") as ws:
        ws.send_text(frames[frame_kind])
        with pytest.raises(WebSocketDisconnect) as exc_info:
            ws.receive_json()
    assert exc_info.value.code == 4400
    # No provider was registered (the ftp URL never made it into a record).
    assert environment.config.list_providers() == []


def test_missing_hello_closes_after_hello_timeout(tmp_path: Path) -> None:
    config = ConfigStore(directory=tmp_path)
    secrets = SecretsStore(directory=tmp_path)
    app = create_app(
        config=config, secrets=secrets, bridge_hello_timeout=0.1
    )
    with TestClient(app).websocket_connect("/bridge") as ws:
        # The bridge never sends its hello frame.
        with pytest.raises(WebSocketDisconnect) as exc_info:
            ws.receive_json()
    assert exc_info.value.code == 4400


# --- Reconnect: the provider record is updated in place --------------------------------


def test_reconnect_updates_provider_in_place_and_keeps_models(
    environment: SimpleNamespace,
) -> None:
    record, token = environment.service.create_token()
    provider_id = bridge_provider_id(record.token_id)

    with environment.client.websocket_connect("/bridge") as ws:
        ws.send_text(_hello(token, name="First"))
        ws.receive_json()
    provider = environment.config.get_provider(provider_id)
    assert provider.name == "First"
    created_at = provider.created_at

    # An operator scans models while the bridge is offline ...
    environment.config.upsert_model(ModelInfo(provider_id=provider_id, model_id="local-model"))

    # ... then the bridge reconnects with a new name/URL.
    with environment.client.websocket_connect("/bridge") as ws:
        ws.send_text(_hello(token, provider_url="http://127.0.0.1:9000", name="Second"))
        ack = ws.receive_json()
    assert ack["provider_id"] == provider_id

    updated = environment.config.get_provider(provider_id)
    assert updated.name == "Second"
    assert updated.base_url == "http://127.0.0.1:9000"
    assert updated.created_at == created_at
    # The scanned model survived the reconnect (in-place update).
    assert [m.model_id for m in environment.config.list_models(provider_id)] == ["local-model"]


# --- Credential-class separation and log hygiene ---------------------------------------


def test_close_code_detection_covers_websockets_api_shapes() -> None:
    """The CLI must read the close code across websockets API generations.

    websockets >= 14 exposes the received Close frame as ``rcvd``; legacy
    releases used ``rcvd_close`` (object or tuple). Regression guard for
    the unauthorized-exit path of ``llm-proxy-bridge``.
    """
    from types import SimpleNamespace

    from llmproxy.bridge.cli import _close_code

    class Exc(Exception):
        def __init__(self, **attrs: object) -> None:
            super().__init__()
            for key, value in attrs.items():
                setattr(self, key, value)

    assert _close_code(Exc(rcvd=SimpleNamespace(code=4401))) == 4401
    assert _close_code(Exc(rcvd_close=SimpleNamespace(code=4400))) == 4400
    assert _close_code(Exc(rcvd_close=(4401, "gone"))) == 4401
    # ``rcvd`` wins when both shapes are present.
    both = Exc(rcvd=SimpleNamespace(code=4401), rcvd_close=SimpleNamespace(code=4400))
    assert _close_code(both) == 4401
    assert _close_code(ValueError("no close info")) is None


def test_bridge_token_is_not_valid_for_http_apis(environment: SimpleNamespace) -> None:
    _, token = environment.service.create_token()
    headers = {"Authorization": f"Bearer {token}"}
    # Client surface.
    assert environment.client.get("/v1/models", headers=headers).status_code == 401
    assert (
        environment.client.post(
            "/v1/chat/completions", headers=headers, json={"model": "x/y"}
        ).status_code
        == 401
    )
    # Management surface.
    assert environment.client.get("/api/v1/providers", headers=headers).status_code == 401
    assert environment.client.get("/api/v1/bridges", headers=headers).status_code == 401


def test_plaintext_token_is_never_logged(
    environment: SimpleNamespace, caplog: pytest.LogCaptureFixture
) -> None:
    record, token = environment.service.create_token(label="laptop")
    caplog.set_level(logging.DEBUG)
    with environment.client.websocket_connect("/bridge") as ws:
        ws.send_text(_hello(token))
        ws.receive_json()
    with environment.client.websocket_connect("/bridge") as ws:
        ws.send_text(_hello("wrong-token"))
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()
    with environment.client.websocket_connect("/bridge") as ws:
        ws.send_text("malformed-frame-with-secret")
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()
    # HARD-003: no token material (valid or invalid) in any log record.
    assert token not in caplog.text
    assert "wrong-token" not in caplog.text
    assert "malformed-frame-with-secret" not in caplog.text
