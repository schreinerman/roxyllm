"""Status snapshot builder for the Web UI status page (Task #0020).

Builds the payload behind ``GET /api/v1/status``: the node data of the
interactive connection diagram (providers -> models, accounts ->
providers/models selections, proxy key tokens -> accounts) plus the live
client activity of every token endpoint.

Security design (HARD-003, REQ-100): the response models are the
structural proof - they carry NO key material (never a plaintext key,
not even the stored hash) and no provider credential (only the
``credential_set`` boolean). Client identities are only ever exposed as
COUNTS (the ``ClientActivityTracker`` keeps the fingerprints private).

The builder calls ``ConfigStore.refresh_if_changed`` first, so the
snapshot also reflects configuration changes made by the CLI in another
process - the status page auto-updates as soon as the config changes.
"""

from __future__ import annotations

from datetime import datetime, timezone

from pydantic import BaseModel, Field

from llmproxy.proxy.activity import ClientActivityTracker
from llmproxy.storage.store import ConfigStore, SecretsStore


class StatusClients(BaseModel):
    """Client activity totals over all token endpoints (Task #0020)."""

    active_total: int = Field(description="Distinct clients seen within the window.")
    window_seconds: float = Field(description="Activity window in seconds.")


class StatusProvider(BaseModel):
    """Provider node of the status diagram (no credential, HARD-003)."""

    id: str
    name: str
    type: str
    credential_set: bool
    model_count: int


class StatusModel(BaseModel):
    """Model node of the status diagram (REQ-002 parameters live in /models)."""

    provider_id: str
    model_id: str
    ref: str
    display_name: str


class StatusAccount(BaseModel):
    """Account node with its selection (the diagram draws the edges)."""

    id: str
    name: str
    provider_ids: list[str]
    model_refs: list[str]


class StatusKey(BaseModel):
    """Proxy key token endpoint WITHOUT key material + client activity.

    Never the plaintext key and not even the hash (HARD-003) - only the
    key id, the bound account and the live client counts (Task #0020).
    """

    key_id: str
    account_id: str
    label: str
    created_at: datetime
    clients_active: int = Field(
        description="Distinct clients that used this token within the window."
    )
    requests_total: int = Field(
        description="Authenticated requests seen on this token (server lifetime)."
    )
    last_seen: datetime | None = None


class StatusSnapshot(BaseModel):
    """The complete status snapshot (contract: StatusSnapshot, P-002)."""

    generated_at: datetime
    config_fingerprint: str = Field(
        description=(
            "SHA-256 of the current configuration; changes as soon as the "
            "config changes (the Web UI re-renders on change)."
        )
    )
    clients: StatusClients
    providers: list[StatusProvider]
    models: list[StatusModel]
    accounts: list[StatusAccount]
    keys: list[StatusKey]


def build_status(
    *,
    config: ConfigStore,
    secrets: SecretsStore,
    activity: ClientActivityTracker,
) -> StatusSnapshot:
    """Build the status snapshot over the shared app services.

    Refreshes the config store first (changes by another process - the
    management CLI - become visible without a restart), then assembles
    the nodes of the diagram and the per-token client activity.
    """
    config.refresh_if_changed()

    models = config.list_models()
    model_counts: dict[str, int] = {}
    for model in models:
        model_counts[model.provider_id] = model_counts.get(model.provider_id, 0) + 1

    providers = [
        StatusProvider(
            id=provider.id,
            name=provider.name,
            type=provider.type,
            credential_set=secrets.has_credential(provider.id),
            model_count=model_counts.get(provider.id, 0),
        )
        for provider in config.list_providers()
    ]
    accounts = [
        StatusAccount(
            id=account.id,
            name=account.name,
            provider_ids=list(account.provider_ids),
            model_refs=list(account.model_refs),
        )
        for account in config.list_accounts()
    ]
    keys = []
    for record in config.list_proxy_keys():
        stats = activity.stats(record.key_id)
        keys.append(
            StatusKey(
                key_id=record.key_id,
                account_id=record.account_id,
                label=record.label,
                created_at=record.created_at,
                clients_active=stats["clients_active"],
                requests_total=stats["requests_total"],
                last_seen=stats["last_seen"],
            )
        )

    return StatusSnapshot(
        generated_at=datetime.now(timezone.utc),
        config_fingerprint=config.fingerprint(),
        clients=StatusClients(
            active_total=activity.active_total(),
            window_seconds=activity.window_seconds,
        ),
        providers=providers,
        models=[
            StatusModel(
                provider_id=model.provider_id,
                model_id=model.model_id,
                ref=model.ref,
                display_name=model.display_name,
            )
            for model in models
        ],
        accounts=accounts,
        keys=keys,
    )
