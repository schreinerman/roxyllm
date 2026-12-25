"""Unit tests for the provider registry (REQ-001).

Proves: every known provider type can be registered and read back; the
provider list is extensible; the credential is stored in the SecretsStore
only and never leaks into the config or the Provider record (REQ-100,
HARD-003); unregistering removes provider, models and credential.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from roxyllm.providers import (
    AdapterRegistry,
    ModelMetadata,
    ProviderAdapter,
    ProviderError,
    ProviderRegistry,
    UnknownProviderTypeError,
    default_adapter_registry,
)
from roxyllm.storage.models import KNOWN_PROVIDER_TYPES, ModelInfo
from roxyllm.storage.store import ConfigStore, SecretsStore

CREDENTIAL = "provider-credential-secret-123"


class _CustomAdapter(ProviderAdapter):
    """A third-party adapter proving the provider list is extensible."""

    type = "custom-echo"

    def list_model_ids(self, client, provider, credential):  # type: ignore[no-untyped-def]
        return ["custom-model"]

    def probe_model(self, client, provider, credential, model_id):  # type: ignore[no-untyped-def]
        return ModelMetadata(context_limit=4096)


@pytest.fixture()
def config(tmp_path: Path) -> ConfigStore:
    return ConfigStore(directory=tmp_path)


@pytest.fixture()
def secrets(tmp_path: Path) -> SecretsStore:
    return SecretsStore(directory=tmp_path)


@pytest.fixture()
def registry(config: ConfigStore, secrets: SecretsStore) -> ProviderRegistry:
    return ProviderRegistry(config, secrets)


def test_default_registry_covers_all_seven_builtin_types() -> None:
    adapters = default_adapter_registry()
    assert adapters.types() == sorted(KNOWN_PROVIDER_TYPES)


@pytest.mark.parametrize("provider_type", sorted(KNOWN_PROVIDER_TYPES))
def test_register_each_known_provider_type_reads_back(
    registry: ProviderRegistry, provider_type: str
) -> None:
    provider = registry.register(
        type=provider_type,
        name=f"{provider_type} server",
        base_url="http://localhost:9999",
        credential=CREDENTIAL,
    )
    reloaded = registry.get(provider.id)
    assert reloaded is not None
    assert reloaded.type == provider_type
    assert reloaded.name == f"{provider_type} server"
    assert reloaded.base_url == "http://localhost:9999"
    assert registry.get_credential(provider.id) == CREDENTIAL
    assert provider in registry.list()


def test_register_without_credential_is_allowed(registry: ProviderRegistry) -> None:
    # Local loopback providers often require no authentication at all.
    provider = registry.register(type="ollama", name="Local", base_url="http://127.0.0.1:11434")
    assert registry.get_credential(provider.id) is None


def test_credential_can_be_set_replaced_and_removed(
    registry: ProviderRegistry, config: ConfigStore
) -> None:
    provider = registry.register(type="ollama", name="Local", base_url="http://localhost:11434")
    config.upsert_model(ModelInfo(provider_id=provider.id, model_id="kept-model"))

    assert registry.set_credential(provider.id, CREDENTIAL) == provider
    assert registry.get_credential(provider.id) == CREDENTIAL
    replacement = "replacement-credential-secret-456"
    assert registry.set_credential(provider.id, replacement) == provider
    assert registry.get_credential(provider.id) == replacement

    assert registry.remove_credential(provider.id) is True
    assert registry.get_credential(provider.id) is None
    assert registry.remove_credential(provider.id) is True
    assert registry.get(provider.id) == provider
    assert config.list_models(provider.id)[0].model_id == "kept-model"


def test_credential_updates_reject_unknown_provider_and_blank_value(
    registry: ProviderRegistry,
) -> None:
    with pytest.raises(ProviderError):
        registry.set_credential("ghost", CREDENTIAL)
    assert registry.remove_credential("ghost") is False

    provider = registry.register(type="ollama", name="Local", base_url="http://localhost:11434")
    with pytest.raises(ValueError):
        registry.set_credential(provider.id, "  \t ")
    assert registry.get_credential(provider.id) is None


def test_register_unknown_type_is_rejected(registry: ProviderRegistry) -> None:
    with pytest.raises(UnknownProviderTypeError):
        registry.register(type="no-such-provider", name="X", base_url="http://x.example")


def test_register_validates_base_url(registry: ProviderRegistry) -> None:
    with pytest.raises(ValueError):
        registry.register(type="ollama", name="X", base_url="ftp://not-an-http-url")


def test_credential_never_written_to_config_or_provider_record(
    registry: ProviderRegistry, tmp_path: Path
) -> None:
    provider = registry.register(
        type="vllm", name="V", base_url="http://v.example", credential=CREDENTIAL
    )
    config_text = (tmp_path / "config.json").read_text(encoding="utf-8")
    secrets_text = (tmp_path / "secrets.json").read_text(encoding="utf-8")
    assert CREDENTIAL not in config_text  # REQ-100 / HARD-003
    assert CREDENTIAL not in provider.model_dump_json()
    assert CREDENTIAL in secrets_text  # stored in the SecretsStore only


def test_unregister_removes_provider_models_and_credential(
    registry: ProviderRegistry, config: ConfigStore
) -> None:
    provider = registry.register(
        type="omlx", name="O", base_url="http://o.example", credential=CREDENTIAL
    )
    config.upsert_model(ModelInfo(provider_id=provider.id, model_id="m1"))
    assert registry.unregister(provider.id) is True
    assert registry.get(provider.id) is None
    assert config.list_models() == []
    assert registry.get_credential(provider.id) is None
    assert registry.unregister(provider.id) is False


def test_adapter_registry_is_extensible(registry: ProviderRegistry) -> None:
    registry.adapters.register(_CustomAdapter())
    assert registry.adapters.has("custom-echo")
    provider = registry.register(type="custom-echo", name="C", base_url="http://c.example")
    assert provider.type == "custom-echo"


def test_adapter_registry_replaces_same_type() -> None:
    adapters = AdapterRegistry()
    adapters.register(_CustomAdapter())
    first = adapters.get("custom-echo")
    adapters.register(_CustomAdapter())
    assert adapters.get("custom-echo") is not first
    assert adapters.types().count("custom-echo") == 1


def test_adapter_registry_rejects_invalid_adapter() -> None:
    adapters = AdapterRegistry()
    with pytest.raises(ProviderError):
        adapters.register(object())  # type: ignore[arg-type]


def test_adapter_registry_unregister_removed() -> None:
    adapters = AdapterRegistry()
    adapters.register(_CustomAdapter())
    assert adapters.unregister("custom-echo") is True
    assert adapters.unregister("custom-echo") is False
