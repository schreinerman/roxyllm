"""Unit tests for bridge token management and the llmproxy bridge CLI (Task #0015).

Proves the security design of the bridge credential class (REQ-100,
HARD-003, same pattern as proxy keys):

- generated tokens carry 256 bits of entropy and are unique;
- only the SHA-256 hash is persisted - the plaintext token never enters
  the config file, listings, or error messages;
- duplicate tokens are rejected;
- the bound provider record has the deterministic id ``bridge-<token_id>``
  and survives reconnects IN PLACE (scanned models are kept);
- the ``llmproxy bridge add/list/revoke`` CLI shows the plaintext exactly
  once at creation and never again.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from llmproxy import __main__ as llmproxy_cli
from llmproxy.bridge.service import (
    BRIDGE_PROVIDER_TYPE,
    BridgeError,
    BridgeService,
    bridge_provider_id,
    generate_bridge_token,
)
from llmproxy.storage.models import ModelInfo
from llmproxy.storage.store import ConfigStore


@pytest.fixture()
def store(tmp_path: Path) -> ConfigStore:
    return ConfigStore(directory=tmp_path)


@pytest.fixture()
def service(store: ConfigStore) -> BridgeService:
    return BridgeService(store)


# --- Token generation and storage ---------------------------------------------------


def test_generated_tokens_have_high_entropy_and_are_unique() -> None:
    tokens = {generate_bridge_token() for _ in range(50)}
    assert len(tokens) == 50
    for token in tokens:
        # secrets.token_urlsafe(32) -> 43 URL-safe characters (256 bits).
        assert len(token) == 43
        assert token.isprintable() and " " not in token


def test_store_keeps_hash_only_and_resolves_plaintext(
    store: ConfigStore, service: BridgeService
) -> None:
    record, plaintext = service.create_token(label="laptop")
    # The record carries the hash, never the plaintext.
    assert record.token_hash != plaintext
    assert len(record.token_hash) == 64  # SHA-256 hex digest
    assert service.authenticate(plaintext) is not None
    assert service.authenticate(plaintext).token_id == record.token_id  # type: ignore[union-attr]
    assert service.authenticate("wrong-token") is None
    assert service.authenticate(None) is None
    assert service.authenticate("") is None
    # The plaintext is NOT in the persisted config file (hash only).
    config_file = store.directory / "config.json"
    raw = config_file.read_text(encoding="utf-8")
    assert plaintext not in raw
    assert record.token_hash in raw


def test_duplicate_token_is_rejected(service: BridgeService) -> None:
    service.create_token(plaintext="duplicate-bridge-token-123")
    with pytest.raises(BridgeError, match="already registered"):
        service.create_token(plaintext="duplicate-bridge-token-123")


def test_list_tokens_never_contains_token_material(service: BridgeService) -> None:
    record, plaintext = service.create_token(label="phone")
    records = service.list_tokens()
    assert [item.token_id for item in records] == [record.token_id]
    assert plaintext not in json.dumps(
        [item.model_dump(mode="json") for item in records]
    )
    assert not hasattr(records[0], "plaintext")


def test_revoke_removes_token(service: BridgeService) -> None:
    record, plaintext = service.create_token()
    assert service.revoke_token(record.token_id) is True
    assert service.get_token(record.token_id) is None
    assert service.authenticate(plaintext) is None
    assert service.revoke_token(record.token_id) is False


# --- Bound provider record ------------------------------------------------------------


def test_upsert_provider_has_deterministic_id(store: ConfigStore, service: BridgeService) -> None:
    record, _ = service.create_token()
    provider = service.upsert_bridge_provider(
        token_id=record.token_id, name="Local Laptop", provider_url="https://127.0.0.1:8000/"
    )
    assert provider.id == bridge_provider_id(record.token_id) == f"bridge-{record.token_id}"
    assert provider.type == BRIDGE_PROVIDER_TYPE
    # The Provider model normalizes the URL (no trailing slash).
    assert provider.base_url == "https://127.0.0.1:8000"
    assert store.get_provider(provider.id) is not None


def test_upsert_provider_updates_in_place_and_keeps_models(
    store: ConfigStore, service: BridgeService
) -> None:
    record, _ = service.create_token()
    provider = service.upsert_bridge_provider(
        token_id=record.token_id, name="Old Name", provider_url="http://127.0.0.1:8000"
    )
    store.upsert_model(ModelInfo(provider_id=provider.id, model_id="local-model"))
    created_at = provider.created_at

    # A reconnecting bridge declares a new name/URL: the record is replaced
    # IN PLACE - the scanned model survives (no cascade delete).
    updated = service.upsert_bridge_provider(
        token_id=record.token_id, name="New Name", provider_url="http://127.0.0.1:9000"
    )
    assert updated.id == provider.id
    assert updated.name == "New Name"
    assert updated.base_url == "http://127.0.0.1:9000"
    assert updated.created_at == created_at
    assert [model.model_id for model in store.list_models(provider.id)] == ["local-model"]


def test_upsert_provider_rejects_invalid_url(service: BridgeService) -> None:
    record, _ = service.create_token()
    with pytest.raises(ValueError):
        service.upsert_bridge_provider(
            token_id=record.token_id, name="X", provider_url="ftp://127.0.0.1"
        )


# --- llmproxy bridge CLI ----------------------------------------------------------------


@pytest.fixture()
def cli_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the CLI at an isolated data directory."""
    data_dir = tmp_path / "data"
    monkeypatch.setenv("LLMPROXY_DATA_DIR", str(data_dir))
    return data_dir


