"""Unit tests for the management API (REQ-006, Task #0011).

Runs the real FastAPI app with ``TestClient`` (no port binding) against a
stub provider via ``httpx.MockTransport`` and proves:

- every management endpoint rejects unauthenticated / wrongly
  authenticated requests with 401 + ``WWW-Authenticate: Bearer``
  (HARD-002);
- client proxy keys do NOT grant management access and an unconfigured
  management surface rejects everything (ADR-0002, secure by default);
- provider register/unregister/list (REQ-001), model scan/list + manual
  parameters (REQ-002), account CRUD + selection (REQ-004) and proxy key
  add/revoke/list with one-time delivery (REQ-003/REQ-004) work over HTTP;
- provider credentials and plaintext proxy keys never appear in responses
  or logs (HARD-003/REQ-100, caplog).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from roxyllm.accounts import AccountService
from roxyllm.proxy.server import create_app
from roxyllm.storage.store import ConfigStore, SecretsStore

MANAGEMENT_TOKEN = "management-token-0123456789abcdef"
PROVIDER_CREDENTIAL = "provider-secret-credential-98765"
OPERATOR_KEY = "operator-supplied-key-abcdef"

# Every management endpoint with a representative body: (method, path, body).
# Used for the 401 matrix (HARD-002) and the unconfigured-surface proof.
MANAGEMENT_CALLS = (
    ("get", "/api/v1/providers", None),
    ("post", "/api/v1/providers", {"type": "vllm", "name": "X", "base_url": "http://x.example"}),
    ("delete", "/api/v1/providers/ghost", None),
    ("put", "/api/v1/providers/ghost/credential", {"credential": "new-secret"}),
    ("delete", "/api/v1/providers/ghost/credential", None),
    ("get", "/api/v1/providers/ghost/models", None),
    ("post", "/api/v1/providers/ghost/models/scan", None),
    ("patch", "/api/v1/providers/ghost/models/ghost", {"context_limit": 100}),
    ("get", "/api/v1/accounts", None),
    ("post", "/api/v1/accounts", {"name": "X"}),
    ("get", "/api/v1/accounts/ghost", None),
    ("put", "/api/v1/accounts/ghost/selection", {"provider_ids": []}),
    ("delete", "/api/v1/accounts/ghost", None),
    ("get", "/api/v1/keys", None),
    ("post", "/api/v1/keys", {"account_id": "ghost"}),
    ("delete", "/api/v1/keys/ghost", None),
    ("post", "/api/v1/keys/ghost/rotate", None),
    ("get", "/api/v1/bridges", None),
    ("post", "/api/v1/bridges", {"label": "X"}),
    ("delete", "/api/v1/bridges/ghost", None),
    ("post", "/api/v1/bridges/ghost/rotate", None),
)


def _operator() -> dict[str, str]:
    return {"Authorization": f"Bearer {MANAGEMENT_TOKEN}"}


def _stub_handler(captured: list[dict]):
    """Ollama-style stub (metadata for one model) + OpenAI-style stub."""

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(
            {
                "url": str(request.url),
                "authorization": request.headers.get("authorization"),
            }
        )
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
        if path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "stub-model"}]})
        return httpx.Response(200, json={})

    return handler


@pytest.fixture()
def environment(tmp_path: Path) -> SimpleNamespace:
    config = ConfigStore(directory=tmp_path)
    secrets = SecretsStore(directory=tmp_path)
    captured: list[dict] = []
    app = create_app(
        config=config,
        secrets=secrets,
        client_factory=lambda: httpx.Client(
            transport=httpx.MockTransport(_stub_handler(captured))
        ),
        management_token=MANAGEMENT_TOKEN,
    )
    return SimpleNamespace(
        client=TestClient(app), config=config, secrets=secrets, captured=captured
    )


def _register_provider(client, headers, *, provider_type="ollama", credential=None) -> dict:
    body = {
        "type": provider_type,
        "name": "Stub Provider",
        "base_url": "http://stub.example",
    }
    if credential is not None:
        body["credential"] = credential
    response = client.post("/api/v1/providers", headers=headers, json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _create_account(client, headers, name="team-a") -> dict:
    response = client.post("/api/v1/accounts", headers=headers, json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()


# --- HARD-002: authentication on every management endpoint -------------------------


def test_health_stays_open(environment) -> None:
    assert environment.client.get("/health").status_code == 200


def test_every_management_endpoint_rejects_unauthenticated(environment) -> None:
    client = environment.client
    bad_headers = (
        {},
        {"Authorization": "Bearer wrong-token"},
        {"Authorization": "Basic abc"},
        {"Authorization": "Bearer"},
    )
    for method, path, body in MANAGEMENT_CALLS:
        request = getattr(client, method)
        for headers in bad_headers:
            response = (
                request(path, json=body, headers=headers)
                if body is not None
                else request(path, headers=headers)
            )
            assert response.status_code == 401, (method, path, headers)
            assert response.headers["www-authenticate"] == "Bearer", (method, path)


def test_client_proxy_key_does_not_grant_management_access(tmp_path: Path) -> None:
    config = ConfigStore(directory=tmp_path)
    secrets = SecretsStore(directory=tmp_path)
    accounts = AccountService(config)
    account = accounts.create_account("client")
    client_key = accounts.create_proxy_key(account.id)
    app = create_app(config=config, secrets=secrets, management_token=MANAGEMENT_TOKEN)
    client = TestClient(app)
    # The client key authenticates on the proxy surface ...
    proxy_call = client.get("/v1/models", headers={"Authorization": f"Bearer {client_key}"})
    assert proxy_call.status_code == 200
    # ... but never on the management surface (ADR-0002, least privilege).
    response = client.get("/api/v1/providers", headers={"Authorization": f"Bearer {client_key}"})
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_unconfigured_management_surface_rejects_everything(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LLMPROXY_MANAGEMENT_TOKEN", raising=False)
    app = create_app(
        config=ConfigStore(directory=tmp_path), secrets=SecretsStore(directory=tmp_path)
    )
    client = TestClient(app)
    assert client.get("/health").status_code == 200
    for method, path, body in MANAGEMENT_CALLS:
        request = getattr(client, method)
        headers = {"Authorization": "Bearer anything"}
        response = (
            request(path, json=body, headers=headers)
            if body is not None
            else request(path, headers=headers)
        )
        assert response.status_code == 401, (method, path)


def test_management_token_from_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLMPROXY_MANAGEMENT_TOKEN", "env-injected-token")
    app = create_app(
        config=ConfigStore(directory=tmp_path), secrets=SecretsStore(directory=tmp_path)
    )
    client = TestClient(app)
    assert client.get("/api/v1/providers").status_code == 401
    response = client.get(
        "/api/v1/providers", headers={"Authorization": "Bearer env-injected-token"}
    )
    assert response.status_code == 200


# --- REQ-001: provider register / unregister / list --------------------------------


def test_provider_register_list_unregister(environment) -> None:
    client = environment.client
    headers = _operator()
    created = client.post(
        "/api/v1/providers",
        headers=headers,
        json={
            "type": "vllm",
            "name": "Backend A",
            "base_url": "http://a.example",
            "credential": PROVIDER_CREDENTIAL,
        },
    )
    assert created.status_code == 201
    provider = created.json()
    assert provider["type"] == "vllm"
    assert provider["credential_set"] is True
    # HARD-003: the credential never appears in any response.
    assert PROVIDER_CREDENTIAL not in created.text
    assert "credential" not in provider  # only credential_set, never the value

    listed = client.get("/api/v1/providers", headers=headers).json()
    assert [entry["id"] for entry in listed] == [provider["id"]]
    assert PROVIDER_CREDENTIAL not in json.dumps(listed)

    removed = client.delete(f"/api/v1/providers/{provider['id']}", headers=headers)
    assert removed.status_code == 204
    assert client.get("/api/v1/providers", headers=headers).json() == []
    # The credential was cascade-deleted from the SecretsStore.
    assert environment.secrets.get_credential(provider["id"]) is None
    assert client.delete(f"/api/v1/providers/{provider['id']}", headers=headers).status_code == 404


def test_provider_without_credential_reports_credential_set_false(environment) -> None:
    provider = _register_provider(environment.client, _operator())
    assert provider["credential_set"] is False


def test_provider_credential_can_be_set_replaced_and_removed(
    environment, caplog: pytest.LogCaptureFixture
) -> None:
    """Task #0068: credential lifecycle without removing provider or models."""
    client = environment.client
    headers = _operator()
    provider = _register_provider(client, headers)
    path = f"/api/v1/providers/{provider['id']}/credential"
    first = "first-provider-credential-0068"
    second = "replacement-provider-credential-0068"

    with caplog.at_level(logging.DEBUG):
        created = client.put(path, headers=headers, json={"credential": first})
        assert created.status_code == 200, created.text
        assert created.json()["credential_set"] is True
        assert "credential" not in created.json()
        assert first not in created.text
        assert environment.secrets.get_credential(provider["id"]) == first

        replaced = client.put(path, headers=headers, json={"credential": second})
        assert replaced.status_code == 200, replaced.text
        assert second not in replaced.text
        assert environment.secrets.get_credential(provider["id"]) == second
        scan = client.post(
            f"/api/v1/providers/{provider['id']}/models/scan", headers=headers
        )
        assert scan.status_code == 200, scan.text
        assert any(
            entry["authorization"] == f"Bearer {second}"
            for entry in environment.captured
        )

        blank = client.put(path, headers=headers, json={"credential": "  \t "})
        assert blank.status_code == 422
        assert environment.secrets.get_credential(provider["id"]) == second

        removed = client.delete(path, headers=headers)
        assert removed.status_code == 204
        assert environment.secrets.get_credential(provider["id"]) is None
        assert client.delete(path, headers=headers).status_code == 204

    listed = client.get("/api/v1/providers", headers=headers).json()
    assert listed[0]["id"] == provider["id"]
    assert listed[0]["credential_set"] is False
    models = client.get(
        f"/api/v1/providers/{provider['id']}/models", headers=headers
    ).json()
    assert len(models) == 2
    assert first not in caplog.text
    assert second not in caplog.text


