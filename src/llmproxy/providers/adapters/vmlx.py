"""vMLX provider adapter (REQ-001).

vMLX (``vllm-mlx`` engine) serves MLX models behind an OpenAI-compatible
API (``http://127.0.0.1:8000/v1``; see MAInu BeST local-ai-macos.md). The
models endpoint exposes ids only, so all model parameters follow the manual
selection path (REQ-002).
"""

from __future__ import annotations

from llmproxy.providers.adapters.openai_compatible import OpenAICompatibleAdapter


class VMLXAdapter(OpenAICompatibleAdapter):
    """Adapter for vMLX (OpenAI-compatible, no model metadata)."""

    type = "vmlx"
