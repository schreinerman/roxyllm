"""Unit tests for the proxy HTTP surface (REQ-003, REQ-004, HARD-002).

Runs the real FastAPI app with ``TestClient`` (no port binding) against a
stub provider via ``httpx.MockTransport`` and proves:

- ``/health`` is the only unauthenticated endpoint (HARD-002);
- requests without/with a wrong proxy key are rejected with 401 +
  ``WWW-Authenticate: Bearer`` (REQ-003);
- ``/v1/models`` and ``/v1/chat/completions`` are scoped to the account
  bound to the key (REQ-004, HARD-004);
- the forwarded upstream call carries the registered provider credential
  and never the client key (HARD-001);
- no log output contains key material (REQ-100).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from roxyllm.accounts import AccountService
from roxyllm.providers import ProviderRegistry
from roxyllm.proxy.server import create_app
from roxyllm.storage.models import ModelInfo
from roxyllm.storage.store import ConfigStore, SecretsStore

PROVIDER_CREDENTIAL = "provider-secret-credential-98765"


@pytest.fixture()
def environment(tmp_path: Path):
    """Stores with two providers, two accounts, two keys; stub transport.

    Returns ``(client, key_a, key_b, provider_a, provider_b, captured)``
    where ``captured`` records every upstream request the stub saw.
    """
    config = ConfigStore(directory=tmp_path)
    secrets = SecretsStore(directory=tmp_path)
    registry = ProviderRegistry(config, secrets)
    provider_a = registry.register(
        type="vllm", name="Backend A", base_url="http://a.example",
        credential=PROVIDER_CREDENTIAL,
    )
    provider_b = registry.register(
        type="ollama", name="Backend B", base_url="http://b.example",
        credential="credential-b",
    )
    config.upsert_model(ModelInfo(provider_id=provider_a.id, model_id="llama3"))
    config.upsert_model(ModelInfo(provider_id=provider_a.id, model_id="qwen3"))
    config.upsert_model(ModelInfo(provider_id=provider_b.id, model_id="mistral"))

    accounts = AccountService(config)
    account_a = accounts.create_account(
        "team-a", provider_ids=[provider_a.id], model_refs=[f"{provider_a.id}/llama3"]
    )
    account_b = accounts.create_account(
        "team-b", provider_ids=[provider_b.id]  # no model list: all models of B
    )
    key_a = accounts.create_proxy_key(account_a.id, label="client-a")
    key_b = accounts.create_proxy_key(account_b.id, label="client-b")

    captured: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(
            {
                "url": str(request.url),
                "authorization": request.headers.get("authorization"),
                "body": json.loads(request.content),
            }
        )
        return httpx.Response(200, json={"id": "chatcmpl-1", "object": "chat.completion"})

    app = create_app(
        config=config,
        secrets=secrets,
        client_factory=lambda: httpx.Client(transport=httpx.MockTransport(handler)),
    )
    client = TestClient(app)
    return client, key_a, key_b, provider_a, provider_b, captured


def _bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


# --- HARD-002: only /health is unauthenticated -----------------------------------


def test_health_needs_no_authentication(environment) -> None:
    client, *_ = environment
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_data_endpoints_reject_missing_or_wrong_proxy_key(environment) -> None:
    client, *_ = environment
    bad_headers = (
        {},
        _bearer("wrong-key"),
        {"Authorization": "Basic abc"},
        {"Authorization": "Bearer"},
    )
    for headers in bad_headers:
        assert client.get("/v1/models", headers=headers).status_code == 401
        assert client.get("/openconfig.json", headers=headers).status_code == 401
        assert (
            client.post("/v1/chat/completions", headers=headers, json={"model": "x/y"}).status_code
            == 401
        )


def test_rejection_answers_www_authenticate_challenge(environment) -> None:
    client, *_ = environment
    response = client.get("/v1/models")
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


# --- REQ-004 / HARD-004: account scoping -------------------------------------------


def test_models_list_is_scoped_to_the_account(environment) -> None:
    client, key_a, key_b, provider_a, provider_b, _ = environment
    view_a = client.get("/v1/models", headers=_bearer(key_a)).json()
    view_b = client.get("/v1/models", headers=_bearer(key_b)).json()
    ids_a = {entry["id"] for entry in view_a["data"]}
    ids_b = {entry["id"] for entry in view_b["data"]}
    # Account A: only the explicitly selected model of provider A.
    assert ids_a == {"llama3"}
    # Account B: all models of provider B, nothing of provider A.
    assert ids_b == {"mistral"}
    assert provider_a.id not in json.dumps(view_a)
    assert provider_b.id not in json.dumps(view_b)
    assert not (ids_a & ids_b)
    assert view_a["object"] == "list"


def test_chat_outside_account_selection_is_forbidden(environment) -> None:
    client, key_a, _, provider_a, *_ = environment
    # qwen3 belongs to provider A but is NOT in account A's model selection.
    response = client.post(
        "/v1/chat/completions",
        headers=_bearer(key_a),
        json={"model": f"{provider_a.id}/qwen3", "messages": []},
    )
    assert response.status_code == 403


# --- REQ-003 / HARD-001: forwarding with credential isolation ----------------------


def test_chat_forwards_with_registered_credential(environment) -> None:
    client, key_a, _, provider_a, _, captured = environment
    response = client.post(
        "/v1/chat/completions",
        headers=_bearer(key_a),
        json={"model": f"{provider_a.id}/llama3", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert response.status_code == 200
    assert response.json()["id"] == "chatcmpl-1"
    assert len(captured) == 1
    upstream = captured[0]
    # The registered provider credential went upstream ...
    assert upstream["authorization"] == f"Bearer {PROVIDER_CREDENTIAL}"
    assert upstream["url"] == "http://a.example/v1/chat/completions"
    # ... the model was rewritten ...
    assert upstream["body"]["model"] == "llama3"
    # ... and the client's proxy key never appears upstream (HARD-001).
    assert key_a not in json.dumps(upstream)


# --- Bare model id resolution (Task #0019, ADR-0004) --------------------------------


def test_chat_with_bare_model_id_resolves_within_the_account(environment) -> None:
    """HTTP surface: a bare model id resolves inside the account's selection.

    Account A selects provider A with model_refs=[A/llama3]; account B
    selects all of provider B. ``llama3``/``mistral`` resolve for their
    accounts; ``qwen3`` (outside A's model_refs) and ``llama3`` for B
    (provider A not selected) stay unreachable (HARD-004).
    """
    client, key_a, key_b, _, _, captured = environment
    # Account A: the bare id of its selected model resolves.
    response = client.post(
        "/v1/chat/completions",
        headers=_bearer(key_a),
        json={"model": "llama3", "messages": []},
    )
    assert response.status_code == 200
    assert captured[-1]["url"] == "http://a.example/v1/chat/completions"
    assert captured[-1]["body"]["model"] == "llama3"
    # qwen3 exists on provider A but is outside account A's model_refs.
    response = client.post(
        "/v1/chat/completions",
        headers=_bearer(key_a),
        json={"model": "qwen3", "messages": []},
    )
    assert response.status_code == 403
    # Account B: mistral (only model of its provider) resolves to B.
    response = client.post(
        "/v1/chat/completions",
        headers=_bearer(key_b),
        json={"model": "mistral", "messages": []},
    )
    assert response.status_code == 200
    assert captured[-1]["url"] == "http://b.example/v1/chat/completions"
    assert captured[-1]["body"]["model"] == "mistral"
    # llama3 lives on provider A only - outside account B's selection.
    response = client.post(
        "/v1/chat/completions",
        headers=_bearer(key_b),
        json={"model": "llama3", "messages": []},
    )
    assert response.status_code == 403


# --- REQ-100: nothing secret reaches the logs --------------------------------------


def test_no_log_output_contains_key_material(
    environment, caplog: pytest.LogCaptureFixture
) -> None:
    client, key_a, key_b, provider_a, *_ = environment
    with caplog.at_level(logging.DEBUG):
        client.get("/v1/models", headers=_bearer(key_a))
        client.post(
            "/v1/chat/completions",
            headers=_bearer(key_b),
            json={"model": f"{provider_a.id}/llama3"},
        )
    logs = caplog.text
    assert key_a not in logs
    assert key_b not in logs
    assert PROVIDER_CREDENTIAL not in logs


# --- Contract shape ----------------------------------------------------------------


def test_openapi_schema_remains_available_in_process(environment) -> None:
    client, *_ = environment
    # Task #0066: the HTTP documentation route is disabled; schema generation remains available.
    spec = client.app.openapi()
    assert {"/health", "/v1/models", "/v1/chat/completions"} <= set(spec["paths"])


def test_model_listing_exposes_aliases_and_default_and_routes_handles(tmp_path: Path) -> None:
    config = ConfigStore(directory=tmp_path)
    secrets = SecretsStore(directory=tmp_path)
    registry = ProviderRegistry(config, secrets)
    provider = registry.register(
        type="ollama",
        name="Backend A",
        base_url="http://a.example",
        credential=PROVIDER_CREDENTIAL,
    )
    config.upsert_model(
        ModelInfo(provider_id=provider.id, model_id="llama3", aliases=["coder"])
    )
    config.upsert_model(ModelInfo(provider_id=provider.id, model_id="qwen3"))
    accounts = AccountService(config)
    account = accounts.create_account("team", provider_ids=[provider.id])
    accounts.set_selection(account.id, default_model=f"{provider.id}/qwen3")
    key = accounts.create_proxy_key(account.id)
    captured: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content))
        return httpx.Response(200, json={"id": "chatcmpl-1"})

    client = TestClient(
        create_app(
            config=config,
            secrets=secrets,
            client_factory=lambda: httpx.Client(transport=httpx.MockTransport(handler)),
        )
    )
    headers = _bearer(key)
    view = client.get("/v1/models", headers=headers).json()
    by_id = {entry["id"]: entry for entry in view["data"]}

    assert view["default"] == "qwen3"
    assert by_id["coder"]["aliases"] == ["coder"]
    assert by_id["coder"]["name"] == "llama3 (alias: coder)"
    assert by_id["coder"]["default"] is False
    assert by_id["qwen3"]["default"] is True
    assert {entry["owned_by"] for entry in view["data"]} == {"roxyllm"}
    assert provider.id not in json.dumps(view)
    assert "Backend A" not in json.dumps(view)

    for name, upstream_model in (
        ("coder", "llama3"),
        ("roxyllm/qwen3", "qwen3"),
        ("Backend A/qwen3", "qwen3"),
    ):
        response = client.post(
            "/v1/chat/completions",
            headers=headers,
            json={"model": name, "messages": []},
        )
        assert response.status_code == 200
        assert captured[-1]["model"] == upstream_model

    export = client.get("/openconfig.json", headers=headers).json()
    assert export["model"] == "roxyllm/default"
    assert set(export["providers"]) == {"roxyllm"}
    exported_models = export["providers"]["roxyllm"]["models"]
    assert set(exported_models) == {"coder", "qwen3", "default"}
    assert exported_models["coder"]["modelID"] == "coder"
    assert exported_models["qwen3"]["modelID"] == "qwen3"
    assert exported_models["default"]["modelID"] == "qwen3"
