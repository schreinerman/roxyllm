"""Unit tests for the roxyllm storage data models (REQ-001..REQ-004)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from roxyllm.storage.models import (
    KNOWN_PROVIDER_TYPES,
    Account,
    Modality,
    ModelInfo,
    Provider,
    ProxyKeyRecord,
)


def _provider(**overrides: object) -> Provider:
    data: dict = {"type": "ollama", "name": "Local Ollama", "base_url": "http://localhost:11434"}
    data.update(overrides)
    return Provider(**data)  # type: ignore[arg-type]


def test_provider_accepts_all_known_types() -> None:
    for provider_type in KNOWN_PROVIDER_TYPES:
        assert _provider(type=provider_type).type == provider_type


def test_provider_type_is_extensible() -> None:
    # REQ-001: the provider list must be extensible - unknown types are allowed.
    assert _provider(type="my-custom-provider").type == "my-custom-provider"


def test_provider_base_url_must_be_http() -> None:
    with pytest.raises(ValidationError):
        _provider(base_url="ftp://example.com")


def test_provider_base_url_trailing_slash_is_stripped() -> None:
    provider = _provider(base_url="http://localhost:11434/v1/")
    assert provider.base_url == "http://localhost:11434/v1"


def test_provider_rejects_empty_name() -> None:
    with pytest.raises(ValidationError):
        _provider(name="   ")


def test_model_ref_format() -> None:
    model = ModelInfo(provider_id="p1", model_id="llama3")
    assert model.ref == "p1/llama3"


def test_model_defaults_to_text_modality() -> None:
    model = ModelInfo(provider_id="p1", model_id="m1")
    assert model.input_modalities == [Modality.TEXT]
    assert model.output_modalities == [Modality.TEXT]
    assert model.attachment is False
    assert model.auto_detected is True


def test_model_parameters_can_be_set_manually() -> None:
    # REQ-002 manual path: user selects parameters, auto_detected is False.
    model = ModelInfo(
        provider_id="p1",
        model_id="m1",
        input_modalities=[Modality.TEXT, Modality.IMAGE],
        output_modalities=[Modality.TEXT],
        attachment=True,
        context_limit=262144,
        output_limit=32768,
        auto_detected=False,
    )
    assert model.input_modalities == [Modality.TEXT, Modality.IMAGE]
    assert model.context_limit == 262144


def test_model_limits_must_be_positive() -> None:
    with pytest.raises(ValidationError):
        ModelInfo(provider_id="p1", model_id="m1", context_limit=0)
    with pytest.raises(ValidationError):
        ModelInfo(provider_id="p1", model_id="m1", output_limit=-5)


def test_model_defaults_to_no_aliases() -> None:
    # Task #0032: aliases are optional and default to an empty list.
    model = ModelInfo(provider_id="p1", model_id="m1")
    assert model.aliases == []


def test_model_aliases_are_stripped() -> None:
    model = ModelInfo(provider_id="p1", model_id="m1", aliases=[" fast ", "slow"])
    assert model.aliases == ["fast", "slow"]


def test_model_alias_must_not_be_empty() -> None:
    with pytest.raises(ValidationError):
        ModelInfo(provider_id="p1", model_id="m1", aliases=["   "])


def test_model_alias_must_not_contain_slash() -> None:
    # A "/" would look like a full <provider_id>/<model_id> reference.
    with pytest.raises(ValidationError):
        ModelInfo(provider_id="p1", model_id="m1", aliases=["p1/m1"])


def test_proxy_key_hash_must_be_sha256_hex() -> None:
    with pytest.raises(ValidationError):
        ProxyKeyRecord(key_hash="too-short", account_id="a1")
    record = ProxyKeyRecord(key_hash="a" * 64, account_id="a1")
    assert record.key_hash == "a" * 64


def test_proxy_key_rejects_empty_account() -> None:
    with pytest.raises(ValidationError):
        ProxyKeyRecord(key_hash="a" * 64, account_id="  ")


def test_account_allows_model() -> None:
    account = Account(name="team-a", model_refs=["p1/llama3", "p2/mistral"])
    assert account.allows_model("p1/llama3")
    assert not account.allows_model("p1/gpt")


def test_account_rejects_empty_name() -> None:
    with pytest.raises(ValidationError):
        Account(name="")


# --- Account alias bindings (Task #0044, ADR-0005) ---------------------------------


def test_account_alias_targets_default_to_empty() -> None:
    account = Account(name="team-a")
    assert account.alias_targets == {}


def test_account_alias_target_accepts_valid_binding() -> None:
    account = Account(name="team-a", alias_targets={"coder": "prov-1/qwen3"})
    assert account.alias_targets == {"coder": "prov-1/qwen3"}


def test_account_alias_target_rejects_malformed_reference() -> None:
    with pytest.raises(ValidationError, match="provider_id>/<model_id>"):
        Account(name="team-a", alias_targets={"coder": "no-slash-here"})
    with pytest.raises(ValidationError, match="provider_id>/<model_id>"):
        Account(name="team-a", alias_targets={"coder": "prov-1/"})


def test_account_alias_name_rejects_slash_and_empty() -> None:
    with pytest.raises(ValidationError, match="must not contain '/'"):
        Account(name="team-a", alias_targets={"co/dery": "prov-1/qwen3"})
    with pytest.raises(ValidationError, match="must not be empty"):
        Account(name="team-a", alias_targets={"   ": "prov-1/qwen3"})
