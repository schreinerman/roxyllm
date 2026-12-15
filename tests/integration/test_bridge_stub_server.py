"""End-to-end tests: proxy + real bridge CLI + stub local provider (Task #0015).

The full production topology runs for real:

- a ``ThreadingHTTPServer`` on 127.0.0.1 plays the LOCAL LLM provider
  (behind "NAT" - only the bridge can reach it);
- a real ``uvicorn`` server hosts the proxy app on 127.0.0.1;
- a real ``run_bridge`` session (the ``llm-proxy-bridge`` code path, with
  the ``websockets`` client) connects OUTBOUND with the bridge token and
  relays requests in a background thread.

This proves over real sockets and real threads:

- the hello registers the bridge provider and the management API reports
  it online with its local URL;
- a model scan and a chat completion travel THROUGH the bridge; the local
  provider receives neither the proxy key nor the bridge token
  (HARD-001, HARD-003);
- account scoping holds for bridge providers (HARD-004);
- revoking the token takes a live bridge offline immediately: the next
  request answers 503 and the CLI's reconnect is rejected (4401).
"""

from __future__ import annotations

import asyncio
import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest
import uvicorn
from fastapi.testclient import TestClient

from llmproxy.accounts import AccountService
from llmproxy.bridge.cli import run_bridge
from llmproxy.bridge.service import BridgeService, bridge_provider_id
from llmproxy.proxy.server import create_app
from llmproxy.storage.store import ConfigStore, SecretsStore

MGMT_TOKEN = "management-token-bridge-e2e-012345"


# --- Stub LOCAL provider (the machine the bridge runs on) ---------------------------------


class StubLocalProviderHandler(BaseHTTPRequestHandler):
    """OpenAI-compatible stub: records everything it receives."""

    server_version = "llmproxy-stub-local/1.0"

    def do_GET(self) -> None:  # noqa: N802 - http.server naming
        self._record(body=None)
        if self.path == "/v1/models":
            payload = json.dumps({"data": [{"id": "local-model"}, {"id": "other-model"}]}).encode()
        else:
            payload = json.dumps({}).encode()
        self._answer(200, payload)

    def do_POST(self) -> None:  # noqa: N802 - http.server naming
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length)
        body = json.loads(raw or b"{}")
        self._record(body=body)
        payload = json.dumps(
            {"id": "chatcmpl-local", "object": "chat.completion", "model": body.get("model")}
        ).encode()
        self._answer(200, payload)

    def _record(self, body: dict | None) -> None:
        server: StubLocalProviderServer = self.server
        server.received.append(
            {
                "path": self.path,
                "authorization": self.headers.get("Authorization"),
                "all_headers": dict(self.headers),
                "body": body,
            }
        )

    def _answer(self, status: int, payload: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, fmt: str, *fmt_args: object) -> None:
        # Keep pytest output clean.
        pass


class StubLocalProviderServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), StubLocalProviderHandler)  # type: ignore[arg-type]
        self.received: list[dict] = []

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"


@pytest.fixture()
def stub_local():
    server = StubLocalProviderServer()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()


# --- End-to-end environment ------------------------------------------------------------------


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _wait_until(predicate, timeout: float, message: str) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.05)
    raise AssertionError(message)


@pytest.fixture()
def bridge_env(tmp_path: Path, stub_local: StubLocalProviderServer):
    """Proxy (uvicorn thread) + bridge token + live bridge CLI session.

    The fixture waits until the bridge connected and its provider record
    exists, scans the local models through the bridge, and creates one
    account + proxy key selecting ``<provider>/local-model``.
    """
    config = ConfigStore(directory=tmp_path)
    secrets = SecretsStore(directory=tmp_path)
    app = create_app(config=config, secrets=secrets, management_token=MGMT_TOKEN)

    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    )
    uvicorn_thread = threading.Thread(target=server.run, daemon=True)
    uvicorn_thread.start()
    _wait_until(lambda: server.started, 15, "the proxy server did not start")

    bridge_service = BridgeService(config)
    record, token = bridge_service.create_token(label="laptop")
    provider_id = bridge_provider_id(record.token_id)

    stop = threading.Event()
    exit_codes: dict[str, int] = {}

    def _run_bridge() -> None:
        exit_codes["value"] = asyncio.run(
            run_bridge(
                proxy_url=f"http://127.0.0.1:{port}",
                token=token,
                provider_url=stub_local.base_url,
                name="Local Laptop",
                should_stop=stop.is_set,
            )
        )

    bridge_thread = threading.Thread(target=_run_bridge, daemon=True)
    bridge_thread.start()
    _wait_until(
        lambda: config.get_provider(provider_id) is not None,
        15,
        "the bridge did not connect and register its provider",
    )

    # Scan the local models THROUGH the bridge (operator surface).
    client = TestClient(app)
    scan = client.post(
        f"/api/v1/providers/{provider_id}/models/scan",
        headers={"Authorization": f"Bearer {MGMT_TOKEN}"},
    )
    assert scan.status_code == 200, scan.text
    assert {"local-model", "other-model"} <= {
        entry["model"]["model_id"] for entry in scan.json()
    }

    accounts = AccountService(config)
    account = accounts.create_account(
        "team-laptop",
        provider_ids=[provider_id],
        model_refs=[f"{provider_id}/local-model"],
    )
    key = accounts.create_proxy_key(account.id, label="client-laptop")

    yield SimpleNamespace(
        client=client,
        config=config,
        app=app,
        stub_local=stub_local,
        record=record,
        token=token,
        provider_id=provider_id,
        key=key,
        bridge_thread=bridge_thread,
        stop=stop,
        exit_codes=exit_codes,
    )

    stop.set()
    app.state.bridge_registry.disconnect(record.token_id)
    bridge_thread.join(timeout=10)
    server.should_exit = True
    uvicorn_thread.join(timeout=10)


