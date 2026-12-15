"""Built-in provider adapters (REQ-001).

The out-of-the-box set covers the seven provider types named in REQ-001:
oMLX, ollama, mtplx, vmlx, llama.cpp, LM Studio and vllm - plus the
``bridge`` type (Task #0015), the LOCAL provider type a running
``llm-proxy-bridge`` connection serves. The provider list is extensible
without touching this package: build an ``AdapterRegistry`` and
``register()`` additional adapters (see
``llmproxy.providers.registry.AdapterRegistry``).
"""

from __future__ import annotations

from llmproxy.providers.adapters.bridge import BridgeAdapter
from llmproxy.providers.adapters.llama_cpp import LlamaCppAdapter
from llmproxy.providers.adapters.lm_studio import LMStudioAdapter
from llmproxy.providers.adapters.mtplx import MTPLXAdapter
from llmproxy.providers.adapters.ollama import OllamaAdapter
from llmproxy.providers.adapters.omlx import OMLXAdapter
from llmproxy.providers.adapters.openai_compatible import OpenAICompatibleAdapter
from llmproxy.providers.adapters.vllm import VLLMAdapter
from llmproxy.providers.adapters.vmlx import VMLXAdapter
from llmproxy.providers.base import ProviderAdapter

#: The built-in adapter classes, in REQ-001 order (the bridge adapter,
#: Task #0015, comes last).
BUILTIN_ADAPTER_CLASSES: tuple[type[ProviderAdapter], ...] = (
    OMLXAdapter,
    OllamaAdapter,
    MTPLXAdapter,
    VMLXAdapter,
    LlamaCppAdapter,
    LMStudioAdapter,
    VLLMAdapter,
    BridgeAdapter,
)

__all__ = [
    "BUILTIN_ADAPTER_CLASSES",
    "BridgeAdapter",
    "LlamaCppAdapter",
    "LMStudioAdapter",
    "MTPLXAdapter",
    "OllamaAdapter",
    "OMLXAdapter",
    "OpenAICompatibleAdapter",
    "VLLMAdapter",
    "VMLXAdapter",
]
