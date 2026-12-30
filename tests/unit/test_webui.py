"""Web UI tests (REQ-006, Task #0012).

Proves:

- the proxy serves the Web UI itself (``GET /webui`` in the shared-port /
  full surface; no separate frontend server) as a self-contained HTML
  page, and the root ``/`` / legacy ``/ui`` forward there (Task #0035);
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

import base64
import json
import os
import re
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

import roxyllm
from roxyllm.proxy.server import create_app
from roxyllm.proxy.webui import WEBUI_PAGE_PATH
from roxyllm.storage.store import ConfigStore, SecretsStore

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
    """Task #0035: in the full (shared-port) surface the Web UI is served
    at its dedicated /webui location."""
    response = environment.client.get("/webui")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers.get("cache-control") == "no-store"
    body = response.text
    assert "<!DOCTYPE html>" in body
    assert "RoxyLLM" in body
    # Self-contained: no external assets (no CDN, no framework bundle).
    assert "http://" not in body.replace("http://127.0.0.1", "")
    assert "https://" not in body
    assert "<script src=" not in body
    assert "<link " not in body


def test_ui_page_file_is_the_served_page() -> None:
    assert WEBUI_PAGE_PATH.is_file(), "Web UI page missing from the package"
    assert WEBUI_PAGE_PATH.read_text(encoding="utf-8").startswith("<!DOCTYPE html>")


def test_ui_shows_logo_and_runtime_version(environment) -> None:
    """Task #0094: the static shell shows the brand and canonical version."""
    body = environment.client.get("/webui").text
    assert 'class="brand-logo"' in body
    assert 'alt="RoxyLLM logo"' in body
    assert f"version {roxyllm.__version__}" in body
    assert "{{ROXYLLM_VERSION}}" not in body
    assert "{{ROXYLLM_LOGO_DATA_URI}}" not in body
    match = re.search(r"data:image/svg\+xml;base64,([A-Za-z0-9+/=]+)", body)
    assert match, "the logo must be embedded without an external request"
    assert base64.b64decode(match.group(1)) == WEBUI_PAGE_PATH.with_name("logo.svg").read_bytes()


def test_ui_entity_groups_start_closed(environment) -> None:
    """Task #0067: entity groups use native disclosure widgets and start closed."""
    body = environment.client.get("/webui").text
    assert 'document.createElement("details")' in body
    assert "entity-group" in body
    assert "openGroups: new Set()" in body
    assert "group.open = state.openGroups.has(key)" in body


def test_ui_has_provider_credential_controls(environment) -> None:
    """Task #0068: each provider can set/replace or remove its credential."""
    body = environment.client.get("/webui").text
    assert 'class="row credential-form"' in body
    assert 'data-act="save-credential"' in body
    assert 'data-act="remove-credential"' in body
    assert 'api("PUT"' in body
    assert 'api("DELETE"' in body
    assert "/credential" in body
    assert 'type="password"' in body
    assert PROVIDER_CREDENTIAL not in body


def test_root_and_ui_forward_to_webui(environment) -> None:
    """Task #0035 (port routing): in shared-port mode the root and /ui do
    NOT serve the UI - they forward (307) to /webui.

    The forward Location is RELATIVE ("webui") so it survives a
    path-prefixing proxy (the MAInu Server preview prefix - Task #0013
    lesson): the task board opens a preview at its base URL and following
    the forward must still reach the UI. Targets are fixed literals - no
    open redirect.
    """
    nofollow = TestClient(environment.client.app, follow_redirects=False)
    for path in ("/", "/ui"):
        response = nofollow.get(path)
        assert response.status_code == 307, path
        assert response.headers["location"] == "webui", path
    # The forwarded page is the UI itself (the default client follows).
    followed = environment.client.get("/")
    assert followed.status_code == 200
    assert followed.headers["content-type"].startswith("text/html")
    assert followed.headers.get("cache-control") == "no-store"
    assert followed.text == environment.client.get("/webui").text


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
    for path in ("/api/v1/providers", "/api/v1/accounts", "/api/v1/keys",
                 "/api/v1/bridges"):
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
    provider_block = document["providers"]["roxyllm"]
    assert provider_block["settings"]["apiKey"] == api_key
    assert provider_block["settings"]["baseURL"].endswith("/v1")
    assert PROVIDER_CREDENTIAL not in response.text
    assert "Stub Provider" not in response.text
    assert provider_id not in response.text
    assert set(provider_block["models"]) == {"meta-model", "plain-model", "default"}
    assert document["model"] == "roxyllm/default"
    default_entry = provider_block["models"]["default"]
    assert default_entry["name"] == "default"
    assert default_entry["modelID"] in {"meta-model", "plain-model"}

    # 7. The management token never authenticates on the client surface and
    #    the client key never authenticates on the management surface.
    assert client.get("/v1/models", headers=headers).status_code == 401
    assert (
        client.get(
            "/api/v1/providers", headers={"Authorization": f"Bearer {api_key}"}
        ).status_code
        == 401
    )


