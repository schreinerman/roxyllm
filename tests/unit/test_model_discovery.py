"""Unit tests for model discovery and parameters (REQ-002).

Covers both REQ-002 cases with stub providers:

- a provider that exposes model metadata (auto-detection), and
- a provider that exposes model ids only (manual parameter path).

Plus persistence of the per-model parameters and the error behaviour.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from roxyllm.discovery import ModelDiscovery
from roxyllm.providers import (
    MANUAL_PARAMETER_FIELDS,
    ModelNotFoundError,
    ProviderHTTPError,
    ProviderRegistry,
    UnknownProviderTypeError,
    default_adapter_registry,
)
from roxyllm.storage.models import KNOWN_PROVIDER_TYPES, Modality, Provider
from roxyllm.storage.store import ConfigStore, SecretsStore


def stub_client(handler: object) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))  # type: ignore[arg-type]


@pytest.fixture()
def config(tmp_path: Path) -> ConfigStore:
    return ConfigStore(directory=tmp_path)


@pytest.fixture()
def secrets(tmp_path: Path) -> SecretsStore:
    return SecretsStore(directory=tmp_path)


def ollama_stub_with_metadata() -> httpx.Client:
    """Stub ollama: two models, one of which exposes a context length."""

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(
                200, json={"models": [{"name": "meta-model"}, {"name": "plain-model"}]}
            )
        if request.url.path == "/api/show":
            body = json.loads(request.content or b"{}")
            if body.get("name") == "meta-model":
                return httpx.Response(
                    200, json={"model_info": {"llama.context_length": 4096}}
                )
            return httpx.Response(200, json={"model_info": {}})
        return httpx.Response(404, json={"error": "not found"})

    return stub_client(handle)


def ollama_stub_without_metadata() -> httpx.Client:
    """Stub provider without any model metadata (ids only)."""

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "plain-model"}]})
        return httpx.Response(404, json={"error": "not found"})

    return stub_client(handle)


def test_scan_with_provider_metadata_auto_detects(
    config: ConfigStore, secrets: SecretsStore
) -> None:
    registry = ProviderRegistry(config, secrets)
    provider = registry.register(
        type="ollama", name="Stub Ollama", base_url="http://stub.example"
    )
    discovery = ModelDiscovery(config, secrets)
    results = discovery.scan(provider, client=ollama_stub_with_metadata())
    by_id = {result.model.model_id: result for result in results}

    meta = by_id["meta-model"]
    assert meta.auto_detected is True
    assert meta.detected_fields == ["context_limit"]
    assert meta.missing_fields == [
        field for field in MANUAL_PARAMETER_FIELDS if field != "context_limit"
    ]
    assert meta.model.context_limit == 4096

    plain = by_id["plain-model"]
    assert plain.auto_detected is False
    assert plain.detected_fields == []
    assert plain.missing_fields == list(MANUAL_PARAMETER_FIELDS)
    # Defaults for fields the user has not selected yet.
    assert plain.model.input_modalities == [Modality.TEXT]
    assert plain.model.output_modalities == [Modality.TEXT]
    assert plain.model.attachment is False
    assert plain.model.context_limit is None


def test_scan_without_metadata_marks_models_manual(
    config: ConfigStore, secrets: SecretsStore
) -> None:
    registry = ProviderRegistry(config, secrets)
    provider = registry.register(
        type="vllm", name="Stub vLLM", base_url="http://stub.example"
    )
    discovery = ModelDiscovery(config, secrets)
    results = discovery.scan(provider, client=ollama_stub_without_metadata())
    assert len(results) == 1
    assert results[0].auto_detected is False
    assert results[0].missing_fields == list(MANUAL_PARAMETER_FIELDS)


def test_scan_uses_registered_credential_server_side(
    config: ConfigStore, secrets: SecretsStore
) -> None:
    seen_auth: list[str | None] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen_auth.append(request.headers.get("authorization"))
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": []})
        return httpx.Response(404, json={})

    registry = ProviderRegistry(config, secrets)
    provider = registry.register(
        type="vllm",
        name="Stub vLLM",
        base_url="http://stub.example",
        credential="stub-credential",
    )
    discovery = ModelDiscovery(config, secrets)
    discovery.scan(provider, client=stub_client(handle))
    assert seen_auth == ["Bearer stub-credential"]


def test_probe_failure_degrades_to_manual_path(
    config: ConfigStore, secrets: SecretsStore
) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "m1"}]})
        if request.url.path == "/props":
            return httpx.Response(500, json={"error": "boom"})
        return httpx.Response(404, json={})

    registry = ProviderRegistry(config, secrets)
    provider = registry.register(
        type="llama-cpp", name="Stub llama-server", base_url="http://stub.example"
    )
    discovery = ModelDiscovery(config, secrets)
    results = discovery.scan(provider, client=stub_client(handle))
    assert results[0].auto_detected is False
    assert results[0].missing_fields == list(MANUAL_PARAMETER_FIELDS)


def test_listing_failure_raises_loudly(config: ConfigStore, secrets: SecretsStore) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": "down"})

    registry = ProviderRegistry(config, secrets)
    provider = registry.register(
        type="vllm", name="Stub vLLM", base_url="http://stub.example"
    )
    discovery = ModelDiscovery(config, secrets)
    with pytest.raises(ProviderHTTPError):
        discovery.scan(provider, client=stub_client(handle))


def test_scan_unknown_provider_type_raises(
    config: ConfigStore, secrets: SecretsStore
) -> None:
    provider = config.add_provider(
        Provider(type="no-such-type", name="X", base_url="http://x.example")
    )
    discovery = ModelDiscovery(config, secrets)
    with pytest.raises(UnknownProviderTypeError):
        discovery.scan(provider, client=stub_client(lambda r: httpx.Response(200, json={})))


def test_persist_scan_stores_models_per_provider_and_reload(
    tmp_path: Path,
) -> None:
    config = ConfigStore(directory=tmp_path)
    secrets = SecretsStore(directory=tmp_path)
    registry = ProviderRegistry(config, secrets)
    provider = registry.register(
        type="ollama", name="Stub Ollama", base_url="http://stub.example"
    )
    discovery = ModelDiscovery(config, secrets)
    stored = discovery.persist_scan(provider, client=ollama_stub_with_metadata())
    assert [result.model.model_id for result in stored] == ["meta-model", "plain-model"]

    reloaded = ConfigStore(directory=tmp_path).list_models(provider.id)
    by_id = {model.model_id: model for model in reloaded}
    assert by_id["meta-model"].context_limit == 4096
    assert by_id["meta-model"].auto_detected is True
    assert by_id["plain-model"].auto_detected is False
    assert by_id["meta-model"].ref == f"{provider.id}/meta-model"


def test_set_model_parameters_manual_path(
    config: ConfigStore, secrets: SecretsStore, tmp_path: Path
) -> None:
    registry = ProviderRegistry(config, secrets)
    provider = registry.register(
        type="vllm", name="Stub vLLM", base_url="http://stub.example"
    )
    discovery = ModelDiscovery(config, secrets)
    discovery.persist_scan(provider, client=ollama_stub_without_metadata())

    updated = discovery.set_model_parameters(
        provider.id,
        "plain-model",
        input_modalities=["text", "image"],
        output_modalities=["text"],
        attachment=True,
        context_limit=8192,
        output_limit=1024,
    )
    assert updated.auto_detected is False
    assert updated.input_modalities == [Modality.TEXT, Modality.IMAGE]
    assert updated.output_modalities == [Modality.TEXT]
    assert updated.attachment is True
    assert updated.context_limit == 8192
    assert updated.output_limit == 1024

    reloaded = ConfigStore(directory=tmp_path).list_models(provider.id)
    assert reloaded[0].context_limit == 8192  # parameters stored per model


def test_set_model_parameters_partial_update_keeps_other_fields(
    config: ConfigStore, secrets: SecretsStore
) -> None:
    registry = ProviderRegistry(config, secrets)
    provider = registry.register(
        type="vllm", name="Stub vLLM", base_url="http://stub.example"
    )
    discovery = ModelDiscovery(config, secrets)
    discovery.persist_scan(provider, client=ollama_stub_without_metadata())
    discovery.set_model_parameters(provider.id, "plain-model", context_limit=1000)
    updated = discovery.set_model_parameters(provider.id, "plain-model", output_limit=50)
    assert updated.context_limit == 1000
    assert updated.output_limit == 50


def test_set_model_parameters_with_aliases(
    config: ConfigStore, secrets: SecretsStore, tmp_path: Path
) -> None:
    # Task #0032: operator-defined aliases are stored per model.
    registry = ProviderRegistry(config, secrets)
    provider = registry.register(
        type="vllm", name="Stub vLLM", base_url="http://stub.example"
    )
    discovery = ModelDiscovery(config, secrets)
    discovery.persist_scan(provider, client=ollama_stub_without_metadata())

    updated = discovery.set_model_parameters(
        provider.id, "plain-model", aliases=["fast", " quick "]
    )
    assert updated.aliases == ["fast", "quick"]  # stripped at the boundary

    reloaded = ConfigStore(directory=tmp_path).list_models(provider.id)
    by_id = {model.model_id: model for model in reloaded}
    assert by_id["plain-model"].aliases == ["fast", "quick"]


def test_set_model_parameters_rejects_alias_with_slash(
    config: ConfigStore, secrets: SecretsStore
) -> None:
    # Task #0032: an alias with "/" would look like a full reference.
    registry = ProviderRegistry(config, secrets)
    provider = registry.register(
        type="vllm", name="Stub vLLM", base_url="http://stub.example"
    )
    discovery = ModelDiscovery(config, secrets)
    discovery.persist_scan(provider, client=ollama_stub_without_metadata())
    with pytest.raises(ValueError):
        discovery.set_model_parameters(provider.id, "plain-model", aliases=["p/m"])


def test_persist_scan_keeps_aliases_on_rescan(
    config: ConfigStore, secrets: SecretsStore
) -> None:
    # Task #0032: aliases are operator-defined - no provider exposes them,
    # so a re-scan must never discard them.
    registry = ProviderRegistry(config, secrets)
    provider = registry.register(
        type="vllm", name="Stub vLLM", base_url="http://stub.example"
    )
    discovery = ModelDiscovery(config, secrets)

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "m1"}]})
        return httpx.Response(404, json={})

    discovery.persist_scan(provider, client=stub_client(handle))
    discovery.set_model_parameters(provider.id, "m1", aliases=["coder"])

    results = discovery.persist_scan(provider, client=stub_client(handle))
    assert results[0].model.aliases == ["coder"]
    reloaded = ConfigStore.list_models(config, provider.id)
    assert reloaded[0].aliases == ["coder"]


def test_set_model_parameters_unknown_model_raises(
    config: ConfigStore, secrets: SecretsStore
) -> None:
    registry = ProviderRegistry(config, secrets)
    provider = registry.register(
        type="vllm", name="Stub vLLM", base_url="http://stub.example"
    )
    discovery = ModelDiscovery(config, secrets)
    with pytest.raises(ModelNotFoundError):
        discovery.set_model_parameters(provider.id, "ghost", context_limit=10)


def test_set_model_parameters_rejects_empty_modality_list(
    config: ConfigStore, secrets: SecretsStore
) -> None:
    registry = ProviderRegistry(config, secrets)
    provider = registry.register(
        type="vllm", name="Stub vLLM", base_url="http://stub.example"
    )
    discovery = ModelDiscovery(config, secrets)
    discovery.persist_scan(provider, client=ollama_stub_without_metadata())
    with pytest.raises(ValueError, match="input_modalities"):
        discovery.set_model_parameters(provider.id, "plain-model", input_modalities=[])


def test_known_types_all_have_adapters() -> None:
    # REQ-001: every type named in the requirement is registerable.
    adapters = default_adapter_registry()
    assert set(KNOWN_PROVIDER_TYPES) <= set(adapters.types())


def test_persist_scan_keeps_manual_parameters_on_rescan(
    config: ConfigStore, secrets: SecretsStore
) -> None:
    # REQ-002: a re-scan must not silently discard manual parameter choices.
    registry = ProviderRegistry(config, secrets)
    provider = registry.register(
        type="vllm", name="Stub vLLM", base_url="http://stub.example"
    )
    discovery = ModelDiscovery(config, secrets)

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "m1"}]})
        return httpx.Response(404, json={})

    discovery.persist_scan(provider, client=stub_client(handle))
    discovery.set_model_parameters(
        provider.id, "m1", context_limit=8192, input_modalities=["text", "image"]
    )

    results = discovery.persist_scan(provider, client=stub_client(handle))
    assert results[0].model.context_limit == 8192  # manual value survived
    assert results[0].model.input_modalities == [Modality.TEXT, Modality.IMAGE]
    assert results[0].model.auto_detected is False
    reloaded = ConfigStore.list_models(config, provider.id)
    assert reloaded[0].context_limit == 8192


def test_persist_scan_refreshes_fields_provider_now_exposes(
    config: ConfigStore, secrets: SecretsStore
) -> None:
    # When the provider starts exposing a field, the re-scan refreshes it;
    # fields it still does not expose keep their manual values.
    registry = ProviderRegistry(config, secrets)
    provider = registry.register(
        type="llama-cpp", name="Stub llama-server", base_url="http://stub.example"
    )
    discovery = ModelDiscovery(config, secrets)
    state = {"props_available": False}

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "m1"}]})
        if request.url.path == "/props":
            if state["props_available"]:
                return httpx.Response(200, json={"n_ctx": 4096})
            return httpx.Response(404, json={})
        return httpx.Response(404, json={})

    client = stub_client(handle)
    discovery.persist_scan(provider, client=client)
    discovery.set_model_parameters(
        provider.id, "m1", context_limit=8192, input_modalities=["text", "image"]
    )

    state["props_available"] = True
    results = discovery.persist_scan(provider, client=client)
    assert results[0].auto_detected is True
    assert results[0].detected_fields == ["context_limit"]
    assert results[0].model.context_limit == 4096  # refreshed from /props
    assert results[0].model.input_modalities == [Modality.TEXT, Modality.IMAGE]  # kept manual
