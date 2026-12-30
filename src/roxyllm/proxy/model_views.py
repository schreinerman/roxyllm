"""Friendly, account-scoped model handles for client listings and exports.

The storage reference ``<provider_id>/<model_id>`` remains the internal
routing key. Clients receive globally unique model handles below one logical
``roxyllm`` provider. Aliases are preferred; collisions get a numeric suffix
instead of silently changing the existing bare-name routing rules
(Tasks #0054 and #0093). Legacy backend display selectors remain accepted for
compatibility, but are not exported to clients.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from roxyllm.storage.models import Account, ModelInfo, Provider

_INVALID_HANDLE_CHARS = re.compile(r"[/#\x00-\x1f\x7f]")

#: The single logical provider exposed to clients (Task #0093).
CLIENT_PROVIDER_HANDLE = "roxyllm"

#: Reserved openconfig models-map key for the account default alias (Task #0098).
DEFAULT_MODEL_HANDLE = "default"


@dataclass(frozen=True)
class ClientModelView:
    """One account-reachable model in its client-facing representation."""

    model: ModelInfo
    provider: Provider
    handle: str
    provider_handle: str
    label: str
    legacy_selector: str

    @property
    def selector(self) -> str:
        """The provider-independent ``roxyllm/model`` selector for clients."""
        return f"{self.provider_handle}/{self.handle}"


def _handle(value: str, fallback: str) -> str:
    """Make a value safe as one opencode provider or bare model handle."""
    cleaned = _INVALID_HANDLE_CHARS.sub("-", value.strip()).strip()
    return cleaned or fallback


def _allocate(base: str, reserved: set[str], used: set[str]) -> str:
    """Allocate ``base`` or the first free numeric suffix."""
    if base not in reserved and base not in used:
        return base
    suffix = 1
    while True:
        candidate = f"{base}-{suffix}"
        if candidate not in reserved and candidate not in used:
            return candidate
        suffix += 1


def _provider_handles(providers: list[Provider]) -> dict[str, str]:
    """Friendly provider keys, without raw ids or duplicate collisions."""
    reserved = {provider.id for provider in providers}
    reserved.update(_handle(provider.id, "provider") for provider in providers)
    used: set[str] = set()
    handles: dict[str, str] = {}
    ordered = sorted(providers, key=lambda provider: (provider.name.casefold(), provider.id))
    for provider in ordered:
        base = _handle(provider.name or "Provider", "Provider")
        handle = _allocate(base, reserved, used)
        handles[provider.id] = handle
        used.add(handle)
    return handles


def _client_provider_handle(providers: list[Provider]) -> str:
    """Allocate the logical client provider without shadowing a raw id.

    Normally every view uses ``roxyllm``. If a backend provider already has
    that id (or a sanitized form of it), a deterministic suffix keeps full
    internal references unambiguous (Task #0093).
    """
    reserved = {provider.id for provider in providers}
    reserved.update(_handle(provider.id, "provider") for provider in providers)
    return _allocate(CLIENT_PROVIDER_HANDLE, reserved, set())


def _candidate_names(model: ModelInfo) -> list[str]:
    """Alias-first bare names, with the model id as fallback."""
    names = [_handle(alias, "model") for alias in model.aliases]
    names.append(_handle(model.model_id, "model"))
    return list(dict.fromkeys(names))


def _model_label(model: ModelInfo) -> str:
    """Display label that keeps every operator alias visible."""
    label = model.display_name or model.model_id
    if model.aliases:
        noun = "alias" if len(model.aliases) == 1 else "aliases"
        label = f"{label} ({noun}: {', '.join(model.aliases)})"
    return label


def _model_handles(account: Account, models: list[ModelInfo]) -> list[str]:
    """Allocate globally unique handles for models sorted by full reference.

    A name owned by several reachable models is not assigned to any of them
    unless an account binding selects one target. Their exported handles use
    a unique model-id fallback or deterministic suffixes, so the old
    ambiguous bare name keeps its old 400 behaviour. Generated suffixes never
    collide with an existing model id or alias.
    """
    owners: dict[str, list[int]] = {}
    candidates = [_candidate_names(model) for model in models]
    for index, names in enumerate(candidates):
        for name in names:
            owners.setdefault(name, []).append(index)

    bindings = {
        _handle(name, "model"): target
        for name, target in account.alias_targets.items()
    }
    assigned: dict[int, str] = {}
    for index, model in enumerate(models):
        for name in candidates[index]:
            # Task #0098: the openconfig export reserves this key for its
            # default-model alias so it cannot overwrite a concrete model.
            if name == DEFAULT_MODEL_HANDLE:
                continue
            bound_target = bindings.get(name)
            if bound_target is not None:
                usable = bound_target == model.ref and index in owners[name]
            else:
                usable = owners[name] == [index]
            if usable:
                assigned[index] = name
                break

    reserved = set(owners) | {DEFAULT_MODEL_HANDLE}
    used = set(assigned.values())
    for index in range(len(models)):
        if index in assigned:
            continue
        handle = _allocate(candidates[index][0], reserved, used)
        assigned[index] = handle
        used.add(handle)
    return [assigned[index] for index in range(len(models))]


def client_model_views(
    account: Account,
    models: list[ModelInfo],
    providers: list[Provider],
) -> list[ClientModelView]:
    """Build the account-scoped client view, sorted for stable display."""
    providers_by_id = {provider.id: provider for provider in providers}
    reachable = sorted(
        (
            (model, providers_by_id[model.provider_id])
            for model in models
            if model.provider_id in providers_by_id
            and account.allows(model.provider_id, model.ref)
        ),
        key=lambda item: item[0].ref,
    )
    reachable_providers = list(
        {provider.id: provider for _, provider in reachable}.values()
    )
    legacy_provider_handles = _provider_handles(reachable_providers)
    client_provider_handle = _client_provider_handle(reachable_providers)
    handles = _model_handles(account, [model for model, _ in reachable])
    views = [
        ClientModelView(
            model=model,
            provider=provider,
            handle=handle,
            provider_handle=client_provider_handle,
            label=_model_label(model),
            legacy_selector=f"{legacy_provider_handles[provider.id]}/{handle}",
        )
        for (model, provider), handle in zip(reachable, handles, strict=True)
    ]
    return sorted(
        views,
        key=lambda view: (
            view.provider_handle.casefold(),
            view.handle.casefold(),
            view.model.ref,
        ),
    )


def default_client_model(
    account: Account,
    views: list[ClientModelView],
) -> ClientModelView | None:
    """Return the reachable account default, or the deterministic fallback."""
    if not views:
        return None
    by_ref = {view.model.ref: view for view in views}
    if account.default_model in by_ref:
        return by_ref[account.default_model]
    return min(views, key=lambda view: view.model.ref)


def matching_client_models(
    views: list[ClientModelView],
    name: str,
) -> list[ClientModelView]:
    """Match a bare handle, canonical selector, or legacy backend selector."""
    return [
        view
        for view in views
        if name == view.handle or name == view.selector or name == view.legacy_selector
    ]
