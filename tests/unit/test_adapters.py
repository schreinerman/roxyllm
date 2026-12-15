"""Unit tests for the provider adapters (REQ-001, REQ-002).

All HTTP is stubbed with ``httpx.MockTransport`` - no network access. The
tests prove per-adapter URL construction, response parsing, credential
handling, and the security rule that error messages never contain
credentials (HARD-003).
"""

from __future__ import annotations

import httpx
import pytest

from llmproxy.providers import (
    ProviderError,
    ProviderHTTPError,
    auth_headers,
    default_adapter_registry,
)
from llmproxy.storage.models import Modality, Provider

CREDENTIAL = "super-secret-provider-credential"


def stub_client(handler: object) -> httpx.Client:
    """HTTP client whose transport is a stub provider (no network)."""
    return httpx.Client(transport=httpx.MockTransport(handler))  # type: ignore[arg-type]


def provider_of(provider_type: str) -> Provider:
    return Provider(type=provider_type, name="stub", base_url="http://stub.example")


# --- OpenAI-compatible adapters (omlx, vmlx, mtplx, vllm) ---------------------


@pytest.mark.parametrize("provider_type", ["omlx", "vmlx", "mtplx", "vllm"])
def test_openai_compatible_list_models_parses_ids(provider_type: str) -> None:
    seen_paths: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen_paths.append(request.url.path)
        return httpx.Response(
            200,
            json={
                "data": [
                    {"id": "model-a", "object": "model"},
                    {"id": "model-b"},
                    "junk-entry",
                    {"no_id": 1},
                ]
            },
        )

    adapter = default_adapter_registry().get(provider_type)
    assert adapter is not None
    model_ids = adapter.list_model_ids(stub_client(handle), provider_of(provider_type), None)
    assert model_ids == ["model-a", "model-b"]
    assert seen_paths == ["/v1/models"]


@pytest.mark.parametrize("provider_type", ["omlx", "vmlx", "mtplx", "vllm"])
def test_openai_compatible_probe_returns_none(provider_type: str) -> None:
    # These servers expose model ids only -> manual parameter path (REQ-002).
    adapter = default_adapter_registry().get(provider_type)
    assert adapter is not None
    client = stub_client(lambda r: httpx.Response(200, json={}))
    assert adapter.probe_model(client, provider_of(provider_type), None, "m") is None


def test_list_models_sends_bearer_credential_only_when_given() -> None:
    seen_headers: list[dict[str, str]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen_headers.append(dict(request.headers))
        return httpx.Response(200, json={"data": []})

    adapter = default_adapter_registry().get("omlx")
    assert adapter is not None
    adapter.list_model_ids(stub_client(handle), provider_of("omlx"), CREDENTIAL)
    adapter.list_model_ids(stub_client(handle), provider_of("omlx"), None)
    assert seen_headers[0].get("authorization") == f"Bearer {CREDENTIAL}"
    assert "authorization" not in seen_headers[1]


def test_auth_headers_helper() -> None:
    assert auth_headers(None) == {}
    assert auth_headers("x") == {"Authorization": "Bearer x"}


# --- Error handling (HARD-003) --------------------------------------------------


def test_error_status_raises_provider_http_error_without_credential() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        # A misbehaving provider echoes the credential in the error body.
        return httpx.Response(401, text=f"unauthorized for {CREDENTIAL}")

    adapter = default_adapter_registry().get("omlx")
    assert adapter is not None
    with pytest.raises(ProviderHTTPError) as excinfo:
        adapter.list_model_ids(stub_client(handle), provider_of("omlx"), CREDENTIAL)
    assert CREDENTIAL not in str(excinfo.value)
    assert "401" in str(excinfo.value)


def test_invalid_json_raises_provider_http_error() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>not json</html>")

    adapter = default_adapter_registry().get("vllm")
    assert adapter is not None
    with pytest.raises(ProviderHTTPError, match="no valid JSON"):
        adapter.list_model_ids(stub_client(handle), provider_of("vllm"), None)


def test_transport_error_raises_provider_http_error() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("stub connection refused", request=request)

    adapter = default_adapter_registry().get("vllm")
    assert adapter is not None
    with pytest.raises(ProviderHTTPError, match="ConnectError"):
        adapter.list_model_ids(stub_client(handle), provider_of("vllm"), None)


def test_unexpected_payload_raises_provider_error() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"not_data": True})

    adapter = default_adapter_registry().get("vllm")
    assert adapter is not None
    with pytest.raises(ProviderError, match="unexpected /v1/models payload"):
        adapter.list_model_ids(stub_client(handle), provider_of("vllm"), None)