def test_provider_credential_unknown_provider(environment) -> None:
    client = environment.client
    headers = _operator()
    path = "/api/v1/providers/ghost/credential"
    assert client.put(path, headers=headers, json={"credential": "secret"}).status_code == 404
    assert client.delete(path, headers=headers).status_code == 404


def test_provider_registration_validation(environment) -> None:
    client = environment.client
    unknown_type = client.post(
        "/api/v1/providers",
        headers=_operator(),
        json={"type": "nope", "name": "X", "base_url": "http://x.example"},
    )
    assert unknown_type.status_code == 400
    bad_url = client.post(
        "/api/v1/providers",
        headers=_operator(),
        json={"type": "vllm", "name": "X", "base_url": "ftp://x.example"},
    )
    assert bad_url.status_code == 422


# --- REQ-002: model scan / list / manual parameters --------------------------------


def test_scan_list_and_manual_parameters(environment) -> None:
    client = environment.client
    headers = _operator()
    provider = _register_provider(client, headers, credential=PROVIDER_CREDENTIAL)

    scanned = client.post(f"/api/v1/providers/{provider['id']}/models/scan", headers=headers)
    assert scanned.status_code == 200
    results = {entry["model"]["model_id"]: entry for entry in scanned.json()}
    assert set(results) == {"meta-model", "plain-model"}
    # Auto-detected parameter from the stub metadata.
    assert results["meta-model"]["auto_detected"] is True
    assert results["meta-model"]["model"]["context_limit"] == 4096
    assert results["meta-model"]["detected_fields"] == ["context_limit"]
    # Manual path: nothing exposed, the fields are listed for selection.
    assert results["plain-model"]["auto_detected"] is False
    assert results["plain-model"]["missing_fields"]
    # The scan carried the registered credential upstream (server-side, HARD-001).
    assert any(
        entry["authorization"] == f"Bearer {PROVIDER_CREDENTIAL}"
        for entry in environment.captured
    )
    assert PROVIDER_CREDENTIAL not in scanned.text

    models = client.get(f"/api/v1/providers/{provider['id']}/models", headers=headers).json()
    assert {model["model_id"] for model in models} == {"meta-model", "plain-model"}
    assert models[0]["ref"].startswith(f"{provider['id']}/")

    patched = client.patch(
        f"/api/v1/providers/{provider['id']}/models/plain-model",
        headers=headers,
        json={
            "input_modalities": ["text", "image"],
            "output_modalities": ["text"],
            "attachment": True,
            "context_limit": 2048,
        },
    )
    assert patched.status_code == 200
    body = patched.json()
    assert body["auto_detected"] is False
    assert body["input_modalities"] == ["text", "image"]
    assert body["attachment"] is True
    assert body["context_limit"] == 2048


