from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.routing import NoMatchFound
from starlette.websockets import WebSocketDisconnect

from roxyllm.proxy.server import create_app
from roxyllm.proxy.webserver import create_web_app
from roxyllm.storage.store import ConfigStore, SecretsStore


def _stores(tmp_path: Path) -> tuple[ConfigStore, SecretsStore]:
    return ConfigStore(directory=tmp_path), SecretsStore(directory=tmp_path)


def _has_bridge_route(app) -> bool:
    try:
        return app.url_path_for("bridge_endpoint") == "/bridge"
    except NoMatchFound:
        return False


def test_proxy_surface_can_exclude_bridge(tmp_path: Path) -> None:
    config, secrets = _stores(tmp_path)

    app = create_app(config=config, secrets=secrets, bridge=False)

    assert not _has_bridge_route(app)


def test_web_surface_can_include_bridge(tmp_path: Path) -> None:
    config, secrets = _stores(tmp_path)

    app = create_web_app(config=config, secrets=secrets, bridge=True)

    assert _has_bridge_route(app)


def test_bridge_only_surface_has_health_and_bridge_routes(tmp_path: Path) -> None:
    from roxyllm.proxy.bridge_server import create_bridge_app

    config, secrets = _stores(tmp_path)
    app = create_bridge_app(config=config, secrets=secrets)
    client = TestClient(app)

    assert client.get("/health").status_code == 200
    assert client.get("/v1/models").status_code == 404
    assert _has_bridge_route(app)


def test_proxy_app_applies_hostname_allowlist(tmp_path: Path) -> None:
    config, secrets = _stores(tmp_path)
    app = create_app(
        config=config,
        secrets=secrets,
        allowed_hostnames=("allowed.example",),
    )
    client = TestClient(app)

    assert client.get("/health", headers={"host": "other.example"}).status_code == 403
    assert client.get("/health", headers={"host": "allowed.example:8000"}).status_code == 200


def test_web_app_applies_hostname_allowlist(tmp_path: Path) -> None:
    config, secrets = _stores(tmp_path)
    app = create_web_app(
        config=config,
        secrets=secrets,
        allowed_hostnames=("allowed.example",),
    )
    client = TestClient(app)

    assert client.get("/health", headers={"host": "other.example"}).status_code == 403


def test_bridge_app_applies_hostname_allowlist_to_websockets(tmp_path: Path) -> None:
    from roxyllm.proxy.bridge_server import create_bridge_app

    config, secrets = _stores(tmp_path)
    app = create_bridge_app(
        config=config,
        secrets=secrets,
        allowed_hostnames=("allowed.example",),
    )
    client = TestClient(app)

    with client.websocket_connect(
        "/bridge", headers={"host": "other.example"}
    ) as websocket:
        with pytest.raises(WebSocketDisconnect) as exc_info:
            websocket.receive_text()

    assert exc_info.value.code == 4403


def test_proxy_app_applies_client_ip_allowlist(tmp_path: Path) -> None:
    config, secrets = _stores(tmp_path)
    app = create_app(
        config=config,
        secrets=secrets,
        allowed_ips=("192.0.2.10",),
    )

    rejected = TestClient(app, client=("192.0.2.11", 12345))
    accepted = TestClient(app, client=("192.0.2.10", 12345))

    assert rejected.get("/health").status_code == 403
    assert accepted.get("/health").status_code == 200
