"""LM Studio provider adapter (REQ-001, REQ-002).

LM Studio exposes an OpenAI-compatible ``GET /v1/models``. Newer builds
(0.3.x+) additionally serve a model catalog at ``GET /api/v0/models``
that may report the model type (``llm``/``vlm``) and the maximum context
length (``max_context_length``). Both are auto-detected when present;
otherwise the manual parameter path applies (REQ-002). The catalog shape
is probed defensively - missing fields simply stay undetected.
"""

from __future__ import annotations

import httpx

from llmproxy.providers.adapters.openai_compatible import OpenAICompatibleAdapter
from llmproxy.providers.base import ModelMetadata, coerce_positive_int
from llmproxy.providers.http import request_json
from llmproxy.storage.models import Modality, Provider

# Catalog ``type`` values that mark a vision-language model (image input).
_VISION_TYPES = {"vlm", "vl", "vision"}


class LMStudioAdapter(OpenAICompatibleAdapter):
    """Adapter for LM Studio."""

    type = "lm-studio"

    def probe_model(
        self,
        client: httpx.Client,
        provider: Provider,
        credential: str | None,
        model_id: str,
    ) -> ModelMetadata | None:
        data = request_json(
            client, "GET", f"{provider.base_url}/api/v0/models", credential=credential
        )
        entries = None
        if isinstance(data, dict):
            entries = data.get("data")
        elif isinstance(data, list):
            entries = data
        if not isinstance(entries, list):
            return None
        entry = next(
            (
                item
                for item in entries
                if isinstance(item, dict) and item.get("id") == model_id
            ),
            None,
        )
        if entry is None:
            return None
        metadata = ModelMetadata()
        context_limit = coerce_positive_int(entry.get("max_context_length"))
        if context_limit is not None:
            metadata.context_limit = context_limit
        model_type = str(entry.get("type", "")).strip().lower()
        if model_type in _VISION_TYPES:
            metadata.input_modalities = [Modality.TEXT, Modality.IMAGE]
            metadata.attachment = True
        return metadata if metadata.detected_fields() else None
