"""Ollama provider adapter (REQ-001, REQ-002).

Ollama exposes a native API (not OpenAI-compatible):

- ``GET /api/tags`` lists the installed models (``models[].name``).
- ``POST /api/show`` (body ``{"name": <model>}``) returns runtime info in
  ``model_info``; some builds report the context length there
  (``llama.context_length``). Input/output modalities are not exposed, so
  discovery falls back to the manual parameter path for them (REQ-002).
"""

from __future__ import annotations

import httpx

from llmproxy.providers.base import (
    ModelMetadata,
    ProviderAdapter,
    ProviderError,
    coerce_positive_int,
)
from llmproxy.providers.http import request_json
from llmproxy.storage.models import Provider

# Keys under which Ollama builds have reported the context length.
_CONTEXT_KEYS = ("llama.context_length", "context_length")


class OllamaAdapter(ProviderAdapter):
    """Adapter for the native Ollama API."""

    type = "ollama"

    def list_model_ids(
        self,
        client: httpx.Client,
        provider: Provider,
        credential: str | None,
    ) -> list[str]:
        data = request_json(client, "GET", f"{provider.base_url}/api/tags", credential=credential)
        models = data.get("models") if isinstance(data, dict) else None
        if not isinstance(models, list):
            raise ProviderError(f"unexpected /api/tags payload from provider '{provider.name}'")
        model_ids: list[str] = []
        for entry in models:
            if isinstance(entry, dict):
                name = entry.get("name")
                if isinstance(name, str) and name.strip():
                    model_ids.append(name.strip())
        return model_ids

    def probe_model(
        self,
        client: httpx.Client,
        provider: Provider,
        credential: str | None,
        model_id: str,
    ) -> ModelMetadata | None:
        data = request_json(
            client,
            "POST",
            f"{provider.base_url}/api/show",
            credential=credential,
            json_body={"name": model_id},
        )
        model_info = data.get("model_info") if isinstance(data, dict) else None
        if not isinstance(model_info, dict):
            return None
        metadata = ModelMetadata()
        for key in _CONTEXT_KEYS:
            context_limit = coerce_positive_int(model_info.get(key))
            if context_limit is not None:
                metadata.context_limit = context_limit
                break
        return metadata if metadata.detected_fields() else None