def test_model_and_provider_not_found(environment) -> None:
    client = environment.client
    headers = _operator()
    provider = _register_provider(client, headers)
    assert client.get("/api/v1/providers/ghost/models", headers=headers).status_code == 404
    assert (
        client.post("/api/v1/providers/ghost/models/scan", headers=headers).status_code == 404
    )
    ghost_model = client.patch(
        f"/api/v1/providers/{provider['id']}/models/ghost", headers=headers, json={}
    )
    assert ghost_model.status_code == 404


def test_set_and_list_model_aliases(environment) -> None:
    # Task #0032: operator-defined aliases round-trip through the
    # management API and are listed with the model.
    client = environment.client
    headers = _operator()
    provider = _register_provider(client, headers)
    client.post(f"/api/v1/providers/{provider['id']}/models/scan", headers=headers)

    patched = client.patch(
        f"/api/v1/providers/{provider['id']}/models/plain-model",
        headers=headers,
        json={"aliases": ["fast", "quick"]},
    )
    assert patched.status_code == 200
    assert patched.json()["aliases"] == ["fast", "quick"]

    models = client.get(f"/api/v1/providers/{provider['id']}/models", headers=headers).json()
    by_id = {model["model_id"]: model for model in models}
    assert by_id["plain-model"]["aliases"] == ["fast", "quick"]
    assert by_id["meta-model"]["aliases"] == []

    # An alias with "/" would look like a full reference - rejected 422.
    bad = client.patch(
        f"/api/v1/providers/{provider['id']}/models/plain-model",
        headers=headers,
        json={"aliases": ["p/m"]},
    )
    assert bad.status_code == 422