# --- Bridges section (Task #0031) -----------------------------------------------


def test_ui_has_bridges_section(environment) -> None:
    """Task #0031: the served shell carries the Bridges management section.

    The section drives the existing /api/v1/bridges endpoints (Task #0015);
    the shell itself still carries no data and no secrets.
    """
    body = environment.client.get("/ui").text
    assert 'id="bridges"' in body
    assert 'href="#bridges"' in body
    assert "/api/v1/bridges" in body  # create/list/revoke wired into the page
    assert "bridge-created" in body   # one-time delivery panel
    # The one-time panel shows the ready-to-copy bridge CLI command.
    assert "roxyllm bridge -u " in body
    assert "--token-env" in body
    assert MANAGEMENT_TOKEN not in body


def test_ui_accounts_grouped_with_alias_bindings(environment) -> None:
    """Task #0044: the account editor groups models by provider, lists
    aliases and offers the ambiguous-name drop-downs wired into the
    selection endpoint (``alias_targets``). The shell still carries no
    data and no secrets (HARD-002)."""
    body = environment.client.get("/ui").text
    assert "model-group" in body          # per-provider model groups
    assert "renderAccountAliases" in body  # ambiguous-name re-evaluation
    assert "alias-target" in body          # the drop-downs
    assert "alias_targets" in body         # saved with the selection PUT
    assert "alias: " in body               # alias badge on the checkboxes
    assert MANAGEMENT_TOKEN not in body


def test_ui_bridges_flow_smoke(environment, caplog) -> None:
    """Task #0031: the endpoints behind the Bridges section work end to end:
    create (one-time delivery) -> list (no token material, live status) ->
    revoke (204, then 404). The plaintext token never appears in any log
    record (HARD-003) or in the page source (HARD-002)."""
    client = environment.client
    headers = _operator()

    # 1. Create a bridge token - plaintext delivered EXACTLY ONCE.
    response = client.post(
        "/api/v1/bridges", headers=headers, json={"label": "ui-laptop"}
    )
    assert response.status_code == 201, response.text
    created = response.json()
    plaintext = created["bridge_token"]
    assert plaintext
    assert created["online"] is False
    # The plaintext is never in the static page source (HARD-002).
    assert plaintext not in client.get("/ui").text

    # 2. The listing carries no token material - not even the hash - and the
    #    token shows up with its live (offline) status.
    listing = client.get("/api/v1/bridges", headers=headers).json()
    assert plaintext not in json.dumps(listing)
    entry = next(item for item in listing if item["token_id"] == created["token_id"])
    assert entry["label"] == "ui-laptop"
    assert entry["online"] is False and entry["provider_url"] is None

    # 3. Revoke: 204 once, 404 afterwards; the token leaves the listing.
    assert (
        client.delete(f"/api/v1/bridges/{created['token_id']}", headers=headers).status_code
        == 204
    )
    assert (
        client.delete(f"/api/v1/bridges/{created['token_id']}", headers=headers).status_code
        == 404
    )
    listing = client.get("/api/v1/bridges", headers=headers).json()
    assert all(item["token_id"] != created["token_id"] for item in listing)
    # Security (HARD-003): the plaintext token never reached any log record
    # across create, list and revoke.
    assert plaintext not in caplog.text
