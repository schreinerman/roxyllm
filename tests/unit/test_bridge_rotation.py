"""Regression tests for automatic bridge token rotation (Task #0089)."""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import roxyllm.bridge.cli as cli_module
from roxyllm.bridge.cli import (
    BridgeClient,
    BridgeTokenError,
    build_parser,
    load_bridge_config,
    main,
    resolve_settings,
    update_bridge_config_token,
)
from roxyllm.bridge.service import BridgeService, bridge_provider_id
from roxyllm.proxy.server import create_app
from roxyllm.storage.models import ModelInfo
from roxyllm.storage.store import ConfigStore, SecretsStore

PROXY_URL = "https://proxy.example.com"
PROVIDER_URL = "http://127.0.0.1:8000/"
OLD_TOKEN = "old-bridge-token-0089"
NEW_TOKEN = "new-bridge-token-0089"


def _config_document(**overrides: object) -> dict:
    document = {
        "proxy_url": PROXY_URL,
        "token": OLD_TOKEN,
        "provider_url": PROVIDER_URL,
        "name": "laptop",
        "timeout": 60,
    }
    document.update(overrides)
    return document


def _write_config(path: Path, document: dict) -> Path:
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def test_rotation_interval_is_disabled_by_default() -> None:
    settings = resolve_settings(build_parser().parse_args([]), _config_document())
    assert settings.rotation_interval == 0.0


@pytest.mark.parametrize("value", [-1, True, "60", float("inf"), float("nan")])
def test_rotation_interval_rejects_invalid_values(tmp_path: Path, value: object) -> None:
    path = _write_config(tmp_path / "bridge.json", _config_document(rotation_interval=value))
    with pytest.raises(BridgeTokenError, match="rotation_interval"):
        load_bridge_config(path)


def test_rotation_interval_accepts_zero_and_positive_numbers(tmp_path: Path) -> None:
    path = _write_config(tmp_path / "bridge.json", _config_document(rotation_interval=0.25))
    assert load_bridge_config(path)["rotation_interval"] == 0.25
    settings = resolve_settings(build_parser().parse_args([]), load_bridge_config(path))
    assert settings.rotation_interval == 0.25


def test_update_config_token_preserves_other_settings_and_mode(
    tmp_path: Path,
) -> None:
    path = _write_config(tmp_path / "bridge.json", _config_document(rotation_interval=30))
    update_bridge_config_token(path, NEW_TOKEN)
    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["token"] == NEW_TOKEN
    assert document["proxy_url"] == PROXY_URL
    assert document["provider_url"] == PROVIDER_URL
    assert document["name"] == "laptop"
    assert document["rotation_interval"] == 30
    if cli_module.os.name == "posix":
        assert path.stat().st_mode & 0o777 == 0o600
    assert not list(tmp_path.glob(".bridge.json.*.tmp"))


def test_update_config_token_converts_env_and_restores_it(tmp_path: Path) -> None:
    path = _write_config(
        tmp_path / "bridge.json",
        _config_document(token_env="CFG_BRIDGE_TOKEN"),
    )
    document = json.loads(path.read_text(encoding="utf-8"))
    del document["token"]
    path.write_text(json.dumps(document), encoding="utf-8")

    update_bridge_config_token(path, NEW_TOKEN)
    rotated = json.loads(path.read_text(encoding="utf-8"))
    assert rotated["token"] == NEW_TOKEN
    assert "token_env" not in rotated

    update_bridge_config_token(path, None, token_env="CFG_BRIDGE_TOKEN")
    restored = json.loads(path.read_text(encoding="utf-8"))
    assert restored["token_env"] == "CFG_BRIDGE_TOKEN"
    assert "token" not in restored


def test_update_config_token_failure_is_atomic_and_secret_safe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _write_config(tmp_path / "bridge.json", _config_document())
    original = path.read_text(encoding="utf-8")

    def fail_replace(*args: object) -> None:
        raise OSError("simulated replace failure")

    monkeypatch.setattr(cli_module.os, "replace", fail_replace)
    with pytest.raises(BridgeTokenError) as exc_info:
        update_bridge_config_token(path, NEW_TOKEN)
    assert NEW_TOKEN not in str(exc_info.value)
    assert path.read_text(encoding="utf-8") == original
    assert not list(tmp_path.glob(".bridge.json.*.tmp"))