def test_cli_bridge_add_shows_token_exactly_once(
    cli_env: Path, capsys: pytest.CaptureFixture
) -> None:
    assert llmproxy_cli.main(["bridge", "add", "--label", "laptop"]) == 0
    out = capsys.readouterr()
    lines = [line for line in out.out.splitlines() if line.strip()]
    # One-time delivery: a header line (with the record id) plus the
    # plaintext token on its own line.
    assert len(lines) == 2
    assert lines[0].startswith("bridge token 'laptop' (")
    token = lines[1]
    assert len(token) == 43
    assert "shown once" in out.err
    assert "llm-proxy-bridge -u <proxy-url> -t <token>" in out.err
    # The plaintext never reaches the config file.
    raw = (cli_env / "config.json").read_text(encoding="utf-8")
    assert token not in raw


def test_cli_bridge_list_hides_token_material(
    cli_env: Path, capsys: pytest.CaptureFixture
) -> None:
    llmproxy_cli.main(["bridge", "add", "--label", "laptop"])
    out = capsys.readouterr()
    token = out.out.strip().splitlines()[-1]  # header line + token line

    assert llmproxy_cli.main(["bridge", "list"]) == 0
    listing = capsys.readouterr().out
    assert token not in listing
    assert "label=laptop" in listing

    # Empty listing wording: revoke the token, then list again.
    service = BridgeService(ConfigStore(directory=cli_env))
    service.revoke_token(service.list_tokens()[0].token_id)
    assert llmproxy_cli.main(["bridge", "list"]) == 0
    assert capsys.readouterr().out.strip() == "no bridge tokens"


def test_cli_bridge_add_reads_token_from_env(
    cli_env: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    monkeypatch.setenv("MY_BRIDGE_TOKEN", "operator-supplied-bridge-token-1")
    assert llmproxy_cli.main(["bridge", "add", "--token-env", "MY_BRIDGE_TOKEN"]) == 0
    capsys.readouterr()
    store = ConfigStore(directory=cli_env)
    record = store.resolve_bridge_token("operator-supplied-bridge-token-1")
    assert record is not None


def test_cli_bridge_revoke(cli_env: Path, capsys: pytest.CaptureFixture) -> None:
    llmproxy_cli.main(["bridge", "add"])
    token = capsys.readouterr().out.strip().splitlines()[-1]  # header + token
    record = ConfigStore(directory=cli_env).resolve_bridge_token(token)
    assert record is not None

    assert llmproxy_cli.main(["bridge", "revoke", record.token_id]) == 0
    assert "revoked" in capsys.readouterr().out
    assert llmproxy_cli.main(["bridge", "revoke", record.token_id]) == 1
    assert "not found" in capsys.readouterr().err
