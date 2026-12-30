"""Task #0098: V2-only openconfig export and its default model alias."""

from __future__ import annotations

import json

from roxyllm.proxy.openconfig import build_openconfig
from roxyllm.storage.models import Account, ModelInfo, Provider


def _provider(provider_id: str) -> Provider:
    return Provider(
        id=provider_id,
        type="ollama",
        name=provider_id,
        base_url=f"http://{provider_id}.example",
    )


def _document(account: Account, models: list[ModelInfo]) -> dict:
    providers = [_provider(model.provider_id) for model in models]
    return build_openconfig(
        account=account,
        models=models,
        providers=providers,
        api_key="client-key",
        base_url="http://proxy.example",
    )


def test_export_is_v2_only_and_default_entry_aliases_the_account_default() -> None:
    models = [
        ModelInfo(
            provider_id="raw-a",
            model_id="shared",
            display_name="Alpha model",
            aliases=["alpha"],
            context_limit=1000,
            output_limit=100,
        ),
        ModelInfo(
            provider_id="raw-b",
            model_id="shared",
            context_limit=2000,
            output_limit=200,
        ),
    ]
    account = Account(
        name="team",
        provider_ids=["raw-a", "raw-b"],
        default_model="raw-b/shared",
    )

    document = _document(account, models)

    assert set(document) == {"$schema", "providers", "model"}
    assert "provider" not in document
    assert set(document["providers"]) == {"roxyllm"}
    exported_models = document["providers"]["roxyllm"]["models"]
    assert set(exported_models) == {"alpha", "shared-1", "default"}
    for handle in ("alpha", "shared-1"):
        assert exported_models[handle]["name"] == handle
        assert exported_models[handle]["modelID"] == handle
    assert exported_models["default"]["name"] == "default"
    assert exported_models["default"]["modelID"] == "shared-1"
    assert exported_models["default"]["capabilities"] == exported_models["shared-1"]["capabilities"]
    assert exported_models["default"]["limit"] == exported_models["shared-1"]["limit"]
    assert document["model"] == "roxyllm/default"
    assert "Alpha model" not in json.dumps(document)


def test_default_entry_uses_the_deterministic_fallback() -> None:
    models = [
        ModelInfo(provider_id="raw-a", model_id="first"),
        ModelInfo(provider_id="raw-a", model_id="second"),
    ]
    account = Account(name="team", provider_ids=["raw-a"])

    document = _document(account, models)

    exported_models = document["providers"]["roxyllm"]["models"]
    assert document["model"] == "roxyllm/default"
    assert exported_models["default"]["modelID"] == "first"


def test_export_without_reachable_models_has_only_an_empty_v2_provider_map() -> None:
    document = _document(Account(name="empty", provider_ids=[]), [])

    assert document == {
        "$schema": "https://opencode.ai/config.json",
        "providers": {},
    }


def test_default_alias_does_not_overwrite_a_concrete_model_named_default() -> None:
    models = [
        ModelInfo(provider_id="raw-a", model_id="default"),
        ModelInfo(provider_id="raw-a", model_id="other"),
    ]
    account = Account(
        name="team",
        provider_ids=["raw-a"],
        default_model="raw-a/other",
    )

    document = _document(account, models)

    exported_models = document["providers"]["roxyllm"]["models"]
    assert set(exported_models) == {"default-1", "other", "default"}
    assert exported_models["default-1"]["modelID"] == "default-1"
    assert exported_models["default"]["modelID"] == "other"
    assert document["model"] == "roxyllm/default"