def _bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def _operator() -> dict[str, str]:
    return {"Authorization": f"Bearer {MGMT_TOKEN}"}


def _chat(bridge_env, key: str):
    return bridge_env.client.post(
        "/v1/chat/completions",
        headers=_bearer(key),
        json={
            "model": f"{bridge_env.provider_id}/local-model",
            "messages": [{"role": "user", "content": "hi"}],
        },
    )


# --- Tests ------------------------------------------------------------------------------------


def test_bridge_provider_is_registered_and_online(bridge_env) -> None:
    provider = bridge_env.config.get_provider(bridge_env.provider_id)
    assert provider is not None
    assert provider.type == "bridge"
    assert provider.name == "Local Laptop"
    assert provider.base_url == bridge_env.stub_local.base_url

    listing = bridge_env.client.get("/api/v1/bridges", headers=_operator()).json()
    entry = next(item for item in listing if item["token_id"] == bridge_env.record.token_id)
    assert entry["online"] is True
    assert entry["provider_url"] == bridge_env.stub_local.base_url
    # The listing never contains token material (no plaintext, no hash).
    assert bridge_env.token not in json.dumps(entry)
    assert bridge_env.record.token_hash not in json.dumps(entry)


def test_chat_completion_travels_through_the_bridge(bridge_env) -> None:
    response = _chat(bridge_env, bridge_env.key)
    assert response.status_code == 200, response.text
    assert response.json()["model"] == "local-model"

    chat_calls = [
        call
        for call in bridge_env.stub_local.received
        if call["path"] == "/v1/chat/completions"
    ]
    assert chat_calls, "the chat request never reached the local provider"
    call = chat_calls[-1]
    assert call["body"]["model"] == "local-model"
    # HARD-001 / HARD-003: neither the client proxy key nor the bridge token
    # (nor its hash) travels through the bridge to the local provider.
    blob = json.dumps({"headers": call["all_headers"], "body": call["body"]})
    assert bridge_env.key not in blob
    assert bridge_env.token not in blob
    assert bridge_env.record.token_hash not in blob
    # A bridge provider has no stored credential: nothing to leak upstream.
    assert call["authorization"] is None


def test_models_endpoint_lists_scanned_local_models(bridge_env) -> None:
    view = bridge_env.client.get("/v1/models", headers=_bearer(bridge_env.key)).json()
    ids = {entry["id"] for entry in view["data"]}
    assert ids == {f"{bridge_env.provider_id}/local-model"}


def test_model_outside_account_selection_is_forbidden(bridge_env) -> None:
    accounts = AccountService(bridge_env.config)
    other_account = accounts.create_account("team-other")
    other_key = accounts.create_proxy_key(other_account.id, label="client-other")
    assert _chat(bridge_env, other_key).status_code == 403


def test_revoke_takes_a_live_bridge_offline(bridge_env) -> None:
    # Sanity: the bridge serves while its token is active.
    assert _chat(bridge_env, bridge_env.key).status_code == 200

    revoked = bridge_env.client.delete(
        f"/api/v1/bridges/{bridge_env.record.token_id}", headers=_operator()
    )
    assert revoked.status_code == 204
    # Revoking twice: the second one is a 404.
    assert (
        bridge_env.client.delete(
            f"/api/v1/bridges/{bridge_env.record.token_id}", headers=_operator()
        ).status_code
        == 404
    )

    # The provider record survives the revocation ...
    assert bridge_env.config.get_provider(bridge_env.provider_id) is not None
    # ... but the bridge is offline: the next request answers 503.
    assert _chat(bridge_env, bridge_env.key).status_code == 503

    # The revoked token is gone from the listing (revocation removes the
    # record, like proxy keys - no token material is kept).
    listing = bridge_env.client.get("/api/v1/bridges", headers=_operator()).json()
    assert all(item["token_id"] != bridge_env.record.token_id for item in listing)

    # The CLI's reconnect with the revoked token is rejected: it exits with
    # code 1 instead of retrying forever.
    _wait_until(
        lambda: bridge_env.exit_codes.get("value") == 1,
        15,
        "the bridge CLI did not give up after the token was revoked",
    )
    assert not bridge_env.bridge_thread.is_alive()
