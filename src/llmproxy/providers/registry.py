"""Provider registry (REQ-001) and adapter registry.

Two layers:

- ``AdapterRegistry`` maps provider type slugs to stateless adapters. It is
  the extension point for new provider types (REQ-001 "extensible provider
  list"): ``register()`` accepts any ``ProviderAdapter``; a later
  registration of the same type replaces the earlier one.
- ``ProviderRegistry`` is the business logic for registering and
  unregistering providers: it validates the type against the adapter
  registry, stores the provider record in the ``ConfigStore`` and the
  provider credential in the ``SecretsStore`` (never in the config).

Security design (HARD-001, HARD-003, REQ-100):

- The credential is write-only at registration time. ``get_credential``
  exists for the server-side upstream call only (Task #0004 forwarding);
  its result must never be logged or returned to clients.
- No registry method includes credential values in error messages.
"""

from __future__ import annotations

from llmproxy.providers.adapters import BUILTIN_ADAPTER_CLASSES
from llmproxy.providers.base import ProviderAdapter, ProviderError, UnknownProviderTypeError
from llmproxy.storage.models import Provider
from llmproxy.storage.store import ConfigStore, SecretsStore


class AdapterRegistry:
    """Maps provider type slugs to adapters (REQ-001, extensible)."""

    def __init__(self) -> None:
        self._adapters: dict[str, ProviderAdapter] = {}

    def register(self, adapter: ProviderAdapter) -> None:
        """Add (or replace) the adapter for ``adapter.type``.

        Registering an adapter with an existing type replaces it - this is
        how third parties extend or customise the provider list.
        """
        if not isinstance(adapter, ProviderAdapter):
            raise ProviderError("adapter must be a ProviderAdapter instance")
        if not adapter.type or not adapter.type.strip():
            raise ProviderError("adapter.type must not be empty")
        self._adapters[adapter.type.strip()] = adapter

    def unregister(self, provider_type: str) -> bool:
        """Remove the adapter for ``provider_type``. Returns True if removed."""
        return self._adapters.pop(provider_type, None) is not None

    def get(self, provider_type: str) -> ProviderAdapter | None:
        return self._adapters.get(provider_type)

    def has(self, provider_type: str) -> bool:
        return provider_type in self._adapters

    def types(self) -> list[str]:
        """All registered provider type slugs, sorted."""
        return sorted(self._adapters)


def default_adapter_registry() -> AdapterRegistry:
    """Adapter registry pre-filled with the seven built-in adapters."""
    registry = AdapterRegistry()
    for adapter_class in BUILTIN_ADAPTER_CLASSES:
        registry.register(adapter_class())
    return registry


class ProviderRegistry:
    """Registers and unregisters LLM providers (REQ-001).

    A registration stores provider type, name and base URL in the
    ``ConfigStore`` and - when a credential is given - the credential in
    the ``SecretsStore``. Local providers without authentication are
    registered with ``credential=None``.
    """

    def __init__(
        self,
        config: ConfigStore,
        secrets: SecretsStore,
        adapters: AdapterRegistry | None = None,
    ) -> None:
        self.config = config
        self.secrets = secrets
        self.adapters = adapters if adapters is not None else default_adapter_registry()

    def register(
        self,
        *,
        type: str,
        name: str,
        base_url: str,
        credential: str | None = None,
    ) -> Provider:
        """Register a provider. Raises ``UnknownProviderTypeError`` when the
        type has no adapter, ``ValueError`` from the pydantic model for
        invalid names/base URLs, and ``StorageError`` on duplicate ids.

        The returned ``Provider`` never contains the credential.
        """
        provider_type = type.strip()
        if not self.adapters.has(provider_type):
            known = ", ".join(self.adapters.types())
            raise UnknownProviderTypeError(
                f"unknown provider type '{type}' (known types: {known})"
            )
        provider = Provider(type=provider_type, name=name, base_url=base_url)
        self.config.add_provider(provider)
        if credential:
            self.secrets.set_credential(provider.id, credential)
        return provider

    def unregister(self, provider_id: str) -> bool:
        """Remove a provider, cascade-delete its models and its credential.

        Returns True when the provider existed.
        """
        removed = self.config.remove_provider(provider_id)
        self.secrets.delete_credential(provider_id)
        return removed

    def get(self, provider_id: str) -> Provider | None:
        return self.config.get_provider(provider_id)

    def list(self) -> list[Provider]:
        return self.config.list_providers()

    def get_credential(self, provider_id: str) -> str | None:
        """Resolve the registered credential for a server-side upstream call.

        HARD-001: the proxy resolves provider credentials from the
        registration only, never from the client request. The result must
        never be logged or returned to clients (HARD-003).
        """
        return self.secrets.get_credential(provider_id)
