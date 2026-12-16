"""Stability of the forwarding path with multiple clients (Task #0048).

"When using multiple clients via RoxyLLM with one LLM Provider, the LLM
gets unstable at the clients" - root cause on the proxy side: every chat
completion opened and closed a FRESH ``httpx.Client`` (a fresh TCP
connection per request). The forwarder now uses ONE shared,
connection-pooled client (keep-alive, reuse across requests and
clients), created lazily under a lock.

These tests prove:

- the upstream client factory runs ONCE for any number of sequential or
  concurrent chat completions (connection reuse, no per-request churn);
- ``close()`` releases the shared client, the next request builds a new
  one, and ``close()`` is idempotent (optional cleanup hook);
- an explicitly injected ``client`` does not touch the shared client;
- bridge providers (Task #0015) keep their per-request relay clients -
  the shared-client change does not alter the bridge path.

Credential isolation (HARD-001) and redaction (HARD-003) are unchanged
and covered by ``test_forwarding.py``.
"""

from __future__ import annotations

import threading
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from roxyllm.accounts import AccountService
from roxyllm.bridge.service import BRIDGE_PROVIDER_TYPE
from roxyllm.providers import ProviderRegistry
from roxyllm.proxy.forwarding import RequestForwarder
from roxyllm.storage.models import Provider
from roxyllm.storage.store import ConfigStore, SecretsStore

PROVIDER_CREDENTIAL = "provider-secret-credential-48"


def _stub_handler(request: httpx.Request) -> httpx.Response:
    """Stateless OpenAI-shaped stub answer (thread-safe)."""
    return httpx.Response(
        200, json={"id": "chatcmpl-1", "model": "llama3", "object": "chat.completion"}
    )


class CountingFactory:
    """httpx client factory that counts how often it ran."""

    def __init__(self) -> None:
        self.calls = 0
        self._lock = threading.Lock()

    def __call__(self) -> httpx.Client:
        with self._lock:
            self.calls += 1
        return httpx.Client(transport=httpx.MockTransport(_stub_handler))


@pytest.fixture()
def environment(tmp_path: Path):
    """Registered vLLM provider + account, with a counting client factory."""
    config = ConfigStore(directory=tmp_path)
    secrets = SecretsStore(directory=tmp_path)
    registry = ProviderRegistry(config, secrets)
    provider = registry.register(
        type="vllm",
        name="Stub vLLM",
        base_url="http://provider.example",
        credential=PROVIDER_CREDENTIAL,
    )
    accounts = AccountService(config)
    account = accounts.create_account(
        "team-a", provider_ids=[provider.id], model_refs=[f"{provider.id}/llama3"]
    )
    factory = CountingFactory()
    forwarder = RequestForwarder(registry, client_factory=factory)
    body = {"model": f"{provider.id}/llama3", "messages": [{"role": "user", "content": "hi"}]}
    return SimpleNamespace(
        config=config,
        registry=registry,
        provider=provider,
        account=account,
        factory=factory,
        forwarder=forwarder,
        body=body,
    )


# --- Shared client across requests (Task #0048) ------------------------------------


def test_shared_client_created_once_across_sequential_requests(
    environment: SimpleNamespace,
) -> None:
    forwarder, body = environment.forwarder, environment.body
    first = forwarder.forward_chat(environment.account, body)
    second = forwarder.forward_chat(environment.account, body)
    assert first.status_code == 200
    assert second.status_code == 200
    # ONE client for both requests - no per-request connection churn.
    assert environment.factory.calls == 1


def test_concurrent_clients_share_one_client(environment: SimpleNamespace) -> None:
    """Many clients hitting the proxy at once use ONE pooled client.

    This is the multi-client scenario of Task #0048: N threads (like N
    clients) forward chat completions concurrently; every request
    succeeds and the factory still ran exactly once.
    """
    forwarder, body = environment.forwarder, environment.body
    n = 8
    barrier = threading.Barrier(n)
    results: list[int] = []
    results_lock = threading.Lock()
    failures: list[BaseException] = []

    def worker() -> None:
        try:
            barrier.wait(timeout=10)
            response = forwarder.forward_chat(environment.account, body)
            with results_lock:
                results.append(response.status_code)
        except BaseException as exc:  # pragma: no cover - failure path
            with results_lock:
                failures.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(n)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert not failures, f"concurrent forwarding raised: {failures}"
    assert results == [200] * n
    assert environment.factory.calls == 1


# --- Cleanup hook --------------------------------------------------------------------


def test_close_releases_shared_client_and_next_request_rebuilds(
    environment: SimpleNamespace,
) -> None:
    forwarder, body = environment.forwarder, environment.body
    assert forwarder.forward_chat(environment.account, body).status_code == 200
    assert environment.factory.calls == 1

    forwarder.close()
    # Idempotent: a second close must not raise.
    forwarder.close()

    # After close() the next request builds a NEW client.
    assert forwarder.forward_chat(environment.account, body).status_code == 200
    assert environment.factory.calls == 2


def test_close_without_use_is_a_no_op(tmp_path: Path) -> None:
    config = ConfigStore(directory=tmp_path)
    forwarder = RequestForwarder(ProviderRegistry(config, SecretsStore(directory=tmp_path)))
    forwarder.close()  # must not raise


# --- Injected client path unchanged ----------------------------------------------------


def test_injected_client_does_not_create_the_shared_client(
    environment: SimpleNamespace,
) -> None:
    injected = httpx.Client(transport=httpx.MockTransport(_stub_handler))
    try:
        response = environment.forwarder.forward_chat(
            environment.account, environment.body, client=injected
        )
    finally:
        injected.close()
    assert response.status_code == 200
    assert environment.factory.calls == 0


# --- Bridge path unchanged (Task #0015) -------------------------------------------------


def test_bridge_relay_clients_stay_per_request(tmp_path: Path) -> None:
    """Bridge providers keep per-request relay clients (Task #0015).

    The relay client wraps the live WebSocket connection; the shared
    pooled client of Task #0048 must NOT change that behaviour.
    """
    config = ConfigStore(directory=tmp_path)
    secrets = SecretsStore(directory=tmp_path)
    registry = ProviderRegistry(config, secrets)
    provider = Provider(
        id="bridge-testtok01",
        type=BRIDGE_PROVIDER_TYPE,
        name="Laptop",
        base_url="http://127.0.0.1:9",
    )
    config.add_provider(provider)
    accounts = AccountService(config)
    account = accounts.create_account(
        "team-b", provider_ids=[provider.id], model_refs=[f"{provider.id}/llama3"]
    )

    bridge_calls = 0
    bridge_lock = threading.Lock()

    def bridge_factory(provider_id: str) -> httpx.Client:
        nonlocal bridge_calls
        with bridge_lock:
            bridge_calls += 1
        return httpx.Client(transport=httpx.MockTransport(_stub_handler))

    plain = CountingFactory()
    forwarder = RequestForwarder(
        registry, client_factory=plain, bridge_client_factory=bridge_factory
    )
    body = {"model": f"{provider.id}/llama3", "messages": []}

    assert forwarder.forward_chat(account, body).status_code == 200
    assert forwarder.forward_chat(account, body).status_code == 200

    # Per-request relay clients (2 requests -> 2 relay clients), and the
    # shared non-bridge client was never built for a bridge provider.
    assert bridge_calls == 2
    assert plain.calls == 0