# --- Ollama (native API) ---------------------------------------------------------


def test_ollama_list_models_parses_tags() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/tags"
        return httpx.Response(
            200,
            json={"models": [{"name": "llama3:8b"}, {"name": "qwen2.5-coder:7b"}, {"no_name": 1}]},
        )

    adapter = default_adapter_registry().get("ollama")
    assert adapter is not None
    model_ids = adapter.list_model_ids(stub_client(handle), provider_of("ollama"), None)
    assert model_ids == ["llama3:8b", "qwen2.5-coder:7b"]


def test_ollama_probe_detects_context_length_from_model_info() -> None:
    seen_bodies: list[bytes] = []

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/show"
        seen_bodies.append(request.content)
        return httpx.Response(
            200,
            json={
                "model_info": {
                    "general.architecture": "llama",
                    "llama.context_length": "8192",  # reported as string
                }
            },
        )

    adapter = default_adapter_registry().get("ollama")
    assert adapter is not None
    metadata = adapter.probe_model(stub_client(handle), provider_of("ollama"), None, "llama3:8b")
    assert metadata is not None
    assert metadata.context_limit == 8192
    assert metadata.detected_fields() == ["context_limit"]
    assert seen_bodies and b"llama3:8b" in seen_bodies[0]


def test_ollama_probe_without_context_returns_none() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"model_info": {"general.architecture": "llama"}})

    adapter = default_adapter_registry().get("ollama")
    assert adapter is not None
    assert adapter.probe_model(stub_client(handle), provider_of("ollama"), None, "m") is None


# --- llama.cpp (OpenAI-compatible + /props) ---------------------------------------


def test_llama_cpp_probe_reads_nested_n_ctx() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/props"
        return httpx.Response(200, json={"default_generation_settings": {"n_ctx": 4096}})

    adapter = default_adapter_registry().get("llama-cpp")
    assert adapter is not None
    metadata = adapter.probe_model(stub_client(handle), provider_of("llama-cpp"), None, "m")
    assert metadata is not None
    assert metadata.context_limit == 4096


def test_llama_cpp_probe_reads_top_level_n_ctx() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"n_ctx": 2048})

    adapter = default_adapter_registry().get("llama-cpp")
    assert adapter is not None
    metadata = adapter.probe_model(stub_client(handle), provider_of("llama-cpp"), None, "m")
    assert metadata is not None
    assert metadata.context_limit == 2048


def test_llama_cpp_probe_without_n_ctx_returns_none() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"build_info": "stub"})

    adapter = default_adapter_registry().get("llama-cpp")
    assert adapter is not None
    assert adapter.probe_model(stub_client(handle), provider_of("llama-cpp"), None, "m") is None


# --- LM Studio (OpenAI-compatible + /api/v0/models catalog) -----------------------


def test_lm_studio_probe_detects_context_and_vision() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v0/models"
        return httpx.Response(
            200,
            json={
                "data": [
                    {"id": "vlm-model", "type": "vlm", "max_context_length": 16384},
                    {"id": "text-model", "type": "llm"},
                ]
            },
        )

    adapter = default_adapter_registry().get("lm-studio")
    assert adapter is not None
    client = stub_client(handle)
    vlm = adapter.probe_model(client, provider_of("lm-studio"), None, "vlm-model")
    assert vlm is not None
    assert vlm.context_limit == 16384
    assert vlm.input_modalities == [Modality.TEXT, Modality.IMAGE]
    assert vlm.attachment is True
    text_model = adapter.probe_model(client, provider_of("lm-studio"), None, "text-model")
    assert text_model is None  # no metadata fields exposed -> manual path
    assert adapter.probe_model(client, provider_of("lm-studio"), None, "unknown") is None


def test_lm_studio_probe_without_catalog_fields_returns_none() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"id": "m", "type": "llm"}]})

    adapter = default_adapter_registry().get("lm-studio")
    assert adapter is not None
    assert adapter.probe_model(stub_client(handle), provider_of("lm-studio"), None, "m") is None
