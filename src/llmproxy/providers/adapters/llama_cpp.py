"""llama.cpp provider adapter (REQ-001, REQ-002).

``llama-server`` (llama.cpp) exposes an OpenAI-compatible ``GET /v1/models``
plus server-level endpoints. ``GET /props`` describes the served model and
may report the context size (``n_ctx``, sometimes nested under
``default_generation_settings``). Older builds do not have ``/props``; the
discovery service then degrades to the manual parameter path (REQ-002).
"""

from __future__ import annotations

import httpx

from llmproxy.providers.adapters.openai_compatible import OpenAICompatibleAdapter
from llmproxy.providers.base import ModelMetadata, coerce_positive_int
from llmproxy.providers.http import request_json
from llmproxy.storage.models import Provider


class LlamaCppAdapter(OpenAICompatibleAdapter):
    """Adapter for llama.cpp ``llama-server``."""

    type = "llama-cpp"

    def probe_model(
        self,
        client: httpx.Client,
        provider: Provider,
        credential: str | None,
        model_id: str,
    ) -> ModelMetadata | None:
        # /props describes the single model the server serves; the model_id
        # is accepted for interface symmetry and intentionally unused.
        _ = model_id
        data = request_json(client, "GET", f"{provider.base_url}/props", credential=credential)
        if not isinstance(data, dict):
            return None
        raw = data.get("n_ctx")
        if raw is None:
            settings = data.get("default_generation_settings")
            if isinstance(settings, dict):
                raw = settings.get("n_ctx")
        context_limit = coerce_positive_int(raw)
        if context_limit is None:
            return None
        return ModelMetadata(context_limit=context_limit)