def test_service_rotation_preserves_record_provider_and_models(tmp_path: Path) -> None:
    config = ConfigStore(directory=tmp_path)
    service = BridgeService(config)
    record, old_token = service.create_token(label="laptop")
    provider = service.upsert_bridge_provider(
        token_id=record.token_id, name="Laptop", provider_url=PROVIDER_URL
    )
    config.upsert_model(ModelInfo(provider_id=provider.id, model_id="local-model"))

    updated, returned = service.rotate_token(record.token_id, plaintext=NEW_TOKEN)
    assert returned == NEW_TOKEN
    assert updated.token_id == record.token_id
    assert updated.label == record.label
    assert updated.created_at == record.created_at
    assert updated.token_hash != record.token_hash
    assert service.authenticate(old_token) is None
    assert service.authenticate(NEW_TOKEN).token_id == record.token_id  # type: ignore[union-attr]
    assert config.get_provider(provider.id) is not None
    assert [model.model_id for model in config.list_models(provider.id)] == ["local-model"]
    raw = (config.directory / "config.json").read_text(encoding="utf-8")
    assert old_token not in raw
    assert NEW_TOKEN not in raw


def _server_environment(tmp_path: Path) -> SimpleNamespace:
    config = ConfigStore(directory=tmp_path)
    secrets = SecretsStore(directory=tmp_path)
    app = create_app(config=config, secrets=secrets, management_token="management-0089")
    return SimpleNamespace(
        client=TestClient(app), config=config, service=BridgeService(config)
    )


def _hello(token: str) -> str:
    return json.dumps(
        {"type": "hello", "token": token, "provider_url": PROVIDER_URL, "name": "Laptop"}
    )


