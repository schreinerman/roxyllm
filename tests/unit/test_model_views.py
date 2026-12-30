"""Tests for friendly, account-scoped client model handles (Task #0054)."""

from __future__ import annotations

from roxyllm.proxy.model_views import (
    client_model_views,
    default_client_model,
    matching_client_models,
)
from roxyllm.storage.models import Account, ModelInfo, Provider


def _provider(provider_id: str, name: str) -> Provider:
    return Provider(
        id=provider_id,
        type="ollama",
        name=name,
        base_url=f"http://{provider_id}.example",
    )


def test_views_use_friendly_handles_aliases_and_default() -> None:
    providers = [_provider("raw-a", "Backend A"), _provider("raw-b", "Backend B")]
    models = [
        ModelInfo(
            provider_id="raw-a",
            model_id="qwen3",
            display_name="Qwen 3",
            aliases=["coder"],
        ),
        ModelInfo(provider_id="raw-b", model_id="mistral"),
    ]
    account = Account(
        name="team",
        provider_ids=["raw-a", "raw-b"],
        default_model="raw-b/mistral",
    )

    views = client_model_views(account, models, providers)
    by_ref = {view.model.ref: view for view in views}

    assert by_ref["raw-a/qwen3"].handle == "coder"
    assert by_ref["raw-a/qwen3"].label == "Qwen 3 (alias: coder)"
    assert by_ref["raw-a/qwen3"].selector == "roxyllm/coder"
    assert by_ref["raw-b/mistral"].handle == "mistral"
    assert default_client_model(account, views).model.ref == "raw-b/mistral"
    assert matching_client_models(views, "coder") == [by_ref["raw-a/qwen3"]]
    assert matching_client_models(views, "roxyllm/coder") == [by_ref["raw-a/qwen3"]]
    assert matching_client_models(views, "Backend A/coder") == [by_ref["raw-a/qwen3"]]
    assert all("raw-a" not in view.selector for view in views)
    assert all("raw-b" not in view.selector for view in views)


def test_duplicate_model_ids_get_unique_handles_but_stay_ambiguous() -> None:
    providers = [_provider("raw-a", "Backend A"), _provider("raw-b", "Backend B")]
    models = [
        ModelInfo(provider_id="raw-a", model_id="llama3"),
        ModelInfo(provider_id="raw-b", model_id="llama3"),
    ]
    account = Account(name="team", provider_ids=["raw-a", "raw-b"])

    views = client_model_views(account, models, providers)
    handles = [view.handle for view in views]

    assert len(set(handles)) == 2
    assert set(handles) == {"llama3-1", "llama3-2"}
    assert matching_client_models(views, "llama3") == []
    for view in views:
        assert matching_client_models(views, view.handle) == [view]


def test_duplicate_aliases_use_unique_fallbacks() -> None:
    providers = [_provider("raw-a", "Backend A"), _provider("raw-b", "Backend B")]
    models = [
        ModelInfo(provider_id="raw-a", model_id="qwen3", aliases=["coder"]),
        ModelInfo(provider_id="raw-b", model_id="mistral", aliases=["coder"]),
    ]
    account = Account(name="team", provider_ids=["raw-a", "raw-b"])

    views = client_model_views(account, models, providers)
    handles = [view.handle for view in views]

    assert len(set(handles)) == 2
    assert "coder" not in handles
    assert matching_client_models(views, "coder") == []


def test_account_alias_binding_selects_the_shared_handle() -> None:
    providers = [_provider("raw-a", "Backend A"), _provider("raw-b", "Backend B")]
    models = [
        ModelInfo(provider_id="raw-a", model_id="qwen3", aliases=["coder"]),
        ModelInfo(provider_id="raw-b", model_id="mistral", aliases=["coder"]),
    ]
    account = Account(
        name="team",
        provider_ids=["raw-a", "raw-b"],
        alias_targets={"coder": "raw-b/mistral"},
    )

    views = client_model_views(account, models, providers)
    bound = matching_client_models(views, "coder")

    assert [view.model.ref for view in bound] == ["raw-b/mistral"]


def test_models_share_one_logical_client_provider_and_keep_legacy_selector() -> None:
    provider = _provider("raw-a", "Backend A")
    models = [
        ModelInfo(provider_id="raw-a", model_id="llama3"),
        ModelInfo(provider_id="raw-a", model_id="qwen3"),
    ]
    account = Account(name="team", provider_ids=["raw-a"])

    views = client_model_views(account, models, [provider])

    assert {view.provider_handle for view in views} == {"roxyllm"}
    assert {view.legacy_selector for view in views} == {
        "Backend A/llama3",
        "Backend A/qwen3",
    }


def test_views_remain_scoped_to_the_account_selection() -> None:
    providers = [_provider("raw-a", "Backend A"), _provider("raw-b", "Backend B")]
    models = [
        ModelInfo(provider_id="raw-a", model_id="llama3"),
        ModelInfo(provider_id="raw-b", model_id="mistral"),
    ]
    account = Account(name="team", provider_ids=["raw-a"])

    views = client_model_views(account, models, providers)

    assert [view.model.ref for view in views] == ["raw-a/llama3"]
    assert matching_client_models(views, "mistral") == []
