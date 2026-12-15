"""OpenAI-compatible provider adapter (REQ-001).

Most local LLM servers (oMLX, vMLX, MTPLX, vLLM, llama.cpp, LM Studio)
serve an OpenAI-compatible API. The models endpoint ``GET /v1/models``
returns model ids only (``{"data": [{"id": ...}]}``), so adapters built on
this base get listing for free and fall back to the manual parameter path
(REQ-002) unless they override ``probe_model`` with a richer endpoint.
"""

from __future__ import annotations

import httpx

from llmproxy.providers.base import ModelMetadata, ProviderAdapter, ProviderError
from llmproxy.providers.http import request_json
from llmproxy.storage.models import Provider


class OpenAICompatibleAdapter(ProviderAdapter):
    """Adapter for servers exposing ``GET /v1/models`` (OpenAI shape)."""

    def list_model_ids(
        self,
        client: httpx.Client,
        provider: Provider,
        credential: str | None,
    ) -> list[str]:
        data = request_json(
            client, "GET", f"{provider.base_url}/v1/models", credential=credential
        )
        if not isinstance(data, dict) or not isinstance(data.get("data"), list):
            raise ProviderError(
                f"unexpected /v1/models payload from provider '{provider.name}'"
            )
        model_ids: list[str] = []
        for entry in data["data"]:
            if isinstance(entry, dict):
                model_id = entry.get("id")
                if isinstance(model_id, str) and model_id.strip():
                    model_ids.append(model_id.strip())
        return model_ids

    def probe_model(
        self,
        client: httpx.Client,
        provider: Provider,
        credential: str | None,
        model_id: str,
    ) -> ModelMetadata | None:
        # /v1/models exposes ids only - no per-model metadata (REQ-002
        # manual path applies). Subclasses override for richer endpoints.
        return None
