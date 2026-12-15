"""Provider adapter contract (REQ-001) and model metadata (REQ-002).

Every provider backend (oMLX, ollama, mtplx, vmlx, llama.cpp, lm-studio,
vllm, ...) is described by a stateless ``ProviderAdapter``. Adapters only
build requests and parse responses; all HTTP I/O goes through the client
passed in by the caller, so tests can stub providers (``httpx.MockTransport``
or a local stub server) without any network access.

Security design (HARD-001, HARD-003):

- The provider credential is passed into adapter methods by the caller
  (resolved server-side from the registration only). Adapters must never
  log it and never include it in exceptions.
- ``ModelMetadata`` carries only public model information - never secrets.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import ClassVar

import httpx
from pydantic import BaseModel

from llmproxy.storage.models import Modality, Provider


class ProviderError(Exception):
    """Base class for provider registry / adapter errors.

    Error messages never contain provider credentials (HARD-003).
    """


class UnknownProviderTypeError(ProviderError):
    """Raised when a provider type has no registered adapter (REQ-001)."""


class ModelNotFoundError(ProviderError):
    """Raised when manual parameter entry targets an unknown model (REQ-002)."""


# Fields the user can select manually when the provider exposes no metadata
# (REQ-002 manual path). ``display_name`` is cosmetic and never manual-only.
MANUAL_PARAMETER_FIELDS: tuple[str, ...] = (
    "input_modalities",
    "output_modalities",
    "attachment",
    "context_limit",
    "output_limit",
)


def coerce_positive_int(value: object) -> int | None:
    """Best-effort conversion of a provider-reported value to a positive int.

    Providers report numeric limits inconsistently (int, float, string).
    Returns None for anything that is not a positive whole number.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, float):
        return int(value) if value > 0 and value.is_integer() else None
    if isinstance(value, str):
        text = value.strip()
        if text.isdigit():
            number = int(text)
            return number if number > 0 else None
    return None


class ModelMetadata(BaseModel):
    """Parameters a provider exposes for one model (REQ-002).

    ``None`` means "the provider does not expose this parameter" - the
    discovery service then falls back to the manual parameter path for
    that field. Only public information lives here, never credentials.
    """

    display_name: str | None = None
    input_modalities: list[Modality] | None = None
    output_modalities: list[Modality] | None = None
    attachment: bool | None = None
    context_limit: int | None = None
    output_limit: int | None = None

    def detected_fields(self) -> list[str]:
        """Names of the parameter fields this metadata actually exposes."""
        return [name for name in MANUAL_PARAMETER_FIELDS if getattr(self, name) is not None]


class ProviderAdapter(ABC):
    """Contract every provider adapter implements (REQ-001).

    Adapters are stateless and registered in an ``AdapterRegistry``; the
    built-in set covers oMLX, ollama, mtplx, vmlx, llama.cpp, lm-studio and
    vllm. The provider list is extensible: register another adapter with
    ``AdapterRegistry.register`` to support a new provider type.
    """

    #: Unique provider type slug (e.g. ``"ollama"``). Matches the values in
    #: ``KNOWN_PROVIDER_TYPES`` for the built-in adapters.
    type: ClassVar[str] = ""

    @abstractmethod
    def list_model_ids(
        self,
        client: httpx.Client,
        provider: Provider,
        credential: str | None,
    ) -> list[str]:
        """Return the model ids the provider currently offers.

        Raises ``ProviderHTTPError`` when the provider cannot be reached or
        returns an unusable response. The credential may be None for local
        providers without authentication.
        """

    def probe_model(
        self,
        client: httpx.Client,
        provider: Provider,
        credential: str | None,
        model_id: str,
    ) -> ModelMetadata | None:
        """Return the metadata the provider exposes for ``model_id``.

        The default implementation returns None: most local servers expose
        model ids only, so discovery falls back to the manual parameter
        path (REQ-002). Adapters override this when the provider reports
        richer model information.
        """
        return None
