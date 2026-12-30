"""Tests for the openconfig.json export (REQ-005, HARD-002/004).

Runs the real FastAPI app with ``TestClient`` and proves the acceptance
criteria of Task #0005:

- an authenticated client downloads an ``openconfig.json`` in the
  opencode config format (``$schema`` + the example shape of Task #0001)
  containing the proxy baseURL, the client's OWN proxy key, and all
  models of the account with their parameters (modalities, attachment,
  context/output limits) and a default ``model`` entry;
- unauthenticated (or wrong-key) downloads are rejected (401);
- the export is scoped to the account (HARD-004) and never contains
  provider credentials, other keys, or key material in logs (REQ-100,
  HARD-001, HARD-003).

The shape validation uses the OpenCode V2 config shape (the schema
reference ``https://opencode.ai/config.json``). Task #0098 requires only
the V2-native ``providers`` block, matching model handles, and an
additional ``default`` alias for the account default.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from roxyllm.accounts import AccountService
from roxyllm.providers import ProviderRegistry
from roxyllm.proxy.server import create_app
from roxyllm.storage.models import Modality, ModelInfo
from roxyllm.storage.store import ConfigStore, SecretsStore

PROVIDER_CREDENTIAL = "provider-secret-credential-54321"

#: The OpenCode V2 config shape every export must match. Map keys are
#: placeholders; the schema and package values are checked by value.
OPENCODE_EXAMPLE = {
    "$schema": "https://opencode.ai/config.json",
    "providers": {
        "roxyllm": {
            "name": "roxyllm",
            "package": "@ai-sdk/openai-compatible",
            "settings": {
                "baseURL": "http://192.168.1.142:8000/v1",
                "apiKey": "myapikey",
            },
            "models": {
                "Qwen4-35B-A3B-oQ8e-mtp": {
                    "modelID": "Qwen4-35B-A3B-oQ8e-mtp",
                    "name": "Qwen4-35B-A3B-oQ8e-mtp",
                    "capabilities": {
                        "input": ["text", "image"],
                        "output": ["text"],
                    },
                    "limit": {"context": 262144, "output": 32768},
                },
                "default": {
                    "modelID": "Qwen4-35B-A3B-oQ8e-mtp",
                    "name": "default",
                    "capabilities": {
                        "input": ["text", "image"],
                        "output": ["text"],
                    },
                    "limit": {"context": 262144, "output": 32768},
                },
            },
        }
    },
    "model": "roxyllm/default",
}

#: Schema-level constants of the example that must match by value (the
#: rest of the string values - hosts, keys, names, ids - are placeholders).
SHAPE_CONSTANTS = frozenset({
    "https://opencode.ai/config.json",
    "@ai-sdk/openai-compatible",
})


def assert_matches_shape(example, actual, path: str = "$") -> None:
    """Every key of the example exists in ``actual`` with the same type.

    Object values are checked recursively; the example's map keys are
    placeholders (provider/model ids), so map levels are validated entry
    by entry against the example template instead of by key name. Extra
    keys in ``actual`` are allowed (the schema does not forbid them).
    Schema-level constants (the $schema URL, the package) are checked by
    value; host names, keys and names are placeholders (type only).
    """
    if isinstance(example, dict):
        assert isinstance(actual, dict), f"{path}: expected an object"
        for key, value in example.items():
            assert key in actual, f"{path}: missing key '{key}'"
            if isinstance(value, dict) and key in ("providers", "models"):
                # Map level: keys are ids; validate every entry instead.
                assert actual[key], f"{path}.{key}: map must not be empty"
                template = next(iter(value.values()))
                for entry_key, entry in actual[key].items():
                    assert_matches_shape(template, entry, f"{path}.{key}[{entry_key}]")
            else:
                assert_matches_shape(value, actual[key], f"{path}.{key}")
    elif isinstance(example, list):
        assert isinstance(actual, list), f"{path}: expected an array"
        assert actual, f"{path}: array must not be empty"
        assert_matches_shape(example[0], actual[0], f"{path}[0]")
    else:
        assert type(actual) is type(example), (
            f"{path}: expected {type(example).__name__}, got {type(actual).__name__}"
        )
        if example in SHAPE_CONSTANTS:
            assert actual == example, f"{path}: {actual!r} does not match the schema const"


@pytest.fixture()
def environment(tmp_path: Path):
    """Stores with two providers, three models, two accounts, two keys.

    Account A selects provider A and ONLY the model ``llama3`` (full
    parameters); account B selects provider B with no model list (all of
    B's models). Returns ``(client, key_a, key_b, provider_a, provider_b)``.
    """
    config = ConfigStore(directory=tmp_path)
    secrets = SecretsStore(directory=tmp_path)
    registry = ProviderRegistry(config, secrets)
    provider_a = registry.register(
        type="vllm", name="Backend A", base_url="http://a.example",
        credential=PROVIDER_CREDENTIAL,
    )
    provider_b = registry.register(
        type="ollama", name="Backend B", base_url="http://b.example",
        credential="credential-b",
    )
    config.upsert_model(
        ModelInfo(
            provider_id=provider_a.id,
            model_id="llama3",
            display_name="Llama 3 70B",
            input_modalities=[Modality.TEXT, Modality.IMAGE],
            output_modalities=[Modality.TEXT],
            attachment=True,
            context_limit=262144,
            output_limit=32768,
        )
    )
    config.upsert_model(ModelInfo(provider_id=provider_a.id, model_id="qwen3"))
    config.upsert_model(
        ModelInfo(
            provider_id=provider_b.id,
            model_id="mistral",
            output_modalities=[Modality.TEXT],
        )
    )

    accounts = AccountService(config)
    account_a = accounts.create_account(
        "team-a", provider_ids=[provider_a.id], model_refs=[f"{provider_a.id}/llama3"]
    )
    account_b = accounts.create_account("team-b", provider_ids=[provider_b.id])
    account_empty = accounts.create_account("team-empty")  # reaches nothing
    key_a = accounts.create_proxy_key(account_a.id, label="client-a")
    key_b = accounts.create_proxy_key(account_b.id, label="client-b")
    key_empty = accounts.create_proxy_key(account_empty.id, label="client-empty")

    app = create_app(config=config, secrets=secrets)
    client = TestClient(app)
    return client, key_a, key_b, key_empty, provider_a, provider_b


def _bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def _export(client: TestClient, key: str) -> dict:
    response = client.get("/openconfig.json", headers=_bearer(key))
    assert response.status_code == 200
    return response.json()


# --- REQ-005: unauthenticated download is rejected (HARD-002) ----------------------


def test_export_rejects_missing_or_wrong_proxy_key(environment) -> None:
    client, key_a, *_ = environment
    bad_headers = (
        {},
        _bearer("wrong-key"),
        {"Authorization": "Basic abc"},
        {"Authorization": "Bearer"},
    )
    for headers in bad_headers:
        response = client.get("/openconfig.json", headers=headers)
        assert response.status_code == 401
        assert response.headers["www-authenticate"] == "Bearer"


# --- REQ-005: the export shape matches the opencode example ------------------------


def test_export_matches_the_opencode_example_shape(environment) -> None:
    client, key_a, _, _, provider_a, _ = environment
    document = _export(client, key_a)
    # Shape validation against the OpenCode V2 example ...
    assert_matches_shape(OPENCODE_EXAMPLE, document)
    # ... and the concrete values of this account.
    assert document["$schema"] == "https://opencode.ai/config.json"
    assert document["model"] == "roxyllm/default"
    assert "provider" not in document
    block = document["providers"]["roxyllm"]
    assert block["package"] == "@ai-sdk/openai-compatible"
    assert block["name"] == "roxyllm"
    assert set(block["models"]) == {"llama3", "default"}


def test_export_model_parameters_carry_over(environment) -> None:
    client, key_a, _, _, provider_a, _ = environment
    entry = _export(client, key_a)["providers"]["roxyllm"]["models"]["llama3"]
    assert entry["name"] == "llama3"
    assert entry["modelID"] == "llama3"
    assert entry["capabilities"] == {"input": ["text", "image"], "output": ["text"]}
    assert entry["limit"] == {"context": 262144, "output": 32768}
    # V2 capabilities represent modalities; V1 attachment is not exported.
    assert "attachment" not in entry


def test_export_default_model_is_deterministic_and_reachable(environment) -> None:
    client, key_a, key_b, _, provider_a, provider_b = environment
    # Account B: all models of provider B, one model -> default aliases mistral.
    document = _export(client, key_b)
    assert document["model"] == "roxyllm/default"
    assert set(document["providers"]) == {"roxyllm"}
    assert document["providers"]["roxyllm"]["models"]["default"]["modelID"] == "mistral"
    # Account A: only llama3 is reachable -> default aliases llama3, not qwen3.
    document_a = _export(client, key_a)
    assert document_a["model"] == "roxyllm/default"
    assert document_a["providers"]["roxyllm"]["models"]["default"]["modelID"] == "llama3"


def test_export_uses_the_account_default_model(tmp_path: Path) -> None:
    """Task #0051: the account's default model becomes the export ``model``.

    End-to-end: the operator picks the default through the account
    selection (the same path the management API and the Web UI drop-down
    use), a client downloads the export with its proxy key and gets the
    picked model - not the sorted-first fallback.
    """
    config = ConfigStore(directory=tmp_path)
    secrets = SecretsStore(directory=tmp_path)
    registry = ProviderRegistry(config, secrets)
    provider = registry.register(
        type="ollama", name="Backend P", base_url="http://p.example", credential="cred-p"
    )
    config.upsert_model(ModelInfo(provider_id=provider.id, model_id="llama3"))
    config.upsert_model(ModelInfo(provider_id=provider.id, model_id="qwen3"))
    accounts = AccountService(config)
    account = accounts.create_account("team-dm", provider_ids=[provider.id])
    key = accounts.create_proxy_key(account.id)
    # Without a default the export stays deterministic (sorted order).
    client = TestClient(create_app(config=config, secrets=secrets))
    document = _export(client, key)
    assert document["model"] == "roxyllm/default"
    assert document["providers"]["roxyllm"]["models"]["default"]["modelID"] == "llama3"
    # The operator picks qwen3 as the account default ...
    accounts.set_selection(account.id, default_model=f"{provider.id}/qwen3")
    # ... and every client of the account gets it through the default alias.
    document = _export(client, key)
    assert document["model"] == "roxyllm/default"
    assert document["providers"]["roxyllm"]["models"]["default"]["modelID"] == "qwen3"
    # Clearing the default falls back to the sorted order again.
    accounts.set_selection(account.id, default_model=None)
    document = _export(client, key)
    assert document["providers"]["roxyllm"]["models"]["default"]["modelID"] == "llama3"


def test_export_default_model_never_escapes_the_selection() -> None:
    """Task #0051 + HARD-004: a stale default never exports an unreachable model.

    ``build_openconfig`` re-checks the default against the reachable set -
    a default outside the account's selection falls back to the first
    reachable model in sorted order (fail secure).
    """
    from roxyllm.proxy.openconfig import build_openconfig
    from roxyllm.storage.models import Account, Provider

    provider = Provider(id="p1", type="ollama", name="P", base_url="http://p.example")
    models = [
        ModelInfo(provider_id="p1", model_id="llama3"),
        ModelInfo(provider_id="p1", model_id="qwen3"),
    ]
    # Default set but the explicit selection excludes it -> fallback.
    account = Account(
        id="a1",
        name="team",
        provider_ids=["p1"],
        model_refs=["p1/llama3"],
        default_model="p1/qwen3",
    )
    document = build_openconfig(
        account=account,
        models=models,
        providers=[provider],
        api_key="client-key",
        base_url="http://proxy.example",
    )
    assert document["model"] == "roxyllm/default"
    assert document["providers"]["roxyllm"]["models"]["default"]["modelID"] == "llama3"
    # A reachable default wins over the sorted order.
    account.default_model = "p1/qwen3"
    account.model_refs = []
    document = build_openconfig(
        account=account,
        models=models,
        providers=[provider],
        api_key="client-key",
        base_url="http://proxy.example",
    )
    assert document["model"] == "roxyllm/default"
    assert document["providers"]["roxyllm"]["models"]["default"]["modelID"] == "qwen3"


# --- REQ-005: proxy baseURL and the client's own key --------------------------------


def test_export_base_url_is_the_proxy_not_the_provider(environment) -> None:
    client, key_a, _, _, _, _ = environment
    block = next(iter(_export(client, key_a)["providers"].values()))
    # TestClient serves at http://testserver; the export must point AT THE
    # PROXY (with /v1), never at an upstream provider URL.
    assert block["settings"]["baseURL"] == "http://testserver/v1"


def test_export_api_key_is_the_clients_own_key(environment) -> None:
    client, key_a, key_b, _, _, _ = environment
    document_a = _export(client, key_a)
    document_b = _export(client, key_b)
    for document, own_key, other_key in (
        (document_a, key_a, key_b),
        (document_b, key_b, key_a),
    ):
        for block in document["providers"].values():
            assert block["settings"]["apiKey"] == own_key
        assert other_key not in json.dumps(document)


# --- HARD-004: the export is account-scoped -----------------------------------------


def test_export_is_scoped_to_the_account(environment) -> None:
    client, key_a, key_b, _, provider_a, provider_b = environment
    document_a = _export(client, key_a)
    # Only the selected provider/model of account A - qwen3 and all of
    # provider B are outside the selection and must not appear at all.
    assert set(document_a["providers"]) == {"roxyllm"}
    assert set(document_a["providers"]["roxyllm"]["models"]) == {"llama3", "default"}
    assert "qwen3" not in json.dumps(document_a)
    assert provider_b.id not in json.dumps(document_a)
    # Account B sees only its own provider, below the logical roxyllm block.
    assert set(_export(client, key_b)["providers"]) == {"roxyllm"}


def test_export_of_an_account_without_selection_is_empty_but_authenticated(
    environment,
) -> None:
    client, _, _, key_empty, *_ = environment
    document = _export(client, key_empty)
    assert document == {
        "$schema": "https://opencode.ai/config.json",
        "providers": {},
    }
    assert "model" not in document


# --- Task #0098: the V2-only export and default alias --------------------------------


def test_export_carries_the_v2_providers_block(environment) -> None:
    """The export contains only the V2-native provider structure."""
    client, key_a, _, _, provider_a, _ = environment
    document = _export(client, key_a)
    assert "provider" not in document
    assert set(document["providers"]) == {"roxyllm"}
    block = document["providers"]["roxyllm"]
    assert block["package"] == "@ai-sdk/openai-compatible"
    assert block["name"] == "roxyllm"
    assert block["settings"]["baseURL"] == "http://testserver/v1"
    assert block["settings"]["apiKey"] == key_a
    assert set(block["models"]) == {"llama3", "default"}


def test_export_v2_model_entry_carries_client_handle_and_parameters(environment) -> None:
    client, key_a, _, _, _, _ = environment
    entry = _export(client, key_a)["providers"]["roxyllm"]["models"]["llama3"]
    # modelID is what opencode sends to the proxy: the unique bare client
    # handle, never a raw provider/model reference (Task #0093).
    assert entry["modelID"] == "llama3"
    assert entry["name"] == "llama3"
    assert entry["capabilities"] == {"input": ["text", "image"], "output": ["text"]}
    assert entry["limit"] == {"context": 262144, "output": 32768}
    # The V2 model schema has no attachment field - it lives in the V1 block.
    assert "attachment" not in entry


def test_export_has_no_legacy_block_and_default_aliases_the_concrete_handle(
    environment,
) -> None:
    client, key_a, key_b, _, provider_a, provider_b = environment
    for key in (key_a, key_b):
        document = _export(client, key)
        assert "provider" not in document
        assert set(document) == {"$schema", "providers", "model"}
        block = document["providers"]["roxyllm"]
        default_entry = block["models"]["default"]
        concrete_handles = set(block["models"]) - {"default"}
        assert default_entry["name"] == "default"
        assert default_entry["modelID"] in concrete_handles
        assert document["model"] == "roxyllm/default"


def test_export_v2_default_model_is_a_valid_handle(environment) -> None:
    """The root default references the V2 default alias and its concrete target."""
    client, key_a, _, _, provider_a, _ = environment
    document = _export(client, key_a)
    provider_id, _, model_id = document["model"].partition("/")
    assert provider_id in document["providers"]
    assert model_id == "default"
    default_entry = document["providers"][provider_id]["models"][model_id]
    assert default_entry["modelID"] in document["providers"][provider_id]["models"]


# --- REQ-100 / HARD-001 / HARD-003: nothing secret leaks ----------------------------


def test_export_never_contains_provider_credentials(environment) -> None:
    client, key_a, _, _, _, _ = environment
    document = json.dumps(_export(client, key_a))
    assert PROVIDER_CREDENTIAL not in document
    assert "credential-b" not in document
    assert "a.example" not in document and "b.example" not in document


def test_export_writes_no_key_material_to_the_logs(
    environment, caplog: pytest.LogCaptureFixture
) -> None:
    client, key_a, key_b, _, _, _ = environment
    with caplog.at_level(logging.DEBUG):
        _export(client, key_a)
        _export(client, key_b)
    logs = caplog.text
    assert key_a not in logs
    assert key_b not in logs
    assert PROVIDER_CREDENTIAL not in logs


def test_export_answers_as_a_download(environment) -> None:
    client, key_a, *_ = environment
    response = client.get("/openconfig.json", headers=_bearer(key_a))
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    assert 'filename="openconfig.json"' in response.headers["content-disposition"]


# --- Contract surface ----------------------------------------------------------------


def test_openapi_spec_includes_the_openconfig_path(environment) -> None:
    client, *_ = environment
    # Task #0066: the schema remains available in-process; its HTTP route is disabled.
    spec = client.app.openapi()
    assert "/openconfig.json" in spec["paths"]
    operation = spec["paths"]["/openconfig.json"]["get"]
    assert operation["security"] == [{"HTTPBearer": []}]
