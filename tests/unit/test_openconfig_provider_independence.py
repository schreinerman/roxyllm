"""Task #0093: provider-independent client defaults and model identifiers."""

from __future__ import annotations

import json

from roxyllm.proxy.model_views import client_model_views, matching_client_models
from roxyllm.proxy.openconfig import build_openconfig
from roxyllm.storage.models import Account, ModelInfo, Provider


def _provider(provider_id: str, name: str) -> Provider:
    return Provider(
        id=provider_id,
        type="ollama",
        name=name,
        base_url=f"http://{provider_id}.example",
    )


def test_export_uses_one_provider_and_provider_independent_identifiers() -> None:
    providers = [_provider("raw-a", "Backend A"), _provider("raw-b", "Backend B")]
    models = [
        ModelInfo(
            provider_id="raw-a",
            model_id="shared",
            aliases=["alpha"],
        ),
        ModelInfo(provider_id="raw-b", model_id="shared"),
    ]
    account = Account(
        name="team",
        provider_ids=["raw-a", "raw-b"],
        default_model="raw-b/shared",
    )

    document = build_openconfig(
        account=account,
        models=models,
        providers=providers,
        api_key="client-key",
        base_url="http://proxy.example",
    )

    assert "provider" not in document
    assert set(document["providers"]) == {"roxyllm"}
    assert document["providers"]["roxyllm"]["name"] == "roxyllm"
    assert document["model"] == "roxyllm/default"
    models_by_handle = document["providers"]["roxyllm"]["models"]
    assert set(models_by_handle) == {"alpha", "shared-1", "default"}
    for handle in ("alpha", "shared-1"):
        assert models_by_handle[handle]["modelID"] == handle
        assert models_by_handle[handle]["name"] == handle
    assert models_by_handle["default"]["name"] == "default"
    assert models_by_handle["default"]["modelID"] == "shared-1"
    exported = json.dumps(document)
    for internal_value in (
        "Backend A",
        "Backend B",
        "raw-a",
        "raw-b",
        "raw-a/shared",
        "raw-b/shared",
        "http://raw-a.example",
        "http://raw-b.example",
    ):
        assert internal_value not in exported


def test_client_selector_is_provider_independent_and_legacy_selector_still_matches() -> None:
    providers = [_provider("raw-a", "Backend A"), _provider("raw-b", "Backend B")]
    models = [
        ModelInfo(provider_id="raw-a", model_id="shared", aliases=["alpha"]),
        ModelInfo(provider_id="raw-b", model_id="shared"),
    ]
    account = Account(name="team", provider_ids=["raw-a", "raw-b"])

    views = client_model_views(account, models, providers)
    by_ref = {view.model.ref: view for view in views}

    assert by_ref["raw-a/shared"].selector == "roxyllm/alpha"
    assert by_ref["raw-b/shared"].selector == "roxyllm/shared-1"
    assert matching_client_models(views, "roxyllm/alpha") == [by_ref["raw-a/shared"]]
    assert matching_client_models(views, "Backend A/alpha") == [by_ref["raw-a/shared"]]


def test_client_provider_handle_avoids_a_raw_provider_id_collision() -> None:
    providers = [_provider("roxyllm", "Backend R"), _provider("raw-b", "Backend B")]
    models = [
        ModelInfo(provider_id="roxyllm", model_id="llama3"),
        ModelInfo(provider_id="raw-b", model_id="mistral"),
    ]
    account = Account(name="team", provider_ids=["roxyllm", "raw-b"])

    views = client_model_views(account, models, providers)

    assert {view.provider_handle for view in views} == {"roxyllm-1"}
    assert {view.selector for view in views} == {"roxyllm-1/llama3", "roxyllm-1/mistral"}
    assert matching_client_models(views, "Backend R/llama3") == [
        next(view for view in views if view.model.ref == "roxyllm/llama3")
    ]
