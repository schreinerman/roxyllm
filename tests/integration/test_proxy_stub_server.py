"""End-to-end tests: proxy server + real stub provider over HTTP (REQ-003, REQ-004).

A real ``ThreadingHTTPServer`` on 127.0.0.1 (random free port) plays the
LLM provider; the proxy app runs in-process via ``TestClient``. This proves
the full security boundary over real HTTP:

- two keys map to two accounts with different selections; each key sees
  only its account's models (REQ-004 verification of REQUIREMENT.md);
- an authenticated request arrives at the provider with the registered
  provider credential and WITHOUT the client's proxy key (REQ-003 /
  HARD-001 verification);
- a model outside the account's selection is not reachable (HARD-004);
- missing/wrong proxy keys are rejected (REQ-003 verification).
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from llmproxy.accounts import AccountService
from llmproxy.providers import ProviderRegistry
from llmproxy.proxy.server import create_app
from llmproxy.storage.models import ModelInfo
from llmproxy.storage.store import ConfigStore, SecretsStore

PROVIDER_CREDENTIAL = "stub-provider-credential-42"


class StubProviderHandler(BaseHTTPRequestHandler):
    """OpenAI-compatible stub: records what it receives, answers completions."""

    server_version = "llmproxy-stub-provider/1.0"

    def do_POST(self) -> None:  # noqa: N802 - http.server naming
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length)
        server: StubProviderServer = self.server
        server.received.append(
            {
                "path": self.path,
                "authorization": self.headers.get("Authorization"),
                "body": json.loads(raw or b"{}"),
                "all_headers": dict(self.headers),
            }
        )
        body = json.loads(raw or b"{}")
        payload = json.dumps(
            {"id": "chatcmpl-stub", "object": "chat.completion", "model": body.get("model")}
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, fmt: str, *fmt_args: object) -> None:
        # Keep pytest output clean.
        pass


class StubProviderServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), StubProviderHandler)  # type: ignore[arg-type]
        self.received: list[dict] = []

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"


@pytest.fixture()
def stub_provider():
    server = StubProviderServer()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()


@pytest.fixture()
def proxy(tmp_path: Path, stub_provider: StubProviderServer):
    """Proxy app + two keys/accounts in front of the stub provider.

    Returns ``(client, key_a, key_b, provider_a, provider_b)``:
    account A selects provider A + one explicit model; account B gets all
    models of provider B only.
    """
    config = ConfigStore(directory=tmp_path)
    secrets = SecretsStore(directory=tmp_path)
    registry = ProviderRegistry(config, secrets)
    provider_a = registry.register(
        type="vllm",
        name="Stub A",
        base_url=stub_provider.base_url,
        credential=PROVIDER_CREDENTIAL,
    )
    provider_b = registry.register(
        type="ollama", name="Stub B", base_url=stub_provider.base_url
    )
    config.upsert_model(ModelInfo(provider_id=provider_a.id, model_id="llama3"))
    config.upsert_model(ModelInfo(provider_id=provider_a.id, model_id="qwen3"))
    config.upsert_model(ModelInfo(provider_id=provider_b.id, model_id="mistral"))

    accounts = AccountService(config)
    account_a = accounts.create_account(
        "team-a", provider_ids=[provider_a.id], model_refs=[f"{provider_a.id}/llama3"]
    )
    account_b = accounts.create_account("team-b", provider_ids=[provider_b.id])
    key_a = accounts.create_proxy_key(account_a.id, label="client-a")
    key_b = accounts.create_proxy_key(account_b.id, label="client-b")

    app = create_app(config=config, secrets=secrets)
    return TestClient(app), key_a, key_b, provider_a, provider_b


def _bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


# --- REQ-003 verification: credential isolation over real HTTP --------------------


def test_request_arrives_with_provider_credential_and_without_client_key(
    proxy, stub_provider: StubProviderServer
) -> None:
    client, key_a, _, provider_a, _ = proxy
    response = client.post(
        "/v1/chat/completions",
        headers=_bearer(key_a),
        json={"model": f"{provider_a.id}/llama3", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert response.status_code == 200
    assert response.json()["model"] == "llama3"

    assert len(stub_provider.received) == 1
    seen = stub_provider.received[0]
    assert seen["path"] == "/v1/chat/completions"
    # The registered provider credential went upstream ...
    assert seen["authorization"] == f"Bearer {PROVIDER_CREDENTIAL}"
    # ... the client's proxy key never did (HARD-001), in any header or body.
    assert key_a not in json.dumps(seen["all_headers"])
    assert key_a not in json.dumps(seen["body"])


def test_missing_and_wrong_proxy_keys_are_rejected(
    proxy, stub_provider: StubProviderServer
) -> None:
    client, key_a, _, provider_a, _ = proxy
    missing = client.post("/v1/chat/completions", json={"model": f"{provider_a.id}/llama3"})
    assert missing.status_code == 401
    assert client.get(
        "/v1/models", headers=_bearer("wrong-key")
    ).status_code == 401
    # The rejected requests never reached the provider.
    assert stub_provider.received == []
    # Sanity: the valid key does reach it.
    assert (
        client.post(
            "/v1/chat/completions",
            headers=_bearer(key_a),
            json={"model": f"{provider_a.id}/llama3"},
        ).status_code
        == 200
    )


# --- REQ-004 verification: two keys, two accounts, different selections ------------


def test_two_keys_see_different_account_views(proxy) -> None:
    client, key_a, key_b, provider_a, provider_b = proxy
    view_a = client.get("/v1/models", headers=_bearer(key_a)).json()
    view_b = client.get("/v1/models", headers=_bearer(key_b)).json()
    ids_a = {entry["id"] for entry in view_a["data"]}
    ids_b = {entry["id"] for entry in view_b["data"]}
    assert ids_a == {f"{provider_a.id}/llama3"}
    assert ids_b == {f"{provider_b.id}/mistral"}


def test_model_outside_account_selection_is_not_reachable_over_http(proxy) -> None:
    client, key_a, key_b, provider_a, provider_b = proxy
    # A model of provider A that is not in account A's selection.
    forbidden = client.post(
        "/v1/chat/completions",
        headers=_bearer(key_a),
        json={"model": f"{provider_a.id}/qwen3"},
    )
    assert forbidden.status_code == 403
    # Provider B's model with account A's key: also forbidden.
    forbidden_b = client.post(
        "/v1/chat/completions",
        headers=_bearer(key_a),
        json={"model": f"{provider_b.id}/mistral"},
    )
    assert forbidden_b.status_code == 403
    # Provider B's own key reaches provider B's model.
    allowed = client.post(
        "/v1/chat/completions",
        headers=_bearer(key_b),
        json={"model": f"{provider_b.id}/mistral"},
    )
    assert allowed.status_code == 200