def test_scan_unreachable_provider_answers_502(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="upstream failure body")

    config = ConfigStore(directory=tmp_path)
    secrets = SecretsStore(directory=tmp_path)
    app = create_app(
        config=config,
        secrets=secrets,
        client_factory=lambda: httpx.Client(transport=httpx.MockTransport(handler)),
        management_token=MANAGEMENT_TOKEN,
    )
    client = TestClient(app)
    provider = _register_provider(client, _operator(), credential=PROVIDER_CREDENTIAL)
    response = client.post(
        f"/api/v1/providers/{provider['id']}/models/scan", headers=_operator()
    )
    assert response.status_code == 502
    # HARD-003: no credential and no response body in the error message.
    assert PROVIDER_CREDENTIAL not in response.text
    assert "upstream failure body" not in response.text


# --- REQ-004: account CRUD + provider/model selection -------------------------------


def test_account_crud_and_selection(environment) -> None:
    client = environment.client
    headers = _operator()
    provider = _register_provider(client, headers, provider_type="vllm")

    created = client.post(
        "/api/v1/accounts",
        headers=headers,
        json={
            "name": "team-a",
            "provider_ids": [provider["id"]],
            "model_refs": [f"{provider['id']}/llama3"],
        },
    )
    assert created.status_code == 201
    account = created.json()
    assert account["name"] == "team-a"
    assert account["provider_ids"] == [provider["id"]]

    listed = client.get("/api/v1/accounts", headers=headers).json()
    assert [entry["id"] for entry in listed] == [account["id"]]

    fetched = client.get(f"/api/v1/accounts/{account['id']}", headers=headers)
    assert fetched.status_code == 200
    assert fetched.json()["model_refs"] == [f"{provider['id']}/llama3"]

    # Selection update: a list replaces the field; null keeps the current value.
    updated = client.put(
        f"/api/v1/accounts/{account['id']}/selection",
        headers=headers,
        json={"provider_ids": [provider["id"]], "model_refs": None},
    )
    assert updated.status_code == 200
    assert updated.json()["model_refs"] == [f"{provider['id']}/llama3"]  # null keeps
    assert updated.json()["provider_ids"] == [provider["id"]]
    cleared = client.put(
        f"/api/v1/accounts/{account['id']}/selection",
        headers=headers,
        json={"provider_ids": [provider["id"]], "model_refs": []},
    )
    assert cleared.status_code == 200
    assert cleared.json()["model_refs"] == []  # explicit empty list clears

    # Unknown provider in the selection -> 400 (validated at the boundary).
    bad_selection = client.put(
        f"/api/v1/accounts/{account['id']}/selection",
        headers=headers,
        json={"provider_ids": ["ghost"]},
    )
    assert bad_selection.status_code == 400
    bad_create = client.post(
        "/api/v1/accounts",
        headers=headers,
        json={"name": "x", "provider_ids": ["ghost"]},
    )
    assert bad_create.status_code == 400

    # Unknown account -> 404 everywhere.
    assert client.get("/api/v1/accounts/ghost", headers=headers).status_code == 404
    assert (
        client.put("/api/v1/accounts/ghost/selection", headers=headers, json={}).status_code
        == 404
    )
    assert client.delete("/api/v1/accounts/ghost", headers=headers).status_code == 404

    removed = client.delete(f"/api/v1/accounts/{account['id']}", headers=headers)
    assert removed.status_code == 204
    assert client.get(f"/api/v1/accounts/{account['id']}", headers=headers).status_code == 404


