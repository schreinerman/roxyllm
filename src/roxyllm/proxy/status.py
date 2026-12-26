"""Status snapshot builder for the Web UI status page (Task #0020).

Builds the payload behind ``GET /api/v1/status``: the node data of the
interactive connection diagram (providers -> models, accounts ->
providers/models selections, proxy key tokens -> accounts) plus the live
client activity of every token endpoint.

Security design (HARD-003, REQ-100): the response models are the
structural proof - they carry NO key material (never a plaintext key,
not even the stored hash) and no provider credential (only the
``credential_set`` boolean). Client identities are exposed only as
COUNTS and ANONYMIZED machine ids (a truncated one-way hash of the
fingerprint - Task #0038); the ``ClientActivityTracker`` keeps the raw
fingerprints, User-Agents and source addresses private. Task #0069 adds
only aggregate per-model client counts and last-seen timestamps.

The builder calls ``ConfigStore.refresh_if_changed`` first, so the
snapshot also reflects configuration changes made by the CLI in another
process - the status page auto-updates as soon as the config changes.
"""

from __future__ import annotations

from datetime import datetime, timezone

from pydantic import BaseModel, Field

from roxyllm.proxy.activity import ClientActivityTracker
from roxyllm.storage.store import ConfigStore, SecretsStore
from roxyllm.storage.usage import TokenUsageStore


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
    pp: int = Field(ge=0, description="Persistent prompt-processing tokens.")
    tg: int = Field(ge=0, description="Persistent generated tokens.")


class StatusModel(BaseModel):
    """Model node with live client usage (Task #0069)."""

    provider_id: str
    model_id: str
    ref: str
    display_name: str
    clients_active: int = Field(
        description="Active client connections that used this model within the window."
    )
    last_seen: datetime | None = Field(
        default=None,
        description="Last forwarded chat request for this model, if any.",
    )
    pp: int = Field(ge=0, description="Persistent prompt-processing tokens.")
    tg: int = Field(ge=0, description="Persistent generated tokens.")


class StatusAccount(BaseModel):
    """Account node with its selection (the diagram draws the edges)."""

    id: str
    name: str
    provider_ids: list[str]
    model_refs: list[str]


class StatusMachine(BaseModel):
    """One machine (distinct client) of a token endpoint (Task #0038).

    ``machine_id`` is a truncated one-way hash of the client
    fingerprint - anonymized by construction; the User-Agent and the
    source address are never exposed.
    """

    machine_id: str = Field(description="Anonymized machine id (8 hex characters).")
    last_seen: datetime = Field(
        description="Last authenticated request from this machine."
    )


class StatusKey(BaseModel):
    """Proxy key token endpoint WITHOUT key material + client activity.

    Never the plaintext key and not even the hash (HARD-003) - only the
    key id, the bound account, the live client counts and the (anonymized)
    machines that used the token within the window (Tasks #0020/#0038).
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
    machines: list[StatusMachine] = Field(
        default_factory=list,
        description=(
            "The machines seen on this token within the window, newest "
            "first (Task #0038); length == clients_active."
        ),
    )
    pp: int = Field(ge=0, description="Persistent prompt-processing tokens.")
    tg: int = Field(ge=0, description="Persistent generated tokens.")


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
    usage: TokenUsageStore | None = None,
) -> StatusSnapshot:
    """Build the status snapshot over the shared app services.

    Refreshes the config store first (changes by another process - the
    management CLI - become visible without a restart), then assembles
    the nodes of the diagram, per-token client activity, and persistent
    PP/TG counters (Task #0087).
    """
    config.refresh_if_changed()
    usage = usage if usage is not None else TokenUsageStore(directory=config.directory)
    usage_records = usage.list_records()

    models = config.list_models()
    provider_records = config.list_providers()
    key_records = config.list_proxy_keys()
    model_activity: dict[str, dict] = {
        model.ref: {"clients_active": 0, "last_seen": None} for model in models
    }
    model_counts: dict[str, int] = {}
    for model in models:
        model_counts[model.provider_id] = model_counts.get(model.provider_id, 0) + 1

    # Aggregate the normalized records once so provider, model and token
    # endpoint totals always describe the same persistent snapshot.
    model_usage = {model.ref: [0, 0] for model in models}
    provider_usage = {provider.id: [0, 0] for provider in provider_records}
    key_usage = {record.key_id: [0, 0] for record in key_records}
    for record in usage_records:
        if record.model_ref in model_usage:
            model_usage[record.model_ref][0] += record.pp
            model_usage[record.model_ref][1] += record.tg
        if record.provider_id in provider_usage:
            provider_usage[record.provider_id][0] += record.pp
            provider_usage[record.provider_id][1] += record.tg
        if record.key_id in key_usage:
            key_usage[record.key_id][0] += record.pp
            key_usage[record.key_id][1] += record.tg

    providers = [
        StatusProvider(
            id=provider.id,
            name=provider.name,
            type=provider.type,
            credential_set=secrets.has_credential(provider.id),
            model_count=model_counts.get(provider.id, 0),
            pp=provider_usage[provider.id][0],
            tg=provider_usage[provider.id][1],
        )
        for provider in provider_records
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
    for record in key_records:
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
                machines=[
                    StatusMachine(machine_id=m["machine_id"], last_seen=m["last_seen"])
                    for m in activity.machines(record.key_id)
                ],
                pp=key_usage[record.key_id][0],
                tg=key_usage[record.key_id][1],
            )
        )
        # Task #0069: aggregate resolved-model usage over the CURRENT keys.
        # The same client using two tokens counts once per token, matching
        # StatusClients.active_total; revoked tokens are excluded here.
        for ref, model_stats in activity.model_stats(record.key_id).items():
            if ref not in model_activity:
                continue
            current = model_activity[ref]
            current["clients_active"] += model_stats["clients_active"]
            if model_stats["last_seen"] is not None and (
                current["last_seen"] is None
                or model_stats["last_seen"] > current["last_seen"]
            ):
                current["last_seen"] = model_stats["last_seen"]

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
                clients_active=model_activity[model.ref]["clients_active"],
                last_seen=model_activity[model.ref]["last_seen"],
                pp=model_usage[model.ref][0],
                tg=model_usage[model.ref][1],
            )
            for model in models
        ],
        accounts=accounts,
        keys=keys,
    )
