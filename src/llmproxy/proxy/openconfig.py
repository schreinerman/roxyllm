"""openconfig.json export builder (REQ-005).

``build_openconfig`` turns the account-scoped view of the backend
landscape into a ready-to-use opencode configuration document:

- ``$schema``: ``https://opencode.ai/config.json`` (the example in the
  Task #0001 description defines the expected shape);
- one ``provider`` block per provider that the account can actually reach
  (HARD-004), each with ``npm`` (the OpenAI-compatible AI SDK provider),
  the provider display ``name``, and ``options`` with the PROXY's own
  ``baseURL`` (never the upstream provider URL) and the requesting
  client's own proxy key as ``apiKey``;
- one entry per reachable model with its parameters: input/output
  modalities, attachment flag, and the context/output limits;
- ``model``: the default model reference ``<provider_id>/<model_id>``
  (the first reachable model in sorted order).

Security design (REQ-100, HARD-001, HARD-003):

- The exported ``apiKey`` is the key the client itself presented in the
  ``Authorization`` header - REQ-100 explicitly allows the account's own
  proxy key in the openconfig export. No other key material is ever part
  of the document (only hashes are stored server-side anyway).
- Provider credentials never appear in the document (HARD-001).
- An account that reaches no model gets an empty ``provider`` object and
  no ``model`` entry (secure by default, STD-001).
"""

from __future__ import annotations

from llmproxy.storage.models import Account, ModelInfo, Provider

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


def _model_entry(model: ModelInfo) -> dict:
    """One model entry in the opencode config format (Task #0001 example)."""
    entry: dict = {
        "name": model.display_name or model.model_id,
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
    """
    providers_by_id = {provider.id: provider for provider in providers}
    provider_blocks: dict[str, dict] = {}
    reachable = reachable_models(account, models)
    for model in reachable:
        provider = providers_by_id.get(model.provider_id)
        if provider is None:  # pragma: no cover - allows() implies a selected provider
            continue
        block = provider_blocks.setdefault(
            provider.id,
            {
                "npm": OPENAI_COMPATIBLE_NPM,
                "name": provider.name,
                "options": {
                    "baseURL": f"{base_url}/v1",
                    "apiKey": api_key,
                },
                "models": {},
            },
        )
        block["models"][model.model_id] = _model_entry(model)
    document: dict = {
        "$schema": OPENCONFIG_SCHEMA,
        "provider": provider_blocks,
    }
    if reachable:
        document["model"] = reachable[0].ref
    return document