def test_account_default_model_selection(environment) -> None:
    """Task #0051: the account default model over the management API.

    An explicit reference sets the default (unreachable -> 400), an
    explicit null clears it, an omitted field keeps the current default
    (and a default the new selection makes unreachable is dropped -
    fail secure).
    """
    client = environment.client
    headers = _operator()
    provider = _register_provider(client, headers, provider_type="vllm")
    created = client.post(
        "/api/v1/accounts",
        headers=headers,
        json={
            "name": "team-dm",
            "provider_ids": [provider["id"]],
            "model_refs": [f"{provider['id']}/llama3", f"{provider['id']}/qwen3"],
        },
    )
    assert created.status_code == 201
    account = created.json()
    assert account["default_model"] is None  # no default until the operator picks one
    url = f"/api/v1/accounts/{account['id']}/selection"

    # An explicit reachable reference sets the default.
    updated = client.put(
        url, headers=headers, json={"default_model": f"{provider['id']}/qwen3"}
    )
    assert updated.status_code == 200
    assert updated.json()["default_model"] == f"{provider['id']}/qwen3"

    # An unreachable default is rejected at the boundary (400).
    bad = client.put(url, headers=headers, json={"default_model": f"{provider['id']}/ghost"})
    assert bad.status_code == 400
    assert "not reachable" in bad.json()["detail"]
    # A malformed reference is rejected too.
    malformed = client.put(url, headers=headers, json={"default_model": "no-slash"})
    assert malformed.status_code == 400

    # An omitted field keeps the current default (this update only touched
    # provider_ids -> the default is unchanged).
    kept = client.put(url, headers=headers, json={"provider_ids": [provider["id"]]})
    assert kept.status_code == 200
    assert kept.json()["default_model"] == f"{provider['id']}/qwen3"

    # An explicit null clears the default; an empty string clears it too.
    cleared = client.put(url, headers=headers, json={"default_model": None})
    assert cleared.status_code == 200
    assert cleared.json()["default_model"] is None
    client.put(url, headers=headers, json={"default_model": f"{provider['id']}/llama3"})
    cleared_empty = client.put(url, headers=headers, json={"default_model": ""})
    assert cleared_empty.status_code == 200
    assert cleared_empty.json()["default_model"] is None

    # Fail secure: a selection change that makes the current default
    # unreachable drops it (the field was not mentioned in the update).
    client.put(url, headers=headers, json={"default_model": f"{provider['id']}/qwen3"})
    dropped = client.put(
        url,
        headers=headers,
        json={"provider_ids": [provider["id"]], "model_refs": [f"{provider['id']}/llama3"]},
    )
    assert dropped.status_code == 200
    assert dropped.json()["default_model"] is None


