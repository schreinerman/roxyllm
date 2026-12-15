"""vLLM provider adapter (REQ-001).

vLLM serves models behind an OpenAI-compatible API. ``GET /v1/models``
returns ids (plus LoRA ``root``/``parent`` fields) but no context or
modality information, so all model parameters follow the manual selection
path (REQ-002).
"""

from __future__ import annotations

from llmproxy.providers.adapters.openai_compatible import OpenAICompatibleAdapter


class VLLMAdapter(OpenAICompatibleAdapter):
    """Adapter for vLLM (OpenAI-compatible, no model metadata)."""

    type = "vllm"
