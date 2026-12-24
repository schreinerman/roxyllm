"""openconfig.json export builder (REQ-005).

``build_openconfig`` turns the account-scoped view of the backend
landscape into a ready-to-use opencode configuration document. It carries
BOTH opencode config generations (Task #0017) so every opencode version
recognizes the exported providers:

- ``$schema``: ``https://opencode.ai/config.json`` (the example in the
  Task #0001 description defines the expected shape);
- ``provider`` (V1, the Task #0001 example format - deprecated in the
  latest opencode schema but still accepted, and the only format older
  opencode versions read): one block per provider that the account can
  actually reach (HARD-004), each with ``npm`` (the OpenAI-compatible AI
  SDK provider), the provider display ``name``, and ``options`` with the
  PROXY's own ``baseURL`` (never the upstream provider URL) and the
  requesting client's own proxy key as ``apiKey``;
- ``providers`` (V2, the successor key of the latest opencode schema):
  the SAME friendly providers and models with ``package``/``settings`` and
  a per-model ``modelID`` (the full internal reference opencode sends to
  the proxy) plus ``capabilities`` (input/output modalities). Both blocks
  always carry identical provider/model keys, baseURL and apiKey;
- one entry per reachable model with its parameters: input/output
  modalities, attachment flag (V1 block only - the V2 model schema has
  no attachment field), and the context/output limits;
- friendly provider/model map keys and display labels (Task #0054), with
  aliases visible and globally unique model handles;
- ``model``: the friendly selector of the account's ``default_model``
  (Task #0051) when it is set and reachable, otherwise the first reachable
  model in sorted order.

Security design (REQ-100, HARD-001, HARD-003):

- The exported ``apiKey`` is the key the client itself presented in the
  ``Authorization`` header - REQ-100 explicitly allows the account's own
  proxy key in the openconfig export. No other key material is ever part
  of the document (only hashes are stored server-side anyway).
- Provider credentials never appear in the document (HARD-001).
- An account that reaches no model gets empty ``provider`` and
  ``providers`` objects and no ``model`` entry (secure by default,
  STD-001).
"""

from __future__ import annotations

from roxyllm.proxy.model_views import client_model_views, default_client_model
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


def _model_entry(model: ModelInfo, label: str | None = None) -> dict:
    """One model entry in the opencode config format (Task #0001 example)."""
    entry: dict = {
        "name": label or model.display_name or model.model_id,
        "modalities": {
            "input": [modality.value for modality in model.input_modalities],
            "output": [modality.value for modality in model.output_modalities],
        },
        "attachment": model.attachment,
    }
    limit = _limit_entry(model)
    if limit:
        entry["limit"] = limit
    return entry


def _model_entry_v2(model: ModelInfo, label: str | None = None) -> dict:
    """One model entry in the opencode config format V2 (Task #0017).

    ``modelID`` is the id opencode sends to the provider (verified with
    opencode v2.3.0: the request's ``model`` field carries ``modelID``,
    not the models-map key). It is the FULL reference
    ``<provider_id>/<model_id>``, so the proxy routes the request
    unambiguously even when the same model id exists on several
    reachable providers of the account (the ADR-0004 follow-up). The
    models-map key is the friendly client handle from Task #0054, shared
    with the V1 block; the display label includes aliases.

    The V2 model schema has no ``attachment`` field, so the attachment
    flag lives in the V1 block only.
    """
    entry: dict = {
        "modelID": model.ref,
        "name": label or model.display_name or model.model_id,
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

    The document carries BOTH opencode config generations (Task #0017):
    the legacy ``provider`` block (Task #0001 example format - the only
    format older opencode versions read) and the V2 ``providers`` block
    (the successor key of the latest opencode schema). Both blocks
    always carry identical provider/model keys, baseURL and apiKey.
    """
    views = client_model_views(account, models, providers)
    provider_blocks: dict[str, dict] = {}
    provider_blocks_v2: dict[str, dict] = {}
    for view in views:
        provider = view.provider
        provider_name = provider.name or view.provider_handle
        block = provider_blocks.setdefault(
            view.provider_handle,
            {
                "npm": OPENAI_COMPATIBLE_NPM,
                "name": provider_name,
                "options": {
                    "baseURL": f"{base_url}/v1",
                    "apiKey": api_key,
                },
                "models": {},
            },
        )
        block["models"][view.handle] = _model_entry(view.model, view.label)
        block_v2 = provider_blocks_v2.setdefault(
            view.provider_handle,
            {
                "name": provider_name,
                "package": OPENAI_COMPATIBLE_NPM,
                "settings": {
                    "baseURL": f"{base_url}/v1",
                    "apiKey": api_key,
                },
                "models": {},
            },
        )
        block_v2["models"][view.handle] = _model_entry_v2(view.model, view.label)
    document: dict = {
        "$schema": OPENCONFIG_SCHEMA,
        "provider": provider_blocks,
        "providers": provider_blocks_v2,
    }
    default = default_client_model(account, views)
    if default is not None:
        # The stored default remains a full reference; only the exported
        # selector is translated to the friendly client handle (Task #0054).
        document["model"] = default.selector
    return document
