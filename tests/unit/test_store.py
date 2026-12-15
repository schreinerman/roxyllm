"""Unit tests for the llmproxy persistent stores (REQ-001..REQ-005 foundation).

Proves the security design of the storage layer (REQ-100, HARD-001,
HARD-003): proxy keys are stored as hashes only, provider credentials are
separated from the config, secret values never appear in error messages,
and writes are atomic with owner-only permissions on POSIX.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from llmproxy.storage.models import Account, ModelInfo, Provider
from llmproxy.storage.store import (
    CONFIG_FILE_NAME,
    SECRETS_FILE_NAME,
    ConfigStore,
    SecretsStore,
    StorageError,
    default_data_dir,
    hash_proxy_key,
)

PROXY_KEY = "sk-super-secret-proxy-key-1234567890"
CREDENTIAL = "provider-credential-abc987"


@pytest.fixture()
def store(tmp_path: Path) -> ConfigStore:
    return ConfigStore(directory=tmp_path)


@pytest.fixture()
def secrets(tmp_path: Path) -> SecretsStore:
    return SecretsStore(directory=tmp_path)


def _account(store: ConfigStore, name: str = "team-a") -> Account:
    return store.add_account(Account(name=name))


# --- Providers ---------------------------------------------------------------


def test_provider_roundtrip(store: ConfigStore, tmp_path: Path) -> None:
    provider = store.add_provider(
        Provider(type="ollama", name="Local Ollama", base_url="http://localhost:11434")
    )
    reloaded = ConfigStore(directory=tmp_path).get_provider(provider.id)
    assert reloaded is not None
    assert reloaded.type == "ollama"
    assert reloaded.base_url == "http://localhost:11434"


def test_duplicate_provider_id_rejected(store: ConfigStore) -> None:
    provider = Provider(type="ollama", name="A", base_url="http://a.example")
    store.add_provider(provider)
    with pytest.raises(StorageError):
        store.add_provider(provider)


def test_remove_provider_cascades_models(store: ConfigStore) -> None:
    provider = store.add_provider(Provider(type="vllm", name="V", base_url="http://v.example"))
    store.upsert_model(ModelInfo(provider_id=provider.id, model_id="m1"))
    store.upsert_model(ModelInfo(provider_id=provider.id, model_id="m2"))
    assert store.remove_provider(provider.id)
    assert store.list_models() == []


# --- Models ------------------------------------------------------------------


def test_model_upsert_replaces_by_provider_and_id(store: ConfigStore) -> None:
    provider = store.add_provider(Provider(type="omlx", name="O", base_url="http://o.example"))
    store.upsert_model(ModelInfo(provider_id=provider.id, model_id="m1", context_limit=1000))
    store.upsert_model(ModelInfo(provider_id=provider.id, model_id="m1", context_limit=2000))
    models = store.list_models(provider_id=provider.id)
    assert len(models) == 1
    assert models[0].context_limit == 2000


def test_remove_model(store: ConfigStore) -> None:
    provider = store.add_provider(Provider(type="vllm", name="V", base_url="http://v.example"))
    store.upsert_model(ModelInfo(provider_id=provider.id, model_id="m1"))
    assert store.remove_model(provider.id, "m1")
    assert not store.remove_model(provider.id, "m1")


# --- Accounts and proxy keys --------------------------------------------------


def test_account_roundtrip_and_key_mapping(store: ConfigStore, tmp_path: Path) -> None:
    account = _account(store, "team-a")
    reloaded = ConfigStore(directory=tmp_path).get_account(account.id)
    assert reloaded is not None
    assert reloaded.name == "team-a"


def test_remove_account_cascades_proxy_keys(store: ConfigStore) -> None:
    account = _account(store)
    store.add_proxy_key(PROXY_KEY, account.id)
    assert store.remove_account(account.id)
    assert store.list_proxy_keys() == []


def test_add_proxy_key_requires_existing_account(store: ConfigStore) -> None:
    with pytest.raises(StorageError):
        store.add_proxy_key(PROXY_KEY, "missing-account")


def test_add_proxy_key_rejects_duplicate(store: ConfigStore) -> None:
    account = _account(store)
    store.add_proxy_key(PROXY_KEY, account.id)
    with pytest.raises(StorageError):
        store.add_proxy_key(PROXY_KEY, account.id)


def test_proxy_key_resolves_to_account(store: ConfigStore) -> None:
    account = _account(store, "team-a")
    record = store.add_proxy_key(PROXY_KEY, account.id, label="client-1")
    resolved = store.resolve_proxy_key(PROXY_KEY)
    assert resolved is not None
    assert resolved.key_id == record.key_id
    assert resolved.account_id == account.id


def test_resolve_proxy_key_wrong_or_empty_returns_none(store: ConfigStore) -> None:
    account = _account(store)
    store.add_proxy_key(PROXY_KEY, account.id)
    assert store.resolve_proxy_key("wrong-key") is None
    assert store.resolve_proxy_key("") is None


def test_proxy_key_stored_as_hash_only(store: ConfigStore, tmp_path: Path) -> None:
    # REQ-100 / HARD-003: the plaintext key must never reach the disk.
    account = _account(store)
    store.add_proxy_key(PROXY_KEY, account.id)
    config_text = (tmp_path / CONFIG_FILE_NAME).read_text(encoding="utf-8")
    assert PROXY_KEY not in config_text
    assert hash_proxy_key(PROXY_KEY) in config_text


# --- Secrets separation -------------------------------------------------------


def test_secrets_roundtrip(secrets: SecretsStore, tmp_path: Path) -> None:
    secrets.set_credential("provider-1", CREDENTIAL)
    reloaded = SecretsStore(directory=tmp_path).get_credential("provider-1")
    assert reloaded == CREDENTIAL
    assert secrets.list_provider_ids() == ["provider-1"]
    assert secrets.delete_credential("provider-1")
    assert secrets.get_credential("provider-1") is None


def test_credentials_are_separate_from_config(store: ConfigStore, secrets: SecretsStore,
                                            tmp_path: Path) -> None:
    # HARD-001: provider credentials live only in the secrets store.
    provider = store.add_provider(Provider(type="ollama", name="O", base_url="http://o.example"))
    secrets.set_credential(provider.id, CREDENTIAL)
    config_text = (tmp_path / CONFIG_FILE_NAME).read_text(encoding="utf-8")
    assert CREDENTIAL not in config_text
    assert secrets.get_credential(provider.id) == CREDENTIAL


def test_error_messages_never_leak_secrets(store: ConfigStore, secrets: SecretsStore) -> None:
    # REQ-100 / HARD-003: secret values never appear in error messages.
    with pytest.raises(StorageError) as duplicate:
        account = _account(store)
        store.add_proxy_key(PROXY_KEY, account.id)
        store.add_proxy_key(PROXY_KEY, account.id)
    assert PROXY_KEY not in str(duplicate.value)
    assert hash_proxy_key(PROXY_KEY) not in str(duplicate.value)
    with pytest.raises(StorageError) as empty_provider:
        secrets.set_credential("  ", CREDENTIAL)
    assert CREDENTIAL not in str(empty_provider.value)


# --- File handling -------------------------------------------------------------


def test_writes_are_atomic_and_leave_no_temp_files(store: ConfigStore, tmp_path: Path) -> None:
    account = _account(store)
    store.add_proxy_key(PROXY_KEY, account.id)
    leftovers = [p for p in tmp_path.iterdir() if p.name.endswith(".tmp")]
    assert leftovers == []


def test_corrupt_config_raises_storage_error(tmp_path: Path) -> None:
    (tmp_path / CONFIG_FILE_NAME).write_text("{not json", encoding="utf-8")
    with pytest.raises(StorageError):
        ConfigStore(directory=tmp_path)


def test_file_permissions_are_owner_only(tmp_path: Path) -> None:
    # POSIX only: directory 0o700, config and secrets file 0o600.
    if os.name != "posix":
        pytest.skip("file permission bits apply on POSIX only")
    data_dir = tmp_path / "llmproxy-data"
    store = ConfigStore(directory=data_dir)
    secrets = SecretsStore(directory=data_dir)
    store.add_account(Account(name="team-a"))
    secrets.set_credential("provider-1", CREDENTIAL)
    assert data_dir.stat().st_mode & 0o777 == 0o700
    assert (data_dir / CONFIG_FILE_NAME).stat().st_mode & 0o777 == 0o600
    assert (data_dir / SECRETS_FILE_NAME).stat().st_mode & 0o777 == 0o600


def test_config_file_is_created_with_owner_permissions(tmp_path: Path) -> None:
    if os.name != "posix":
        pytest.skip("file permission bits apply on POSIX only")
    data_dir = tmp_path / "llmproxy-data"
    store = ConfigStore(directory=data_dir)
    store.add_account(Account(name="team-a"))
    assert (data_dir / CONFIG_FILE_NAME).exists()
    assert (data_dir / CONFIG_FILE_NAME).stat().st_mode & 0o777 == 0o600


def test_default_data_dir_respects_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("LLMPROXY_DATA_DIR", str(tmp_path / "custom"))
    assert default_data_dir() == tmp_path / "custom"
    monkeypatch.delenv("LLMPROXY_DATA_DIR")
    assert default_data_dir() == Path.home() / ".llmproxy"


def test_json_payload_is_valid_json(store: ConfigStore, tmp_path: Path) -> None:
    _account(store)
    payload = json.loads((tmp_path / CONFIG_FILE_NAME).read_text(encoding="utf-8"))
    assert set(payload) >= {"providers", "models", "accounts", "proxy_keys"}
