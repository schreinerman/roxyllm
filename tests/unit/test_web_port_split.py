"""Port separation tests (Task #0016).

Proves:

- ``create_app(management=False, webui=False)`` builds the PROXY surface
  only: client endpoints + health, NO Web UI routes, NO management API;
- ``create_web_app`` builds the WEB INTERFACE only: the Web UI at /
  and /ui (``/webui`` forwards to / - Task #0035), the management API,
  health and the openconfig download
  - and NO client endpoints (``/v1/*``);
- the web interface's openconfig export points its ``baseURL`` at the
  PROXY port (clients must never be pointed at the web port);
- both surfaces share ONE service container when built over the same
  stores / bridge registry (the split-port deployment runs them in one
  process: a bridge token created in the Web UI is immediately usable);
- shared-port mode: the full app serves the Web UI at ``/webui`` while
  ``/`` and ``/ui`` forward there (Task #0035 - the dedicated location
  when proxy and web interface share one port).
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from roxyllm.bridge.registry import BridgeRegistry
from roxyllm.proxy.server import create_app
from roxyllm.proxy.webserver import create_web_app
from roxyllm.storage.store import ConfigStore, SecretsStore

MANAGEMENT_TOKEN = "port-split-management-token-0123456789"
PROVIDER_CREDENTIAL = "super-secret-provider-credential"


def _operator() -> dict[str, str]:
    return {"Authorization": f"Bearer {MANAGEMENT_TOKEN}"}


def _stub_handler(request: httpx.Request) -> httpx.Response:
    """Ollama-style stub: two models (same shape as test_webui.py)."""
    path = request.url.path
    if path == "/api/tags":
        return httpx.Response(
            200, json={"models": [{"name": "meta-model"}, {"name": "plain-model"}]}
        )
    return httpx.Response(200, json={})


def _client_factory() -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(_stub_handler))


@pytest.fixture()
def environment(tmp_path: Path) -> SimpleNamespace:
    directory = tmp_path
    config = ConfigStore(directory=directory)
    secrets = SecretsStore(directory=directory)
    bridge_registry = BridgeRegistry()
    proxy_app = create_app(
        config=config,
        secrets=secrets,
        client_factory=_client_factory,
        management_token=MANAGEMENT_TOKEN,
        bridge_registry=bridge_registry,
        management=False,
        webui=False,
    )
    web_app = create_web_app(
        config=config,
        secrets=secrets,
        client_factory=_client_factory,
        management_token=MANAGEMENT_TOKEN,
        bridge_registry=bridge_registry,
        proxy_port=8321,
    )
    return SimpleNamespace(
        config=config,
        secrets=secrets,
        bridge_registry=bridge_registry,
        proxy_client=TestClient(proxy_app),
        web_client=TestClient(web_app),
        web_app=web_app,
        directory=directory,
    )


# --- The proxy surface excludes the web interface -------------------------------


def test_proxy_only_surface_excludes_web_routes(environment) -> None:
    """Task #0016: management=False + webui=False -> client endpoints only."""
    client = environment.proxy_client
    assert client.get("/health").status_code == 200
    # Client surface present and protected (proxy key required).
    assert client.get("/v1/models").status_code == 401
    assert client.get("/openconfig.json").status_code == 401
    # Web interface routes are GONE from the proxy port.
    assert client.get("/").status_code == 404
    assert client.get("/ui").status_code == 404
    assert client.get("/webui").status_code == 404
    assert client.get("/api/v1/providers").status_code == 404
    assert client.get("/api/v1/accounts").status_code == 404
    assert client.get("/api/v1/keys").status_code == 404


# --- The web interface excludes the client surface -------------------------------


def test_web_interface_serves_ui_management_and_health(environment) -> None:
    """Task #0016 + Task #0035: the web interface serves the operator
    surface - the UI at / and /ui, /webui forwards back to /."""
    client = environment.web_client
    # Web UI shell at / and /ui (same page), no credentials.
    for path in ("/", "/ui"):
        response = client.get(path)
        assert response.status_code == 200, path
        assert response.headers["content-type"].startswith("text/html")
        assert response.text == client.get("/").text
    # Task #0035: /webui forwards to the root on the web interface.
    nofollow = TestClient(environment.web_app, follow_redirects=False)
    forwarded = nofollow.get("/webui")
    assert forwarded.status_code == 307
    assert forwarded.headers["location"] == "/"
    assert client.get("/webui").status_code == 200  # followed -> the UI
    assert client.get("/health").status_code == 200
    # Management API on the same origin (the UI needs no CORS).
    assert client.get("/api/v1/providers").status_code == 401
    assert client.get("/api/v1/providers", headers=_operator()).status_code == 200
    # The openconfig download exists here too - but only with a proxy key.
    assert client.get("/openconfig.json").status_code == 401
    # Client endpoints are NOT on the web port.
    assert client.get("/v1/models").status_code == 404
    assert client.post("/v1/chat/completions", json={}).status_code == 404


