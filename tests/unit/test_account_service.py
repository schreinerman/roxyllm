"""Unit tests for account and proxy key management (REQ-003, REQ-004).

Proves the management side of the security boundary: high-entropy key
generation, hash-only storage (the plaintext never reaches config.json),
constant-time authentication, account-scoped selection semantics
(HARD-004) and key revocation.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from llmproxy.accounts import (
    AccountError,
    AccountService,
    generate_proxy_key,
)
from llmproxy.providers import ProviderRegistry
from llmproxy.storage.models import Account, Provider
from llmproxy.storage.store import ConfigStore, SecretsStore


@pytest.fixture()
def config(tmp_path: Path) -> ConfigStore:
    return ConfigStore(directory=tmp_path)


@pytest.fixture()
def secrets(tmp_path: Path) -> SecretsStore:
    return SecretsStore(directory=tmp_path)


@pytest.fixture()
def service(config: ConfigStore) -> AccountService:
    return AccountService(config)


@pytest.fixture()
def provider(config: ConfigStore, secrets: SecretsStore) -> Provider:
    return ProviderRegistry(config, secrets).register(
        type="ollama", name="Stub", base_url="http://127.0.0.1:9", credential="cred-1"
    )


# --- Key generation -----------------------------------------------------------


def test_generated_key_is_high_entropy_and_unique() -> None:
    keys = {generate_proxy_key() for _ in range(50)}
    assert len(keys) == 50  # no collisions
    for key in keys:
        # secrets.token_urlsafe(32): 43 chars carrying 256 bits of entropy
        assert len(key) >= 32


# --- Account creation and selection --------------------------------------------


def test_create_account_with_selection(service: AccountService, provider: Provider) -> None:
    account = service.create_account(
        "team-a", provider_ids=[provider.id], model_refs=[f"{provider.id}/llama3"]
    )
    assert account.name == "team-a"
    assert service.get_account(account.id) == account


def test_create_account_rejects_unknown_provider(service: AccountService) -> None:
    with pytest.raises(AccountError, match="not registered"):
        service.create_account("team-a", provider_ids=["missing-provider"])


def test_create_account_rejects_malformed_model_ref(service: AccountService) -> None:
    with pytest.raises(AccountError, match="provider_id>/<model_id>"):
        service.create_account("team-a", model_refs=["no-slash-here"])


def test_set_selection_updates_in_place_and_keeps_keys(
    service: AccountService, provider: Provider
) -> None:
    provider_id = provider.id
    account = service.create_account("team-a")
    key = service.create_proxy_key(account.id)
    updated = service.set_selection(account.id, provider_ids=[provider_id])
    assert updated.provider_ids == [provider_id]
    # The proxy keys survive the selection update (no cascade delete).
    session = service.authenticate(key)
    assert session is not None
    assert session.account.id == account.id


def test_set_selection_rejects_unknown_provider(service: AccountService) -> None:
    account = service.create_account("team-a")
    with pytest.raises(AccountError, match="not registered"):
        service.set_selection(account.id, provider_ids=["missing"])


def test_remove_account_revokes_keys(service: AccountService) -> None:
    account = service.create_account("team-a")
    key = service.create_proxy_key(account.id)
    assert service.remove_account(account.id)
    assert service.authenticate(key) is None
    assert service.list_keys() == []


# --- Proxy keys (REQ-003, REQ-004) ----------------------------------------------


def test_create_key_stores_hash_only(
    service: AccountService, config: ConfigStore, tmp_path: Path
) -> None:
    account = service.create_account("team-a")
    key = service.create_proxy_key(account.id, label="client-1")
    # The plaintext key never reaches config.json (REQ-100, HARD-003).
    config_content = (tmp_path / "config.json").read_text(encoding="utf-8")
    assert key not in config_content
    records = service.list_keys(account.id)
    assert len(records) == 1
    assert records[0].label == "client-1"
    assert key not in records[0].model_dump_json()


def test_authenticate_maps_key_to_account(service: AccountService) -> None:
    account_a = service.create_account("team-a")
    account_b = service.create_account("team-b")
    key_a = service.create_proxy_key(account_a.id)
    key_b = service.create_proxy_key(account_b.id)
    session_a = service.authenticate(key_a)
    session_b = service.authenticate(key_b)
    assert session_a is not None and session_b is not None
    assert session_a.account.id == account_a.id
    assert session_b.account.id == account_b.id
    assert session_a.account.id != session_b.account.id


def test_authenticate_rejects_wrong_and_missing_keys(service: AccountService) -> None:
    account = service.create_account("team-a")
    service.create_proxy_key(account.id)
    assert service.authenticate("wrong-key") is None
    assert service.authenticate(None) is None
    assert service.authenticate("") is None


def test_multiple_keys_per_account(service: AccountService) -> None:
    account = service.create_account("team-a")
    keys = [service.create_proxy_key(account.id, label=f"key-{i}") for i in range(3)]
    assert len(set(keys)) == 3
    for key in keys:
        session = service.authenticate(key)
        assert session is not None
        assert session.account.id == account.id


def test_operator_supplied_key_is_accepted(service: AccountService) -> None:
    account = service.create_account("team-a")
    key = service.create_proxy_key(account.id, plaintext="operator-supplied-key")
    assert key == "operator-supplied-key"
    assert service.authenticate(key) is not None


def test_duplicate_key_rejected(service: AccountService) -> None:
    account = service.create_account("team-a")
    service.create_proxy_key(account.id, plaintext="same-key")
    with pytest.raises(AccountError, match="already registered"):
        service.create_proxy_key(account.id, plaintext="same-key")


def test_key_for_unknown_account_rejected(service: AccountService) -> None:
    with pytest.raises(AccountError, match="does not exist"):
        service.create_proxy_key("missing-account")


def test_revoke_key(service: AccountService) -> None:
    account = service.create_account("team-a")
    key = service.create_proxy_key(account.id)
    record = service.list_keys(account.id)[0]
    assert service.revoke_key(record.key_id)
    assert service.authenticate(key) is None
    assert not service.revoke_key(record.key_id)


# --- Selection semantics (HARD-004) ----------------------------------------------


def test_allows_requires_provider_selection() -> None:
    account = Account(name="team-a", provider_ids=["p1"], model_refs=[])
    assert account.allows("p1", "p1/model-a")  # all models of p1
    assert not account.allows("p2", "p2/model-a")  # other provider
    empty = Account(name="empty")
    assert not empty.allows("p1", "p1/model-a")  # secure by default


def test_allows_restricts_models_when_selection_exists() -> None:
    account = Account(name="team-a", provider_ids=["p1"], model_refs=["p1/model-a"])
    assert account.allows("p1", "p1/model-a")
    assert not account.allows("p1", "p1/model-b")  # outside the selection