# --- Task #0044 (ADR-0005): account alias bindings via the selection endpoint ------


def test_account_alias_targets_selection_round_trip(environment) -> None:
    client = environment.client
    headers = _operator()
    provider = _register_provider(client, headers, provider_type="vllm")
    account = _create_account(client, headers)
    target = f"{provider['id']}/llama3"

    # Explicit alias_targets REPLACE the bindings; the response carries them.
    updated = client.put(
        f"/api/v1/accounts/{account['id']}/selection",
        headers=headers,
        json={"provider_ids": [provider["id"]], "alias_targets": {"coder": target}},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["alias_targets"] == {"coder": target}

    # The listing carries the binding too (AccountPublic.alias_targets).
    listed = client.get("/api/v1/accounts", headers=headers).json()
    assert listed[0]["alias_targets"] == {"coder": target}

    # null keeps the current bindings (still reachable under the selection).
    kept = client.put(
        f"/api/v1/accounts/{account['id']}/selection",
        headers=headers,
        json={"alias_targets": None},
    )
    assert kept.status_code == 200
    assert kept.json()["alias_targets"] == {"coder": target}

    # A binding outside the new selection -> 400 (validated at the boundary).
    bad = client.put(
        f"/api/v1/accounts/{account['id']}/selection",
        headers=headers,
        json={"provider_ids": [], "alias_targets": {"coder": target}},
    )
    assert bad.status_code == 400

    # A malformed binding (no <provider_id>/<model_id>) -> 400.
    malformed = client.put(
        f"/api/v1/accounts/{account['id']}/selection",
        headers=headers,
        json={"provider_ids": [provider["id"]], "alias_targets": {"coder": "no-slash"}},
    )
    assert malformed.status_code == 400

    # A selection change without alias_targets DROPS the unreachable ones.
    dropped = client.put(
        f"/api/v1/accounts/{account['id']}/selection",
        headers=headers,
        json={"provider_ids": []},
    )
    assert dropped.status_code == 200
    assert dropped.json()["alias_targets"] == {}


# --- REQ-003/REQ-004: proxy key add / revoke / list, one-time delivery --------------


def test_key_add_list_revoke_one_time_delivery(environment) -> None:
    client = environment.client
    headers = _operator()
    account = _create_account(client, headers)

    created = client.post(
        "/api/v1/keys", headers=headers, json={"account_id": account["id"], "label": "client-a"}
    )
    assert created.status_code == 201
    record = created.json()
    plaintext = record["api_key"]
    # One-time delivery: a high-entropy key in the creation response ...
    assert len(plaintext) >= 32
    # ... never in the listing (not even the hash).
    records = client.get("/api/v1/keys", headers=headers).json()
    assert len(records) == 1
    assert records[0]["key_id"] == record["key_id"]
    assert "api_key" not in records[0]
    assert "key_hash" not in json.dumps(records)
    assert plaintext not in json.dumps(records)

    # The delivered key authenticates on the proxy surface.
    proxy_call = client.get("/v1/models", headers={"Authorization": f"Bearer {plaintext}"})
    assert proxy_call.status_code == 200

    # Account filter.
    assert client.get("/api/v1/keys", headers=headers, params={"account": "ghost"}).json() == []
    filtered = client.get(
        "/api/v1/keys", headers=headers, params={"account": account["id"]}
    ).json()
    assert [entry["key_id"] for entry in filtered] == [record["key_id"]]

    # Revoke: 204, then 404, and the key stops authenticating.
    assert (
        client.delete(f"/api/v1/keys/{record['key_id']}", headers=headers).status_code == 204
    )
    assert (
        client.delete(f"/api/v1/keys/{record['key_id']}", headers=headers).status_code == 404
    )
    revoked = client.get("/v1/models", headers={"Authorization": f"Bearer {plaintext}"})
    assert revoked.status_code == 401


def test_operator_supplied_key_and_duplicate(environment) -> None:
    client = environment.client
    headers = _operator()
    account = _create_account(client, headers)
    created = client.post(
        "/api/v1/keys",
        headers=headers,
        json={"account_id": account["id"], "key": OPERATOR_KEY, "label": "ops"},
    )
    assert created.status_code == 201
    # The operator-supplied key is delivered exactly once, here.
    assert created.json()["api_key"] == OPERATOR_KEY
    duplicate = client.post(
        "/api/v1/keys", headers=headers, json={"account_id": account["id"], "key": OPERATOR_KEY}
    )
    assert duplicate.status_code == 409
    assert OPERATOR_KEY not in duplicate.text
    unknown_account = client.post(
        "/api/v1/keys", headers=headers, json={"account_id": "ghost"}
    )
    assert unknown_account.status_code == 404


def test_account_removal_revokes_its_keys(environment) -> None:
    client = environment.client
    headers = _operator()
    account = _create_account(client, headers)
    record = client.post(
        "/api/v1/keys", headers=headers, json={"account_id": account["id"]}
    ).json()
    plaintext = record["api_key"]
    removed = client.delete(f"/api/v1/accounts/{account['id']}", headers=headers)
    assert removed.status_code == 204
    keys = client.get(
        "/api/v1/keys", headers=headers, params={"account": account["id"]}
    ).json()
    assert keys == []
    revoked = client.get("/v1/models", headers={"Authorization": f"Bearer {plaintext}"})
    assert revoked.status_code == 401


# --- HARD-003 / REQ-100: nothing secret reaches responses or logs --------------------


def test_no_secret_in_management_responses_or_logs(
    environment, caplog: pytest.LogCaptureFixture
) -> None:
    client = environment.client
    headers = _operator()
    plaintexts: list[str] = []
    with caplog.at_level(logging.DEBUG):
        provider = _register_provider(client, headers, credential=PROVIDER_CREDENTIAL)
        scan_response = client.post(
            f"/api/v1/providers/{provider['id']}/models/scan", headers=headers
        )
        assert PROVIDER_CREDENTIAL not in scan_response.text
        client.patch(
            f"/api/v1/providers/{provider['id']}/models/plain-model",
            headers=headers,
            json={"context_limit": 1024},
        )
        account = _create_account(client, headers)
        generated = client.post(
            "/api/v1/keys", headers=headers, json={"account_id": account["id"]}
        )
        plaintexts.append(generated.json()["api_key"])
        supplied = client.post(
            "/api/v1/keys",
            headers=headers,
            json={"account_id": account["id"], "key": OPERATOR_KEY},
        )
        plaintexts.append(supplied.json()["api_key"])
        keys_listing = client.get("/api/v1/keys", headers=headers)
        assert OPERATOR_KEY not in keys_listing.text
        assert plaintexts[0] not in keys_listing.text
        client.get("/api/v1/accounts", headers=headers)
        client.get("/api/v1/providers", headers=headers)
    logs = caplog.text
    assert PROVIDER_CREDENTIAL not in logs
    assert MANAGEMENT_TOKEN not in logs
    for plaintext in plaintexts:
        assert plaintext not in logs
    assert OPERATOR_KEY not in logs
