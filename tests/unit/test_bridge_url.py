from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from roxyllm.proxy.server import create_app
from roxyllm.storage.store import ConfigStore, SecretsStore


def test_bridge_creation_returns_dedicated_bridge_url(tmp_path: Path) -> None:
    app = create_app(
        config=ConfigStore(directory=tmp_path),
        secrets=SecretsStore(directory=tmp_path),
        management_token="bridge-url-management-token",
        bridge_port=9999,
    )
    client = TestClient(app, base_url="http://proxy.example:8000")

    response = client.post(
        "/api/v1/bridges",
        headers={"Authorization": "Bearer bridge-url-management-token"},
        json={"label": "dedicated-port"},
    )

    assert response.status_code == 201, response.text
    assert response.json()["bridge_url"] == "http://proxy.example:9999"


def test_web_ui_uses_the_server_supplied_bridge_url(tmp_path: Path) -> None:
    app = create_app(
        config=ConfigStore(directory=tmp_path),
        secrets=SecretsStore(directory=tmp_path),
    )
    client = TestClient(app)

    assert "created.bridge_url" in client.get("/ui").text


def test_dedicated_bridge_url_uses_its_host_when_ports_match(tmp_path: Path) -> None:
    app = create_app(
        config=ConfigStore(directory=tmp_path),
        secrets=SecretsStore(directory=tmp_path),
        management_token="bridge-url-management-token",
        bridge=False,
        bridge_port=8000,
        bridge_host="127.0.0.2",
        bridge_shared=False,
    )
    client = TestClient(app, base_url="http://web.example:8000")

    response = client.post(
        "/api/v1/bridges",
        headers={"Authorization": "Bearer bridge-url-management-token"},
        json={"label": "same-port-different-host"},
    )

    assert response.status_code == 201, response.text
    assert response.json()["bridge_url"] == "http://127.0.0.2:8000"
