"""OpenCode V2 openconfig.json export builder (REQ-005, Task #0098).

``build_openconfig`` turns the account-scoped backend view into one
V2-native ``providers`` document. The deprecated legacy ``provider`` block
is not emitted. Concrete model map keys, display names, and ``modelID``
values are the same unique client handles.

An additional models-map entry named ``default`` aliases the reachable
account default. Its ``modelID`` is the concrete default handle, and the
root ``model`` is ``<logical-provider-handle>/default``. OpenCode therefore
sends an existing handle to the account-scoped forwarding resolver.

Security design (REQ-100, HARD-001, HARD-003):

- The exported ``apiKey`` is only the key the client itself presented in the
  ``Authorization`` header. Provider credentials never appear in the document.
- Only the account's reachable models are exported (HARD-004).
- An account that reaches no model gets ``providers: {}`` and no ``model``
  entry (secure by default, STD-001).
"""

from __future__ import annotations

from roxyllm.proxy.model_views import (
    DEFAULT_MODEL_HANDLE,
    client_model_views,
    default_client_model,
)
from roxyllm.storage.models import Account, ModelInfo, Provider

#: The opencode config schema every export declares (Task #0001 example).
OPENCONFIG_SCHEMA = "https://opencode.ai/config.json"

#: The AI SDK package opencode uses to talk OpenAI-compatible providers.
OPENAI_COMPATIBLE_NPM = "@ai-sdk/openai-compatible"


def reachable_models(account: Account, models: list[ModelInfo]) -> list[ModelInfo]:
    """The models the account may use, sorted by their global reference.

    Applies the HARD-004 selection (``Account.allows``); an empty
    selection reaches nothing. The sort order makes the default ``model``
    entry deterministic.
    """
    reachable = [model for model in models if account.allows(model.provider_id, model.ref)]
    return sorted(reachable, key=lambda model: model.ref)


def _limit_entry(model: ModelInfo) -> dict[str, int]:
    """The ``limit`` part of a model entry - only the configured limits."""
    limit: dict[str, int] = {}
    if model.context_limit is not None:
        limit["context"] = model.context_limit
    if model.output_limit is not None:
        limit["output"] = model.output_limit
    return limit


def _model_entry_v2(model: ModelInfo, model_id: str) -> dict:
    """One V2 model entry whose name and modelID equal its client handle.

    OpenCode sends ``modelID`` as the request's ``model`` field. The unique
    client handle resolves inside the account selection (Tasks #0054, #0093,
    and #0098), including when several backends share the original model id.
    No raw provider reference or alias suffix is exposed as the display name.
    """
    entry: dict = {
        "modelID": model_id,
        "name": model_id,
        "capabilities": {
            "input": [modality.value for modality in model.input_modalities],
            "output": [modality.value for modality in model.output_modalities],
        },
    }
    limit = _limit_entry(model)
    if limit:
        entry["limit"] = limit
    return entry


def build_openconfig(
    *,
    account: Account,
    models: list[ModelInfo],
    providers: list[Provider],
    api_key: str,
    base_url: str,
) -> dict:
    """Build the openconfig.json document for one authenticated client.

    ``api_key`` is the client's OWN proxy key (the one it presented);
    ``base_url`` is the proxy's own base URL (without ``/v1``) - the
    document never contains an upstream provider URL or credential.

    The document contains only the V2-native ``providers`` block (Task
    #0098). Concrete model entries use their client handle for the map key,
    display name, and ``modelID``. A separate ``default`` entry aliases the
    reachable account default without exposing backend references.
    """
    views = client_model_views(account, models, providers)
    provider_blocks: dict[str, dict] = {}
    default = default_client_model(account, views)
    if views:
        provider_handle = views[0].provider_handle
        model_entries = {
            view.handle: _model_entry_v2(view.model, view.handle) for view in views
        }
        if default is not None:
            default_entry = _model_entry_v2(default.model, default.handle)
            default_entry["name"] = DEFAULT_MODEL_HANDLE
            model_entries[DEFAULT_MODEL_HANDLE] = default_entry
        provider_blocks[provider_handle] = {
            "name": provider_handle,
            "package": OPENAI_COMPATIBLE_NPM,
            "settings": {
                "baseURL": f"{base_url}/v1",
                "apiKey": api_key,
            },
            "models": model_entries,
        }
    document: dict = {
        "$schema": OPENCONFIG_SCHEMA,
        "providers": provider_blocks,
    }
    if default is not None:
        document["model"] = f"{default.provider_handle}/{DEFAULT_MODEL_HANDLE}"
    return document
