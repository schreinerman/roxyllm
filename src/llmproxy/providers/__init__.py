"""Provider registry and adapters (REQ-001).

Public API:

- Contracts: ``ProviderAdapter``, ``ModelMetadata``, ``ProviderError``,
  ``UnknownProviderTypeError``, ``ModelNotFoundError``,
  ``MANUAL_PARAMETER_FIELDS``, ``coerce_positive_int``.
- HTTP helpers: ``make_client``, ``request_json``, ``auth_headers``,
  ``ProviderHTTPError``, ``DEFAULT_TIMEOUT``.
- Registries: ``AdapterRegistry``, ``default_adapter_registry``,
  ``ProviderRegistry``, ``BUILTIN_ADAPTER_CLASSES``.
"""

from llmproxy.providers.adapters import BUILTIN_ADAPTER_CLASSES
from llmproxy.providers.base import (
    MANUAL_PARAMETER_FIELDS,
    ModelMetadata,
    ModelNotFoundError,
    ProviderAdapter,
    ProviderError,
    UnknownProviderTypeError,
    coerce_positive_int,
)
from llmproxy.providers.http import (
    DEFAULT_TIMEOUT,
    ProviderHTTPError,
    auth_headers,
    make_client,
    request_json,
)
from llmproxy.providers.registry import (
    AdapterRegistry,
    ProviderRegistry,
    default_adapter_registry,
)

__all__ = [
    "BUILTIN_ADAPTER_CLASSES",
    "DEFAULT_TIMEOUT",
    "MANUAL_PARAMETER_FIELDS",
    "AdapterRegistry",
    "ModelMetadata",
    "ModelNotFoundError",
    "ProviderAdapter",
    "ProviderError",
    "ProviderHTTPError",
    "ProviderRegistry",
    "UnknownProviderTypeError",
    "auth_headers",
    "coerce_positive_int",
    "default_adapter_registry",
    "make_client",
    "request_json",
]
