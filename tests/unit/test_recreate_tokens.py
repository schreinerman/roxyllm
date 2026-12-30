"""Regression tests for Web UI token re-creation (Task #0100)."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from roxyllm.bridge.service import BridgeService
from roxyllm.proxy.server import create_app
from roxyllm.proxy.webui import WEBUI_PAGE_PATH
from roxyllm.storage.models import ModelInfo
from roxyllm.storage.store import ConfigStore, SecretsStore

MANAGEMENT_TOKEN = "recreate-management-token-0123456789"


def _operator() -> dict[str, str]:
    return {"Authorization": f"Bearer {MANAGEMENT_TOKEN}"}


def _bearer(value: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {value}"}


@pytest.fixture()
def environment(tmp_path: Path) -> SimpleNamespace:
    config = ConfigStore(directory=tmp_path)
    secrets = SecretsStore(directory=tmp_path)
    app = create_app(
        config=config,
        secrets=secrets,
        management_token=MANAGEMENT_TOKEN,
    )
    return SimpleNamespace(
        client=TestClient(app),
        app=app,
        config=config,
        secrets=secrets,
        directory=tmp_path,
    )


def _create_account(client: TestClient) -> dict:
    response = client.post("/api/v1/accounts", headers=_operator(), json={"name": "team-a"})
    assert response.status_code == 201, response.text
    return response.json()


def test_proxy_key_recreate_preserves_record_and_rotates_authentication(
    environment: SimpleNamespace,
) -> None:
    client = environment.client
    account = _create_account(client)
    created = client.post(
        "/api/v1/keys",
        headers=_operator(),
        json={"account_id": account["id"], "label": "master", "is_master": True},
    )
    assert created.status_code == 201, created.text
    before = created.json()
    other = client.post(
        "/api/v1/keys",
        headers=_operator(),
        json={"account_id": account["id"], "label": "other"},
    ).json()

    response = client.post(
        f"/api/v1/keys/{before['key_id']}/rotate", headers=_operator()
    )

    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    rotated = response.json()
    for field in ("key_id", "account_id", "label", "created_at", "is_master"):
        assert rotated[field] == before[field]
    assert rotated["is_master"] is True
    new_key = rotated["api_key"]
    assert new_key != before["api_key"]
    assert client.get("/v1/models", headers=_bearer(before["api_key"])).status_code == 401
    assert client.get("/v1/models", headers=_bearer(new_key)).status_code == 200
    assert client.get("/v1/models", headers=_bearer(other["api_key"])).status_code == 200

    listing = client.get("/api/v1/keys", headers=_operator()).json()
    assert len(listing) == 2
    assert new_key not in json.dumps(listing)
    assert before["api_key"] not in json.dumps(listing)
    raw_config = (environment.directory / "config.json").read_text(encoding="utf-8")
    assert new_key not in raw_config
    assert before["api_key"] not in raw_config


def test_proxy_key_recreate_unknown_key_is_404(environment: SimpleNamespace) -> None:
    response = environment.client.post(
        "/api/v1/keys/ghost/rotate", headers=_operator()
    )
    assert response.status_code == 404


def test_bridge_recreate_preserves_record_and_disconnects_live_bridge(
    environment: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = environment.client
    created = client.post(
        "/api/v1/bridges", headers=_operator(), json={"label": "laptop"}
    )
    assert created.status_code == 201, created.text
    before = created.json()
    service = BridgeService(environment.config)
    provider = service.upsert_bridge_provider(
        token_id=before["token_id"],
        name="Laptop",
        provider_url="http://127.0.0.1:8000",
    )
    environment.config.upsert_model(
        ModelInfo(provider_id=provider.id, model_id="local-model")
    )
    registry = environment.app.state.bridge_registry
    disconnected: list[str] = []
    original_disconnect = registry.disconnect

    def tracked_disconnect(token_id: str):
        disconnected.append(token_id)
        return original_disconnect(token_id)

    monkeypatch.setattr(registry, "disconnect", tracked_disconnect)
    caplog.set_level(logging.DEBUG)
    response = client.post(
        f"/api/v1/bridges/{before['token_id']}/rotate", headers=_operator()
    )

    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    rotated = response.json()
    for field in ("token_id", "label", "created_at"):
        assert rotated[field] == before[field]
    assert rotated["online"] is False
    assert rotated["provider_url"] is None
    assert disconnected == [before["token_id"]]
    new_token = rotated["bridge_token"]
    assert new_token != before["bridge_token"]
    assert service.authenticate(before["bridge_token"]) is None
    assert service.authenticate(new_token).token_id == before["token_id"]
    assert environment.config.get_provider(provider.id) is not None
    assert [model.model_id for model in environment.config.list_models(provider.id)] == [
        "local-model"
    ]
    listing = client.get("/api/v1/bridges", headers=_operator()).json()
    assert new_token not in json.dumps(listing)
    assert before["bridge_token"] not in json.dumps(listing)
    raw_config = (environment.directory / "config.json").read_text(encoding="utf-8")
    assert new_token not in raw_config
    assert before["bridge_token"] not in raw_config
    assert new_token not in caplog.text
    assert before["bridge_token"] not in caplog.text


def test_bridge_recreate_unknown_token_is_404(environment: SimpleNamespace) -> None:
    response = environment.client.post(
        "/api/v1/bridges/ghost/rotate", headers=_operator()
    )
    assert response.status_code == 404


def test_webui_has_recreate_actions_and_clipboard_fallback() -> None:
    body = WEBUI_PAGE_PATH.read_text(encoding="utf-8")
    assert "data-recreate-key" in body
    assert "data-recreate-bridge" in body
    assert "Re-create" in body
    assert "/rotate" in body
    assert "async function copyText" in body
    assert 'document.execCommand("copy")' in body
    assert body.count("await navigator.clipboard.writeText") == 1


def test_webui_recreate_shows_secret_inside_refreshed_card() -> None:
    body = WEBUI_PAGE_PATH.read_text(encoding="utf-8")
    assert "function showRecreatedSecret(card, kind, secret)" in body
    assert "panel.dataset.recreatedSecret = kind;" in body
    assert "showCreatedKey(created, refreshedCard);" in body
    assert "showCreatedBridge(created, refreshedCard);" in body
    assert "data-copy-recreated-secret" in body