def test_websocket_rotation_replaces_token_without_changing_provider(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    environment = _server_environment(tmp_path)
    record, old_token = environment.service.create_token(label="laptop")
    provider_id = bridge_provider_id(record.token_id)
    environment.config.upsert_model(ModelInfo(provider_id=provider_id, model_id="local-model"))
    caplog.set_level(logging.DEBUG)

    with environment.client.websocket_connect("/bridge") as ws:
        ws.send_text(_hello(old_token))
        assert ws.receive_json()["type"] == "hello_ok"
        ws.send_json({"type": "rotate_token", "token": NEW_TOKEN})
        assert ws.receive_json() == {"type": "token_rotated"}

    assert environment.service.authenticate(old_token) is None
    assert environment.service.authenticate(NEW_TOKEN).token_id == record.token_id  # type: ignore[union-attr]
    with environment.client.websocket_connect("/bridge") as ws:
        ws.send_text(_hello(NEW_TOKEN))
        ack = ws.receive_json()
    assert ack["provider_id"] == provider_id
    assert [model.model_id for model in environment.config.list_models(provider_id)] == [
        "local-model"
    ]
    assert old_token not in caplog.text
    assert NEW_TOKEN not in caplog.text


def test_websocket_rotation_rejects_empty_token_without_changing_auth(
    tmp_path: Path,
) -> None:
    environment = _server_environment(tmp_path)
    _, old_token = environment.service.create_token()
    with environment.client.websocket_connect("/bridge") as ws:
        ws.send_text(_hello(old_token))
        ws.receive_json()
        ws.send_json({"type": "rotate_token", "token": ""})
        assert ws.receive_json() == {"type": "rotation_error"}
    assert environment.service.authenticate(old_token) is not None


def test_main_does_not_rewrite_config_for_cli_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _write_config(tmp_path / "bridge.json", _config_document(rotation_interval=30))
    captured: dict = {}

    async def fake_run_bridge(**kwargs: object) -> int:
        captured.update(kwargs)
        return 0

    monkeypatch.setattr(cli_module, "run_bridge", fake_run_bridge)
    assert main(["-c", str(path), "-t", "cli-token-0089"]) == 0
    assert captured["token"] == "cli-token-0089"
    assert captured["config_path"] is None
    assert captured["token_env"] is None


def test_main_passes_config_rotation_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CFG_BRIDGE_TOKEN", OLD_TOKEN)
    path = _write_config(
        tmp_path / "bridge.json",
        _config_document(token_env="CFG_BRIDGE_TOKEN", rotation_interval=30),
    )
    document = json.loads(path.read_text(encoding="utf-8"))
    del document["token"]
    path.write_text(json.dumps(document), encoding="utf-8")
    captured: dict = {}

    async def fake_run_bridge(**kwargs: object) -> int:
        captured.update(kwargs)
        return 0

    monkeypatch.setattr(cli_module, "run_bridge", fake_run_bridge)
    assert main(["-c", str(path)]) == 0
    assert captured["token"] == OLD_TOKEN
    assert captured["config_path"] == str(path)
    assert captured["token_env"] == "CFG_BRIDGE_TOKEN"
    assert captured["rotation_interval"] == 30.0


def _env_config(path: Path) -> Path:
    document = _config_document(token_env="CFG_BRIDGE_TOKEN")
    del document["token"]
    return _write_config(path, document)


def _rotation_client(path: Path, *, token_env: str | None = None) -> BridgeClient:
    return BridgeClient(
        proxy_url=PROXY_URL,
        token=OLD_TOKEN,
        provider_url=PROVIDER_URL,
        rotation_interval=30,
        config_path=path,
        token_env=token_env,
    )


class _RotationWebSocket:
    def __init__(
        self,
        client: BridgeClient,
        *,
        response: dict | None = None,
        error: Exception | None = None,
    ) -> None:
        self.client = client
        self.response = response
        self.error = error
        self.frames: list[str] = []

    async def send(self, data: str) -> None:
        self.frames.append(data)
        if self.error is not None:
            raise self.error
        if self.response is not None:
            assert self.client._rotation_response is not None
            self.client._rotation_response.set_result(self.response)


def test_rotation_config_failure_keeps_current_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _write_config(tmp_path / "bridge.json", _config_document())
    client = _rotation_client(path)
    ws = _RotationWebSocket(client)

    def fail_update(*args: object, **kwargs: object) -> None:
        raise BridgeTokenError("cannot update the bridge config file")

    monkeypatch.setattr(cli_module, "update_bridge_config_token", fail_update)

    async def scenario() -> None:
        try:
            await client._rotate_once(ws)
        finally:
            await client.close()

    asyncio.run(scenario())
    assert client._token == OLD_TOKEN
    assert client._previous_token is None
    assert ws.frames == []


def test_rotation_rejection_restores_token_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _env_config(tmp_path / "bridge.json")
    client = _rotation_client(path, token_env="CFG_BRIDGE_TOKEN")
    ws = _RotationWebSocket(client, response={"type": "rotation_error"})
    monkeypatch.setattr(cli_module, "generate_bridge_token", lambda: NEW_TOKEN)

    async def scenario() -> None:
        try:
            await client._rotate_once(ws)
        finally:
            await client.close()

    asyncio.run(scenario())
    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["token_env"] == "CFG_BRIDGE_TOKEN"
    assert "token" not in document
    assert client._token == OLD_TOKEN
    assert client._token_env == "CFG_BRIDGE_TOKEN"
    assert client._previous_token is None


def test_unconfirmed_rotation_uses_previous_token_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _env_config(tmp_path / "bridge.json")
    client = _rotation_client(path, token_env="CFG_BRIDGE_TOKEN")
    ws = _RotationWebSocket(client, error=OSError("send failed"))
    monkeypatch.setattr(cli_module, "generate_bridge_token", lambda: NEW_TOKEN)

    async def scenario() -> None:
        try:
            await client._rotate_once(ws)
            assert client._token == NEW_TOKEN
            assert client._previous_token == OLD_TOKEN
            assert client.consume_rotation_fallback() is True
        finally:
            await client.close()

    asyncio.run(scenario())
    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["token_env"] == "CFG_BRIDGE_TOKEN"
    assert "token" not in document
    assert client._token == OLD_TOKEN
    assert client._token_env == "CFG_BRIDGE_TOKEN"
    assert client._previous_token is None
    assert client.consume_rotation_fallback() is False


def test_pending_fallback_blocks_another_rotation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _write_config(tmp_path / "bridge.json", _config_document())
    client = _rotation_client(path)
    client._token = NEW_TOKEN
    client._previous_token = OLD_TOKEN
    ws = _RotationWebSocket(client)

    def fail_update(*args: object, **kwargs: object) -> None:
        raise AssertionError("a second rotation must wait for reconnect")

    monkeypatch.setattr(cli_module, "update_bridge_config_token", fail_update)

    async def scenario() -> None:
        try:
            await client._rotate_once(ws)
        finally:
            await client.close()

    asyncio.run(scenario())
    assert ws.frames == []


def test_accepted_reconnect_clears_pending_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _write_config(tmp_path / "bridge.json", _config_document())
    client = _rotation_client(path)
    client._token = NEW_TOKEN
    client._previous_token = OLD_TOKEN
    client._previous_token_env = "CFG_BRIDGE_TOKEN"

    class HelloWebSocket:
        async def __aenter__(self) -> "HelloWebSocket":
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def send(self, data: str) -> None:
            return None

        async def recv(self) -> str:
            return json.dumps({"type": "hello_ok"})

        def __aiter__(self) -> "HelloWebSocket":
            return self

        async def __anext__(self) -> str:
            raise StopAsyncIteration

    monkeypatch.setattr(cli_module, "ws_connect", lambda *args, **kwargs: HelloWebSocket())

    async def scenario() -> None:
        try:
            assert await client.run_once() == "ok"
        finally:
            await client.close()

    asyncio.run(scenario())
    assert client._previous_token is None
    assert client._previous_token_env is None
