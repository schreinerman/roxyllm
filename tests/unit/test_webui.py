"""Web UI tests (REQ-006, Task #0012).

Proves:

- the proxy serves the Web UI itself (``GET /ui``, no separate frontend
  server) as a self-contained HTML page;
- the page shell carries no configuration data and no secrets - all data
  flows through the operator-authenticated ``/api/v1`` management API
  (ADR-0002, HARD-002);
- without a management token the UI stays locked: every configuration
  request answers 401 (secure by default);
- the full operator configuration flow works end to end against the
  served app: register provider -> scan models -> set parameters ->
  create account + selection -> create key (one-time delivery) ->
  download openconfig.json (REQ-006 automated smoke test).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from llmproxy.proxy.server import create_app
from llmproxy.proxy.webui import WEBUI_PAGE_PATH
from llmproxy.storage.store import ConfigStore, SecretsStore

MANAGEMENT_TOKEN = "webui-management-token-0123456789"
PROVIDER_CREDENTIAL = "super-secret-provider-credential"


def _operator() -> dict[str, str]:
    return {"Authorization": f"Bearer {MANAGEMENT_TOKEN}"}


def _stub_handler(request: httpx.Request) -> httpx.Response:
    """Ollama-style stub: two models, one with metadata (REQ-002 path)."""
    path = request.url.path
    if path == "/api/tags":
        return httpx.Response(
            200, json={"models": [{"name": "meta-model"}, {"name": "plain-model"}]}
        )
    if path == "/api/show":
        body = json.loads(request.content or b"{}")
        if body.get("name") == "meta-model":
            return httpx.Response(200, json={"model_info": {"llama.context_length": 4096}})
        return httpx.Response(200, json={"model_info": {}})
    return httpx.Response(200, json={})


@pytest.fixture()
def environment(tmp_path: Path) -> SimpleNamespace:
    directory = tmp_path
    app = create_app(
        config=ConfigStore(directory=directory),
        secrets=SecretsStore(directory=directory),
        client_factory=lambda: httpx.Client(transport=httpx.MockTransport(_stub_handler)),
        management_token=MANAGEMENT_TOKEN,
    )
    return SimpleNamespace(client=TestClient(app), directory=directory)


# --- The UI is served by the proxy itself -------------------------------------


def test_ui_is_served_by_the_proxy(environment) -> None:
    response = environment.client.get("/ui")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers.get("cache-control") == "no-store"
    body = response.text
    assert "<!DOCTYPE html>" in body
    assert "llmproxy" in body
    # Self-contained: no external assets (no CDN, no framework bundle).
    assert "http://" not in body.replace("http://127.0.0.1", "")
    assert "https://" not in body
    assert "<script src=" not in body
    assert "<link " not in body


def test_ui_page_file_is_the_served_page() -> None:
    assert WEBUI_PAGE_PATH.is_file(), "Web UI page missing from the package"
    assert WEBUI_PAGE_PATH.read_text(encoding="utf-8").startswith("<!DOCTYPE html>")


def test_root_serves_the_web_ui(environment) -> None:
    """Task #0013 (REQ-007): GET / serves the same shell as /ui.

    The task board / MAInu Server open a preview at its base URL (the
    root); without this route the preview answered 404
    ({"detail":"Not Found"}) instead of the Web UI.
    """
    response = environment.client.get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers.get("cache-control") == "no-store"
    assert response.text == environment.client.get("/ui").text


def test_ui_shell_carries_no_secrets(environment) -> None:
    """The static shell must never embed the management token or any key."""
    body = environment.client.get("/ui").text
    assert MANAGEMENT_TOKEN not in body
    assert PROVIDER_CREDENTIAL not in body
    # The token is only ever handled via sessionStorage in the browser.
    assert "localStorage.setItem" not in body
    assert "sessionStorage" in body


def test_ui_locked_without_management_token(tmp_path: Path) -> None:
    """No token configured: the page loads, every data request is 401."""
    app = create_app(
        config=ConfigStore(directory=tmp_path),
        secrets=SecretsStore(directory=tmp_path),
        management_token=None,
    )
    client = TestClient(app)
    os.environ.pop("LLMPROXY_MANAGEMENT_TOKEN", None)
    assert client.get("/ui").status_code == 200
    for path in ("/api/v1/providers", "/api/v1/accounts", "/api/v1/keys"):
        assert client.get(path).status_code == 401, path


def test_ui_data_requires_operator_token(environment) -> None:
    """HARD-002: configuration data needs the management token, never a
    client proxy key (the token is only known to the operator)."""
    client = environment.client
    assert client.get("/api/v1/providers").status_code == 401
    # A wrong bearer token is rejected the same way (no oracle).
    assert (
        client.get(
            "/api/v1/providers", headers={"Authorization": "Bearer wrong"}
        ).status_code
        == 401
    )


# --- Full configuration flow (REQ-006 automated smoke test) ---------------------


def test_full_configuration_flow_smoke(environment) -> None:
    """register provider -> scan -> parameters -> account + selection ->
    key (one-time) -> openconfig.json download (REQ-001..REQ-006)."""
    client = environment.client
    headers = _operator()

    # 1. Register a provider with a write-only credential (REQ-001).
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
    provider = response.json()
    provider_id = provider["id"]
    assert provider["credential_set"] is True
    assert PROVIDER_CREDENTIAL not in response.text

    # 2. Scan the models (REQ-002) - the stub reports two models.
    response = client.post(
        f"/api/v1/providers/{provider_id}/models/scan", headers=headers
    )
    assert response.status_code == 200, response.text
    scanned = response.json()
    assert len(scanned) == 2
    assert {item["model"]["model_id"] for item in scanned} == {"meta-model", "plain-model"}
    refs = [item["model"]["ref"] for item in scanned]
    assert all(ref.startswith(provider_id + "/") for ref in refs)
    assert PROVIDER_CREDENTIAL not in response.text

    # 3. Set parameters manually on the model without metadata (REQ-002).
    response = client.patch(
        f"/api/v1/providers/{provider_id}/models/plain-model",
        headers=headers,
        json={"input_modalities": ["text"], "output_modalities": ["text"],
              "context_limit": 2048, "output_limit": 512},
    )
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["context_limit"] == 2048
    assert updated["output_limit"] == 512
    assert updated["auto_detected"] is False

    # 4. Create an account and select provider + models (REQ-004).
    response = client.post("/api/v1/accounts", headers=headers, json={"name": "team-a"})
    assert response.status_code == 201, response.text
    account = response.json()
    account_id = account["id"]
    response = client.put(
        f"/api/v1/accounts/{account_id}/selection",
        headers=headers,
        json={"provider_ids": [provider_id], "model_refs": refs},
    )
    assert response.status_code == 200, response.text
    assert response.json()["provider_ids"] == [provider_id]

    # 5. Create a proxy key - delivered EXACTLY ONCE (REQ-003/REQ-004).
    response = client.post(
        "/api/v1/keys", headers=headers, json={"account_id": account_id, "label": "smoke"}
    )
    assert response.status_code == 201, response.text
    created = response.json()
    api_key = created["api_key"]
    assert api_key
    assert PROVIDER_CREDENTIAL not in response.text
    # The key listing never contains key material - not even the hash.
    listing = client.get("/api/v1/keys", headers=headers).json()
    assert listing, "the created key must be listed"
    assert api_key not in json.dumps(listing)

    # 6. Download openconfig.json with the account's own proxy key (REQ-005).
    response = client.get(
        "/openconfig.json", headers={"Authorization": f"Bearer {api_key}"}
    )
    assert response.status_code == 200, response.text
    document = response.json()
    assert document["$schema"] == "https://opencode.ai/config.json"
    provider_block = document["provider"][provider_id]
    assert provider_block["options"]["apiKey"] == api_key
    assert provider_block["options"]["baseURL"].endswith("/v1")
    assert PROVIDER_CREDENTIAL not in response.text
    assert set(provider_block["models"]) == {"meta-model", "plain-model"}
    assert document["model"] in refs

    # 7. The management token never authenticates on the client surface and
    #    the client key never authenticates on the management surface.
    assert client.get("/v1/models", headers=headers).status_code == 401
    assert (
        client.get(
            "/api/v1/providers", headers={"Authorization": f"Bearer {api_key}"}
        ).status_code
        == 401
    )
