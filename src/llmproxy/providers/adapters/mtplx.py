"""MTPLX provider adapter (REQ-001).

MTPLX (MTP-accelerated MLX runtime) serves models behind an
OpenAI-compatible API (``http://127.0.0.1:8000/v1``; see MAInu BeST
local-ai-macos.md). The models endpoint exposes ids only, so all model
parameters follow the manual selection path (REQ-002).
"""

from __future__ import annotations

from llmproxy.providers.adapters.openai_compatible import OpenAICompatibleAdapter


class MTPLXAdapter(OpenAICompatibleAdapter):
    """Adapter for MTPLX (OpenAI-compatible, no model metadata)."""

    type = "mtplx"
