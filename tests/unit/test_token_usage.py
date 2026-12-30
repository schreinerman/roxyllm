"""Persistent PP/TG token usage counters (Task #0087).

The tests use stub providers only. They prove that standard OpenAI-compatible
usage fields are extracted from successful responses, persisted across app
instances, aggregated per model/provider/token endpoint, and reset only at the
requested scope. No network or credentials are needed.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from roxyllm.accounts import AccountService
from roxyllm.providers import ProviderRegistry
from roxyllm.proxy.server import create_app
from roxyllm.storage.models import ModelInfo
from roxyllm.storage.store import ConfigStore, SecretsStore

MANAGEMENT_TOKEN = "token-usage-management-token-0123456789"


def _operator() -> dict[str, str]:
    return {"Authorization": f"Bearer {MANAGEMENT_TOKEN}"}


def _usage_handler(request: httpx.Request) -> httpx.Response:
    """Return deterministic standard usage fields for each upstream model."""
    model = json.loads(request.content)["model"]
    counts = {"llama3": (10, 2), "qwen3": (7, 3), "mistral": (5, 1)}
    pp, tg = counts[model]
    return httpx.Response(
        200,
        json={"id": "chatcmpl-stub", "usage": {"prompt_tokens": pp, "completion_tokens": tg}},
    )


def _streaming_usage_response() -> httpx.Response:
    """Return a buffered SSE response whose final data chunk has usage."""
    return httpx.Response(
        200,
        headers={"content-type": "text/event-stream"},
        content=(
            b'data: {"choices": [{"delta": {"content": "hello"}}]}\n\n'
            b'data: {"choices": [], "usage": {"prompt_tokens": 12, '
            b'"completion_tokens": 4}}\n\n'
            b"data: [DONE]\n\n"
        ),
    )


def _app(config: ConfigStore, secrets: SecretsStore) -> TestClient:
    return TestClient(
        create_app(
            config=config,
            secrets=secrets,
            client_factory=lambda: httpx.Client(
                transport=httpx.MockTransport(_usage_handler)
            ),
            management_token=MANAGEMENT_TOKEN,
        )
    )


def _environment(tmp_path: Path) -> SimpleNamespace:
    config = ConfigStore(directory=tmp_path)
    secrets = SecretsStore(directory=tmp_path)
    registry = ProviderRegistry(config, secrets)
    provider_a = registry.register(
        type="vllm", name="Provider A", base_url="http://a.example"
    )
    provider_b = registry.register(
        type="ollama", name="Provider B", base_url="http://b.example"
    )
    for provider_id, model_id in (
        (provider_a.id, "llama3"),
        (provider_a.id, "qwen3"),
        (provider_b.id, "mistral"),
    ):
        config.upsert_model(ModelInfo(provider_id=provider_id, model_id=model_id))
    accounts = AccountService(config)
    refs = [
        f"{provider_a.id}/llama3",
        f"{provider_a.id}/qwen3",
        f"{provider_b.id}/mistral",
    ]
    account = accounts.create_account(
        "team", provider_ids=[provider_a.id, provider_b.id], model_refs=refs
    )
    key_a = accounts.create_proxy_key(account.id, label="token-a")
    key_b = accounts.create_proxy_key(account.id, label="token-b")
    key_records = accounts.list_keys(account.id)
    key_a_record = next(record for record in key_records if record.label == "token-a")
    key_b_record = next(record for record in key_records if record.label == "token-b")
    return SimpleNamespace(
        config=config,
        secrets=secrets,
        client=_app(config, secrets),
        provider_a=provider_a,
        provider_b=provider_b,
        key_a=key_a,
        key_b=key_b,
        key_a_record=key_a_record,
        key_b_record=key_b_record,
        ref_a=f"{provider_a.id}/llama3",
        ref_b=f"{provider_a.id}/qwen3",
        ref_c=f"{provider_b.id}/mistral",
    )


def _chat(environment: SimpleNamespace, key, model_ref: str) -> None:
    response = environment.client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={"model": model_ref, "messages": []},
    )
    assert response.status_code == 200, response.text


def _status(environment: SimpleNamespace) -> dict:
    response = environment.client.get("/api/v1/status", headers=_operator())
    assert response.status_code == 200, response.text
    return response.json()


def _model(snapshot: dict, ref: str) -> dict:
    return next(item for item in snapshot["models"] if item["ref"] == ref)


def _provider(snapshot: dict, provider_id: str) -> dict:
    return next(item for item in snapshot["providers"] if item["id"] == provider_id)


def _key(snapshot: dict, key_id: str) -> dict:
    return next(item for item in snapshot["keys"] if item["key_id"] == key_id)


def _counts(item: dict) -> tuple[int, int]:
    return item["pp"], item["tg"]


def _seed_usage(environment: SimpleNamespace) -> None:
    _chat(environment, environment.key_a, environment.ref_a)
    _chat(environment, environment.key_a, environment.ref_a)
    _chat(environment, environment.key_b, environment.ref_b)
    _chat(environment, environment.key_b, environment.ref_c)


def test_successful_usage_is_reported_per_model_provider_and_token_endpoint(
    tmp_path: Path,
) -> None:
    environment = _environment(tmp_path)
    _seed_usage(environment)

    snapshot = _status(environment)
    assert _counts(_model(snapshot, environment.ref_a)) == (20, 4)
    assert _counts(_model(snapshot, environment.ref_b)) == (7, 3)
    assert _counts(_model(snapshot, environment.ref_c)) == (5, 1)
    assert _counts(_provider(snapshot, environment.provider_a.id)) == (27, 7)
    assert _counts(_provider(snapshot, environment.provider_b.id)) == (5, 1)
    assert _counts(_key(snapshot, environment.key_a_record.key_id)) == (20, 4)
    assert _counts(_key(snapshot, environment.key_b_record.key_id)) == (12, 4)


def test_usage_survives_a_new_app_instance(tmp_path: Path) -> None:
    environment = _environment(tmp_path)
    _chat(environment, environment.key_a, environment.ref_a)

    restarted = _app(environment.config, environment.secrets)
    response = restarted.get("/api/v1/status", headers=_operator())
    assert response.status_code == 200, response.text
    snapshot = response.json()
    assert _model(snapshot, environment.ref_a)["pp"] == 10
    assert _model(snapshot, environment.ref_a)["tg"] == 2
    assert _provider(snapshot, environment.provider_a.id)["pp"] == 10
    assert _key(snapshot, environment.key_a_record.key_id)["pp"] == 10


def test_model_reset_clears_only_that_model(tmp_path: Path) -> None:
    environment = _environment(tmp_path)
    _seed_usage(environment)

    response = environment.client.post(
        f"/api/v1/providers/{environment.provider_a.id}/models/llama3/usage/reset",
        headers=_operator(),
    )
    assert response.status_code == 204, response.text

    snapshot = _status(environment)
    assert _model(snapshot, environment.ref_a)["pp"] == 0
    assert _model(snapshot, environment.ref_a)["tg"] == 0
    assert _model(snapshot, environment.ref_b)["pp"] == 7
    assert _provider(snapshot, environment.provider_a.id)["pp"] == 7
    assert _key(snapshot, environment.key_a_record.key_id)["pp"] == 0
    assert _key(snapshot, environment.key_b_record.key_id)["pp"] == 12


def test_provider_reset_clears_all_its_models(tmp_path: Path) -> None:
    environment = _environment(tmp_path)
    _seed_usage(environment)

    response = environment.client.post(
        f"/api/v1/providers/{environment.provider_a.id}/usage/reset",
        headers=_operator(),
    )
    assert response.status_code == 204, response.text

    snapshot = _status(environment)
    assert _provider(snapshot, environment.provider_a.id)["pp"] == 0
    assert _provider(snapshot, environment.provider_a.id)["tg"] == 0
    assert _model(snapshot, environment.ref_a)["pp"] == 0
    assert _model(snapshot, environment.ref_b)["pp"] == 0
    assert _key(snapshot, environment.key_a_record.key_id)["pp"] == 0
    assert _key(snapshot, environment.key_b_record.key_id)["pp"] == 5
    assert _provider(snapshot, environment.provider_b.id)["pp"] == 5


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/providers/provider-a/usage/reset",
        "/api/v1/providers/provider-a/models/llama3/usage/reset",
    ],
)
def test_reset_requires_the_management_token(tmp_path: Path, path: str) -> None:
    environment = _environment(tmp_path)
    _chat(environment, environment.key_a, environment.ref_a)
    # The path is deliberately not a registered provider; authentication must
    # happen before the 404 existence check.
    assert environment.client.post(path).status_code == 401
    assert (
        environment.client.post(
            path,
            headers={"Authorization": f"Bearer {environment.key_a}"},
        ).status_code
        == 401
    )
    assert _model(_status(environment), environment.ref_a)["pp"] == 10


def test_usage_store_persists_and_reset_is_scoped(tmp_path: Path) -> None:
    from roxyllm.storage.usage import TokenUsageStore

    store = TokenUsageStore(directory=tmp_path)
    store.record(
        key_id="key-a", provider_id="provider-a", model_ref="provider-a/model-a", pp=10, tg=2
    )
    store.record(
        key_id="key-a", provider_id="provider-a", model_ref="provider-a/model-a", pp=5, tg=3
    )
    store.record(
        key_id="key-b", provider_id="provider-a", model_ref="provider-a/model-a", pp=7, tg=4
    )
    store.record(
        key_id="key-a", provider_id="provider-b", model_ref="provider-b/model-b", pp=11, tg=6
    )

    reloaded = TokenUsageStore(directory=tmp_path)
    assert reloaded.totals(model_ref="provider-a/model-a") == (22, 9)
    assert reloaded.totals(provider_id="provider-a") == (22, 9)
    assert reloaded.totals(key_id="key-a") == (26, 11)
    reloaded.reset_model("provider-a/model-a")
    assert reloaded.totals(model_ref="provider-a/model-a") == (0, 0)
    assert reloaded.totals(provider_id="provider-b") == (11, 6)
    reloaded.reset_provider("provider-b")
    assert TokenUsageStore(directory=tmp_path).totals() == (0, 0)
    if os.name == "posix":
        assert (tmp_path / "usage.json").stat().st_mode & 0o777 == 0o600


def test_extract_token_usage_accepts_standard_success_response() -> None:
    from roxyllm.proxy.forwarding import extract_token_usage

    response = httpx.Response(
        200, json={"usage": {"prompt_tokens": 12, "completion_tokens": 4}}
    )
    assert extract_token_usage(response) == (12, 4)


def test_extract_token_usage_accepts_buffered_sse_final_usage_chunk() -> None:
    from roxyllm.proxy.forwarding import extract_token_usage

    assert extract_token_usage(_streaming_usage_response()) == (12, 4)


def test_streaming_usage_is_persisted_and_aggregated(tmp_path: Path) -> None:
    environment = _environment(tmp_path)

    def handler(request: httpx.Request) -> httpx.Response:
        return _streaming_usage_response()

    client = TestClient(
        create_app(
            config=environment.config,
            secrets=environment.secrets,
            client_factory=lambda: httpx.Client(
                transport=httpx.MockTransport(handler)
            ),
            management_token=MANAGEMENT_TOKEN,
        )
    )
    response = client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {environment.key_a}"},
        json={
            "model": environment.ref_a,
            "messages": [],
            "stream": True,
            "stream_options": {"include_usage": True},
        },
    )
    assert response.status_code == 200, response.text

    snapshot = _status(SimpleNamespace(client=client))
    assert _counts(_model(snapshot, environment.ref_a)) == (12, 4)
    assert _counts(_provider(snapshot, environment.provider_a.id)) == (12, 4)
    assert _counts(_key(snapshot, environment.key_a_record.key_id)) == (12, 4)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500, json={"usage": {"prompt_tokens": 12, "completion_tokens": 4}}),
        httpx.Response(200, json={"id": "no-usage"}),
        httpx.Response(200, json={"usage": {"prompt_tokens": 12}}),
        httpx.Response(200, json={"usage": {"prompt_tokens": -1, "completion_tokens": 4}}),
        httpx.Response(200, json={"usage": {"prompt_tokens": True, "completion_tokens": 4}}),
        httpx.Response(200, json={"usage": {"prompt_tokens": "12", "completion_tokens": 4}}),
        httpx.Response(200, content=b"not-json"),
    ],
)
def test_extract_token_usage_rejects_missing_or_malformed_data(response: httpx.Response) -> None:
    from roxyllm.proxy.forwarding import extract_token_usage

    assert extract_token_usage(response) is None


@pytest.mark.parametrize(
    "content",
    [
        b'data: {"usage": {"prompt_tokens": true, "completion_tokens": 4}}\n\n',
        b'data: {"usage": {"prompt_tokens": "12", "completion_tokens": 4}}\n\n',
        b'data: {"usage": {"prompt_tokens": -1, "completion_tokens": 4}}\n\n',
        b"data: not-json\n\n",
    ],
)
def test_extract_token_usage_rejects_malformed_sse_usage(content: bytes) -> None:
    from roxyllm.proxy.forwarding import extract_token_usage

    response = httpx.Response(
        200,
        headers={"content-type": "text/event-stream"},
        content=content,
    )
    assert extract_token_usage(response) is None


def test_error_and_malformed_usage_are_not_counted(tmp_path: Path) -> None:
    environment = _environment(tmp_path)

    def handler(request: httpx.Request) -> httpx.Response:
        model = json.loads(request.content)["model"]
        if model == "llama3":
            return httpx.Response(
                500, json={"usage": {"prompt_tokens": 99, "completion_tokens": 99}}
            )
        return httpx.Response(200, json={"usage": {"prompt_tokens": 99}})

    client = TestClient(
        create_app(
            config=environment.config,
            secrets=environment.secrets,
            client_factory=lambda: httpx.Client(
                transport=httpx.MockTransport(handler)
            ),
            management_token=MANAGEMENT_TOKEN,
        )
    )
    error = client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {environment.key_a}"},
        json={"model": environment.ref_a, "messages": []},
    )
    malformed = client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {environment.key_a}"},
        json={"model": environment.ref_b, "messages": []},
    )
    assert error.status_code == 500
    assert malformed.status_code == 200
    snapshot = _status(SimpleNamespace(client=client))
    assert _counts(_model(snapshot, environment.ref_a)) == (0, 0)
    assert _counts(_model(snapshot, environment.ref_b)) == (0, 0)
    assert _counts(_provider(snapshot, environment.provider_a.id)) == (0, 0)
    assert _counts(_key(snapshot, environment.key_a_record.key_id)) == (0, 0)


def test_split_listeners_share_the_injected_usage_store(tmp_path: Path) -> None:
    from roxyllm.proxy.webserver import create_web_app
    from roxyllm.storage.usage import TokenUsageStore

    environment = _environment(tmp_path)
    usage = TokenUsageStore(directory=tmp_path)
    def client_factory() -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(_usage_handler))

    proxy = TestClient(
        create_app(
            config=environment.config,
            secrets=environment.secrets,
            client_factory=client_factory,
            management_token=MANAGEMENT_TOKEN,
            management=False,
            webui=False,
            usage=usage,
        )
    )
    web = TestClient(
        create_web_app(
            config=environment.config,
            secrets=environment.secrets,
            client_factory=client_factory,
            management_token=MANAGEMENT_TOKEN,
            usage=usage,
        )
    )
    assert proxy.app.state.usage is usage
    assert web.app.state.usage is usage
    response = proxy.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {environment.key_a}"},
        json={"model": environment.ref_a, "messages": []},
    )
    assert response.status_code == 200
    snapshot_response = web.get("/api/v1/status", headers=_operator())
    assert snapshot_response.status_code == 200
    snapshot = snapshot_response.json()
    assert _counts(_model(snapshot, environment.ref_a)) == (10, 2)


def test_webui_contains_persistent_usage_labels_and_reset_controls(tmp_path: Path) -> None:
    environment = _environment(tmp_path)
    body = environment.client.get("/webui").text
    assert 'id="usage-table"' in body
    assert "PP" in body and "TG" in body
    assert "resetProviderUsage" not in body  # operation ids stay in the API contract
    assert "/usage/reset" in body
    assert "renderUsageTable" in body


def test_webui_compact_token_counts_cover_all_status_views(tmp_path: Path) -> None:
    environment = _environment(tmp_path)
    body = environment.client.get("/webui").text

    assert "function formatTokenCount(value)" in body
    assert "function tokenCount(value)" in body
    assert "number < 1000" in body
    assert '{ threshold: 1000, suffix: "K" }' in body
    for expression in ("p.pp", "p.tg", "m.pp", "m.tg", "k.pp", "k.tg", "pp", "tg"):
        assert f"tokenCount({expression})" in body
    # The compact label keeps the exact API value available as a tooltip.
    assert 'class="token-count" title="' in body