def test_web_interface_locked_without_management_token(tmp_path: Path) -> None:
    """Secure by default (STD-001): no token -> every data request is 401."""
    app = create_web_app(
        config=ConfigStore(directory=tmp_path),
        secrets=SecretsStore(directory=tmp_path),
        management_token=None,
    )
    client = TestClient(app)
    assert client.get("/ui").status_code == 200
    for path in ("/api/v1/providers", "/api/v1/accounts", "/api/v1/keys"):
        assert client.get(path).status_code == 401, path


# --- The web interface's openconfig export points at the PROXY port --------------


@pytest.mark.parametrize(
    ("proxy_port", "expected_base"),
    [
        (8321, "http://proxy.test:8321/v1"),
        (None, "http://proxy.test/v1"),
    ],
)
def test_web_interface_openconfig_points_at_proxy_port(
    tmp_path: Path, proxy_port: int | None, expected_base: str
) -> None:
    """Task #0016: the exported baseURL is the PROXY surface, never the
    web port - clients configured through the Web UI must talk to the
    proxy. Full flow: register -> scan -> account -> key -> download."""
    web_app = create_web_app(
        config=ConfigStore(directory=tmp_path),
        secrets=SecretsStore(directory=tmp_path),
        client_factory=_client_factory,
        management_token=MANAGEMENT_TOKEN,
        proxy_port=proxy_port,
    )
    client = TestClient(web_app, base_url="http://proxy.test")
    headers = _operator()

    response = client.post(
        "/api/v1/providers",
        headers=headers,
        json={
            "type": "ollama",
            "name": "Stub Provider",
            "base_url": "http://stub.example",
            "credential": PROVIDER_CREDENTIAL,
        },
    )
    assert response.status_code == 201, response.text
    provider_id = response.json()["id"]
    assert client.post(
        f"/api/v1/providers/{provider_id}/models/scan", headers=headers
    ).status_code == 200
    response = client.post(
        "/api/v1/accounts", headers=headers, json={"name": "team-a"}
    )
    account_id = response.json()["id"]
    assert client.put(
        f"/api/v1/accounts/{account_id}/selection",
        headers=headers,
        json={"provider_ids": [provider_id], "model_refs": []},
    ).status_code == 200
    response = client.post(
        "/api/v1/keys", headers=headers, json={"account_id": account_id}
    )
    api_key = response.json()["api_key"]

    response = client.get(
        "/openconfig.json", headers={"Authorization": f"Bearer {api_key}"}
    )
    assert response.status_code == 200, response.text
    document = response.json()
    base_url = document["provider"]["Stub Provider"]["options"]["baseURL"]
    assert base_url == expected_base
    # The web port itself never leaks into the export.
    assert ":80/" not in base_url
    assert PROVIDER_CREDENTIAL not in json.dumps(document)


# --- One shared service container across both surfaces ----------------------------


def test_surfaces_share_one_service_container(environment) -> None:
    """Task #0016: split-port mode runs both surfaces in ONE process over
    one service container - a bridge token created through the web
    interface is immediately visible to the proxy surface (same store)."""
    assert environment.proxy_client.app.state.bridge_registry is environment.bridge_registry
    assert environment.web_client.app.state.bridge_registry is environment.bridge_registry
    # Create a bridge token via the web interface's management API ...
    response = environment.web_client.post(
        "/api/v1/bridges", headers=_operator(), json={"label": "shared"}
    )
    assert response.status_code == 201, response.text
    token_id = response.json()["token_id"]
    # ... and the proxy surface (same process, same container) sees it.
    record = environment.web_client.app.state.bridge_service.get_token(token_id)
    assert record is not None and record.label == "shared"
    assert environment.config.get_bridge_token(token_id) is not None


# --- Shared-port mode: the full app serves /webui --------------------------------


def test_shared_port_mode_serves_webui_at_webui(tmp_path: Path) -> None:
    """Task #0016 + Task #0035: --web-port == --port -> ONE server, full
    surface. The Web UI is served at the dedicated /webui location; the
    root / and /ui forward there (the root namespace belongs to the proxy
    surface). The preview and the Docker image run this mode."""
    app = create_app(
        config=ConfigStore(directory=tmp_path),
        secrets=SecretsStore(directory=tmp_path),
        management_token=MANAGEMENT_TOKEN,
    )
    client = TestClient(app)
    nofollow = TestClient(app, follow_redirects=False)
    # The dedicated location serves the page.
    assert client.get("/webui").status_code == 200
    # Task #0035: / and /ui forward to /webui (relative Location - the
    # forward survives a path-prefixing preview proxy, Task #0013).
    for path in ("/", "/ui"):
        response = nofollow.get(path)
        assert response.status_code == 307, path
        assert response.headers["location"] == "webui", path
        assert client.get(path).text == client.get("/webui").text
    # The full surface stays intact on the single port.
    assert client.get("/health").status_code == 200
    assert client.get("/v1/models").status_code == 401
    assert client.get("/api/v1/providers").status_code == 401
