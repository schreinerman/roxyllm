"""Management API for the Web UI (REQ-006, Task #0011).

Contract-first (governance P-002): the contract is
``project/openapi/roxyllm.yaml`` (the ``/api/v1`` paths); this module
implements it and ``tests/unit/test_openapi_contract.py`` keeps both in
sync. The Web UI (Task #0012) is built against the same contract.

Endpoints (all authenticated, HARD-002):

- ``GET/POST /api/v1/providers``                      - provider list/register (REQ-001)
- ``DELETE /api/v1/providers/{id}``                   - provider unregister (REQ-001)
- ``PUT/DELETE /api/v1/providers/{id}/credential``    - credential set/remove (Task #0068)
- ``POST /api/v1/providers/{id}/models/scan``         - model scan (REQ-002)
- ``GET /api/v1/providers/{id}/models``               - model list (REQ-002)
- ``PATCH /api/v1/providers/{id}/models/{model_id}``  - manual parameters (REQ-002)
- ``GET/POST /api/v1/accounts``                       - account list/create (REQ-004)
- ``GET/DELETE /api/v1/accounts/{id}``                - account read/remove (REQ-004)
- ``PUT /api/v1/accounts/{id}/selection``             - provider/model selection (REQ-004)
- ``GET/POST /api/v1/keys``                           - proxy key list/add (REQ-003/004)
- ``DELETE /api/v1/keys/{key_id}``                    - proxy key revoke (REQ-003/004)
- ``POST /api/v1/keys/{key_id}/rotate``               - proxy key re-create (Task #0100)
- ``GET/POST /api/v1/bridges``                        - bridge token list/create (Task #0015)
- ``DELETE /api/v1/bridges/{token_id}``               - bridge token revoke (Task #0015)
- ``POST /api/v1/bridges/{token_id}/rotate``          - bridge token re-create (Task #0100)
- ``GET /api/v1/status``                              - status snapshot for the Web UI
  status page: diagram nodes + client activity per token endpoint (Task #0020)

Authentication (REQ-006, ADR-0002): the management surface authenticates
the OPERATOR with a dedicated management token (``LLMPROXY_MANAGEMENT_TOKEN``
environment variable or explicit injection), compared in constant time.
Client proxy keys do NOT grant management access (least privilege,
STD-001). When no token is configured, every management request is
rejected with 401 - the surface is secure by default.

Security design (HARD-002, HARD-003, REQ-100):

- Every endpoint requires the management token; rejections answer 401 with
  the ``WWW-Authenticate: Bearer`` challenge (same pattern as the proxy
  surface). The 401 detail never reveals whether a token is configured.
- Provider credentials are write-only: accepted in registration and
  credential-update request bodies, stored in the SecretsStore, never
  returned, logged, or listed (responses carry only ``credential_set``).
- Generated proxy keys are delivered exactly once in the creation
  response (one-time delivery, ADR-0001 key-delivery pattern); key
  records never contain key material - not even the hash.
- The management token itself is never logged and never part of an error
  message.

Note: like ``server.py`` this module deliberately does NOT use
``from __future__ import annotations`` - FastAPI resolves the endpoint
signatures at definition time, and the routes are closures over the app
services.
"""

import hmac
import os
from datetime import datetime
from typing import Annotated, Callable

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, field_validator

from roxyllm.accounts import KEEP_DEFAULT_MODEL, AccountError, AccountService
from roxyllm.bridge.registry import BridgeRegistry
from roxyllm.bridge.service import BRIDGE_PROVIDER_TYPE, BridgeError, BridgeService
from roxyllm.discovery import ModelDiscovery, ModelScanResult
from roxyllm.providers import (
    ModelNotFoundError,
    ProviderError,
    ProviderHTTPError,
    ProviderRegistry,
    UnknownProviderTypeError,
)
from roxyllm.proxy.activity import ClientActivityTracker
from roxyllm.proxy.status import StatusSnapshot, build_status
from roxyllm.storage.models import Account, Modality, ModelInfo, Provider
from roxyllm.storage.store import ConfigStore, SecretsStore, StorageError, hash_proxy_key
from roxyllm.storage.usage import TokenUsageStore

#: Environment variable carrying the operator's management token (ADR-0002).
#: The token is never stored by the proxy - the operator injects it via the
#: environment of the serve/preview process (REQ-100: no plaintext secret
#: at rest managed by the proxy).
MANAGEMENT_TOKEN_ENV_VAR = "LLMPROXY_MANAGEMENT_TOKEN"

# Bearer scheme; auto_error=False so the dependency answers with the
# 401 + WWW-Authenticate challenge required by the contract (HARD-002).
_bearer_scheme = HTTPBearer(auto_error=False)


class ManagementAuth:
    """Operator authentication for the management surface (REQ-006, ADR-0002).

    Holds the management token (from the explicit parameter or the
    ``LLMPROXY_MANAGEMENT_TOKEN`` environment variable) and verifies
    presented bearer tokens in constant time. The token is never logged
    and never part of an error message (HARD-003).
    """

    def __init__(self, token: str | None = None, *, config: ConfigStore | None = None) -> None:
        if token is None:
            token = os.environ.get(MANAGEMENT_TOKEN_ENV_VAR, "")
        self._token = token.strip() or None
        self._config = config

    @property
    def configured(self) -> bool:
        """True when a management token is configured (operator can log in)."""
        return self._token is not None

    def is_management_token(self, presented: str | None) -> bool:
        """Return whether the presented value is the configured operator token."""
        if self._token is None or not presented:
            return False
        return hmac.compare_digest(
            self._token.encode("utf-8"), presented.encode("utf-8")
        )

    def verify(self, presented: str | None) -> bool:
        """Verify the operator token and reject proxy-key credential collisions."""
        if not presented or not self.is_management_token(presented):
            return False
        if self._config is not None and self._config.resolve_proxy_key(presented) is not None:
            return False
        return True


# --- Request / response models ---------------------------------------------------
# The response models are structural proof of HARD-003: they have no field
# for a provider credential or a stored key hash, so a secret cannot leave
# the management surface even by accident.


class ProviderRegistration(BaseModel):
    """Provider registration request (REQ-001). The credential is write-only."""

    type: str = Field(description="Provider type slug (e.g. ollama, vllm).")
    name: str = Field(description="Display name.")
    base_url: str = Field(description="Provider base URL (http:// or https://).")
    credential: str | None = Field(
        default=None,
        description=(
            "Provider credential. Write-only: stored in the SecretsStore, "
            "never returned, logged, or listed again (HARD-003)."
        ),
    )


class ProviderCredentialUpdate(BaseModel):
    """Write-only credential replacement for an existing provider (Task #0068)."""

    credential: str = Field(
        min_length=1,
        description="Non-blank provider credential; write-only and never returned.",
    )

    @field_validator("credential")
    @classmethod
    def credential_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("credential must not be empty")
        return value


class ModelParametersUpdate(BaseModel):
    """Manual model parameter update (REQ-002). Only given fields change."""

    input_modalities: list[str] | None = None
    output_modalities: list[str] | None = None
    attachment: bool | None = None
    context_limit: int | None = None
    output_limit: int | None = None
    aliases: list[str] | None = Field(
        default=None,
        description=(
            "Operator-defined alias names (Task #0032); a bare request "
            "model name resolves to the model by model id OR alias."
        ),
    )


class AccountCreate(BaseModel):
    """Account creation request (REQ-004)."""

    name: str
    provider_ids: list[str] = Field(default_factory=list)
    model_refs: list[str] = Field(default_factory=list)


class AccountSelectionUpdate(BaseModel):
    """Account selection replacement (REQ-004); null keeps the current field."""

    provider_ids: list[str] | None = None
    model_refs: list[str] | None = None
    alias_targets: dict[str, str] | None = Field(
        default=None,
        description=(
            "Alias bindings (Task #0044, ADR-0005): bare name -> "
            "<provider_id>/<model_id>. Null keeps the current bindings "
            "(unreachable ones are dropped); an object replaces them and "
            "every bound model must be reachable under the new selection."
        ),
    )
    default_model: str | None = Field(
        default=None,
        description=(
            "Default model reference (Task #0051): the ``model`` entry of "
            "the account's openconfig.json export. Omitted keeps the "
            "current default; an explicit value sets it (must be reachable "
            "under the new selection); an explicit null or empty string "
            "clears it."
        ),
    )


class ProxyKeyCreate(BaseModel):
    """Proxy key creation request (REQ-003/REQ-004)."""

    account_id: str
    label: str = ""
    key: str | None = Field(
        default=None,
        description="Operator-supplied key; omitted = generated. Delivered exactly once.",
    )
    is_master: bool = Field(
        default=False,
        description="Operator-only account master provisioning (Task #0099).",
    )


class ProviderPublic(BaseModel):
    """Provider record without the credential (HARD-003)."""

    id: str
    type: str
    name: str
    base_url: str
    created_at: datetime
    credential_set: bool = Field(
        description="Whether a provider credential is registered (boolean only)."
    )


class ModelPublic(BaseModel):
    """Model record with its parameters (REQ-002)."""

    provider_id: str
    model_id: str
    ref: str
    display_name: str
    input_modalities: list[Modality]
    output_modalities: list[Modality]
    attachment: bool
    context_limit: int | None
    output_limit: int | None
    auto_detected: bool
    aliases: list[str] = Field(
        default_factory=list,
        description="Operator-defined alias names (Task #0032).",
    )


class ScanResultPublic(BaseModel):
    """One scanned model: the stored record plus detected/missing fields."""

    model: ModelPublic
    detected_fields: list[str]
    missing_fields: list[str]
    auto_detected: bool


class AccountPublic(BaseModel):
    """Account record with its provider/model selection (REQ-004)."""

    id: str
    name: str
    provider_ids: list[str]
    model_refs: list[str]
    alias_targets: dict[str, str] = Field(
        default_factory=dict,
        description=(
            "Account-level alias bindings (Task #0044): bare name -> "
            "<provider_id>/<model_id> the name resolves to."
        ),
    )
    default_model: str | None = Field(
        default=None,
        description=(
            "Default model reference <provider_id>/<model_id> (Task "
            "#0051) - the ``model`` entry of the account's openconfig.json "
            "export; null = the first reachable model in sorted order."
        ),
    )


class ProxyKeyRecordPublic(BaseModel):
    """Proxy key record WITHOUT key material - no plaintext, no hash."""

    key_id: str
    account_id: str
    label: str
    created_at: datetime
    is_master: bool


class ProxyKeyCreated(ProxyKeyRecordPublic):
    """Key record plus the plaintext key - delivered EXACTLY ONCE here."""

    api_key: str = Field(
        description=(
            "The plaintext key - delivered exactly once in this response "
            "(one-time delivery); only the hash is stored, never shown again."
        )
    )


class BridgeTokenCreate(BaseModel):
    """Bridge token creation request (Task #0015)."""

    label: str = ""
    token: str | None = Field(
        default=None,
        description="Operator-supplied token; omitted = generated. Delivered exactly once.",
    )


class BridgeTokenPublic(BaseModel):
    """Bridge token record WITHOUT token material - no plaintext, no hash -
    plus the live bridge status (Task #0015)."""

    token_id: str
    label: str
    created_at: datetime
    online: bool = Field(
        description="True while a bridge is connected with this token."
    )
    provider_url: str | None = Field(
        default=None,
        description="Local provider URL declared by the connected bridge (null when offline).",
    )


class BridgeTokenCreated(BridgeTokenPublic):
    """Token record plus the plaintext token - delivered EXACTLY ONCE here."""

    bridge_token: str = Field(
        description=(
            "The plaintext token - delivered exactly once in this response "
            "(one-time delivery); only the hash is stored, never shown again."
        )
    )
    bridge_url: str | None = Field(
        default=None,
        description=(
            "HTTP URL of the configured bridge listener; null when no bridge "
            "port was supplied to the app factory."
        ),
    )


def _bridge_url(
    request: Request,
    bridge_port: int | None,
    bridge_host: str | None = None,
    bridge_shared: bool | None = None,
) -> str | None:
    """Derive the HTTP URL of the configured bridge listener.

    ``bridge_shared`` is supplied by ``serve`` when the bridge and the
    management surface are on the same listener. Direct app-factory users
    retain the historical port comparison when it is omitted. A dedicated
    listener uses its explicit bind host; wildcard binds use the request
    hostname. This matters when another surface has the same numeric port
    on a different host.
    """
    if bridge_port is None:
        return None
    if bridge_shared is None:
        bridge_shared = bridge_port == request.url.port
    if bridge_shared:
        return str(request.base_url).rstrip("/")
    url = request.url
    hostname = bridge_host or url.hostname or "127.0.0.1"
    if hostname in {"0.0.0.0", "::"}:
        hostname = url.hostname or "127.0.0.1"
    netloc = f"[{hostname}]" if ":" in hostname else hostname
    return f"{url.scheme}://{netloc}:{bridge_port}"


def _require_operator(auth: ManagementAuth) -> Callable[..., None]:
    """Build the management authentication dependency (HARD-002).

    Rejects missing/unknown tokens with 401 + ``WWW-Authenticate: Bearer``
    (the challenge required by the contract). The detail is identical
    whether or not a token is configured - no configuration oracle.
    """

    def dependency(
        credentials: Annotated[
            HTTPAuthorizationCredentials | None, Security(_bearer_scheme)
        ],
    ) -> None:
        presented = credentials.credentials if credentials else None
        if not auth.verify(presented):
            raise HTTPException(
                status_code=401,
                detail="missing or invalid management token",
                headers={"WWW-Authenticate": "Bearer"},
            )

    return dependency


def build_management_router(
    *,
    config: ConfigStore,
    providers: ProviderRegistry,
    accounts: AccountService,
    discovery: ModelDiscovery,
    secrets: SecretsStore,
    auth: ManagementAuth,
    bridge_service: BridgeService,
    bridge_registry: BridgeRegistry,
    client_factory: Callable[[], httpx.Client] | None = None,
    activity: ClientActivityTracker | None = None,
    usage: TokenUsageStore | None = None,
    bridge_port: int | None = None,
    bridge_host: str | None = None,
    bridge_shared: bool | None = None,
) -> APIRouter:
    """Build the management router over the existing app services.

    Reuses ``ProviderRegistry`` / ``AccountService`` / ``ModelDiscovery``
    (no logic duplication); ``client_factory`` is injectable for tests
    (stub providers) exactly like in ``create_app``. ``activity`` is the
    shared client activity tracker of the status endpoint (Task #0020);
    when omitted (e.g. a standalone management router in a test) the
    status endpoint reports zero client activity. ``usage`` is the shared
    persistent PP/TG store of the status endpoint and reset operations
    (Task #0087).
    """
    router = APIRouter(prefix="/api/v1")
    require_operator = _require_operator(auth)
    if activity is None:
        activity = ClientActivityTracker()
    if usage is None:
        usage = TokenUsageStore(directory=config.directory)

    def _provider_public(provider: Provider) -> ProviderPublic:
        return ProviderPublic(
            id=provider.id,
            type=provider.type,
            name=provider.name,
            base_url=provider.base_url,
            created_at=provider.created_at,
            credential_set=secrets.has_credential(provider.id),
        )

    def _model_public(model: ModelInfo) -> ModelPublic:
        return ModelPublic(
            provider_id=model.provider_id,
            model_id=model.model_id,
            ref=model.ref,
            display_name=model.display_name,
            input_modalities=model.input_modalities,
            output_modalities=model.output_modalities,
            attachment=model.attachment,
            context_limit=model.context_limit,
            output_limit=model.output_limit,
            auto_detected=model.auto_detected,
            aliases=list(model.aliases),
        )

    def _scan_result_public(result: ModelScanResult) -> ScanResultPublic:
        return ScanResultPublic(
            model=_model_public(result.model),
            detected_fields=list(result.detected_fields),
            missing_fields=list(result.missing_fields),
            auto_detected=result.auto_detected,
        )

    def _account_public(account: Account) -> AccountPublic:
        return AccountPublic(
            id=account.id,
            name=account.name,
            provider_ids=list(account.provider_ids),
            model_refs=list(account.model_refs),
            alias_targets=dict(account.alias_targets),
            default_model=account.default_model,
        )

    def _require_provider(provider_id: str) -> Provider:
        provider = providers.get(provider_id)
        if provider is None:
            raise HTTPException(
                status_code=404, detail=f"provider '{provider_id}' is not registered"
            )
        return provider

    # --- Providers (REQ-001) --------------------------------------------------

    @router.get(
        "/providers",
        response_model=list[ProviderPublic],
        operation_id="listProviders",
        summary="List registered providers (REQ-001)",
    )
    def list_providers(
        _: Annotated[None, Depends(require_operator)],
    ) -> list[ProviderPublic]:
        return [_provider_public(provider) for provider in providers.list()]

    @router.post(
        "/providers",
        response_model=ProviderPublic,
        status_code=201,
        operation_id="registerProvider",
        summary="Register a provider (REQ-001)",
    )
    def register_provider(
        payload: ProviderRegistration,
        _: Annotated[None, Depends(require_operator)],
    ) -> ProviderPublic:
        try:
            provider = providers.register(
                type=payload.type,
                name=payload.name,
                base_url=payload.base_url,
                credential=payload.credential,
            )
        except UnknownProviderTypeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except StorageError as exc:
            # Duplicate provider id (uuid4 collisions are impossible in
            # practice; kept for boundary completeness).
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            # pydantic validation of the registration fields (name/base_url).
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return _provider_public(provider)

    @router.delete(
        "/providers/{provider_id}",
        status_code=204,
        operation_id="unregisterProvider",
        summary="Unregister a provider (REQ-001)",
    )
    def unregister_provider(
        provider_id: str,
        _: Annotated[None, Depends(require_operator)],
    ) -> Response:
        _require_provider(provider_id)
        providers.unregister(provider_id)
        return Response(status_code=204)

    @router.put(
        "/providers/{provider_id}/credential",
        response_model=ProviderPublic,
        operation_id="setProviderCredential",
        summary="Set or replace a provider credential (Task #0068)",
    )
    def set_provider_credential(
        provider_id: str,
        payload: ProviderCredentialUpdate,
        _: Annotated[None, Depends(require_operator)],
    ) -> ProviderPublic:
        try:
            provider = providers.set_credential(provider_id, payload.credential)
        except ProviderError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return _provider_public(provider)

    @router.delete(
        "/providers/{provider_id}/credential",
        status_code=204,
        operation_id="deleteProviderCredential",
        summary="Remove a provider credential (Task #0068)",
    )
    def delete_provider_credential(
        provider_id: str,
        _: Annotated[None, Depends(require_operator)],
    ) -> Response:
        if not providers.remove_credential(provider_id):
            raise HTTPException(
                status_code=404, detail=f"provider '{provider_id}' is not registered"
            )
        return Response(status_code=204)

    @router.post(
        "/providers/{provider_id}/usage/reset",
        status_code=204,
        operation_id="resetProviderUsage",
        summary="Reset persistent PP/TG statistics for a provider (Task #0087)",
    )
    def reset_provider_usage(
        provider_id: str,
        _: Annotated[None, Depends(require_operator)],
    ) -> Response:
        """Reset all usage records of a registered provider."""
        _require_provider(provider_id)
        usage.reset_provider(provider_id)
        return Response(status_code=204)

    # --- Models (REQ-002) -------------------------------------------------------

    @router.get(
        "/providers/{provider_id}/models",
        response_model=list[ModelPublic],
        operation_id="listProviderModels",
        summary="List the models of a provider (REQ-002)",
    )
    def list_provider_models(
        provider_id: str,
        _: Annotated[None, Depends(require_operator)],
    ) -> list[ModelPublic]:
        _require_provider(provider_id)
        return [_model_public(model) for model in config.list_models(provider_id)]

    @router.post(
        "/providers/{provider_id}/models/scan",
        response_model=list[ScanResultPublic],
        operation_id="scanProviderModels",
        summary="Scan and store the models of a provider (REQ-002)",
    )
    def scan_provider_models(
        provider_id: str,
        _: Annotated[None, Depends(require_operator)],
    ) -> list[ScanResultPublic]:
        provider = _require_provider(provider_id)
        # Scan blocks on provider HTTP; keep the event loop free and use the
        # injected client factory (stub providers in tests) when given.
        # Bridge providers (Task #0015) are NEVER scanned through the
        # injected factory - their local URL is only reachable through the
        # live bridge relay (the discovery service picks the relay client).
        use_stub = client_factory is not None and provider.type != BRIDGE_PROVIDER_TYPE
        client = client_factory() if use_stub else None
        try:
            results = discovery.persist_scan(provider, client=client)
        except ProviderHTTPError as exc:
            # The message never contains credentials or response bodies (HARD-003).
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        finally:
            if client is not None:
                client.close()
        return [_scan_result_public(result) for result in results]

    @router.patch(
        "/providers/{provider_id}/models/{model_id}",
        response_model=ModelPublic,
        operation_id="setModelParameters",
        summary="Set model parameters manually (REQ-002)",
    )
    def set_model_parameters(
        provider_id: str,
        model_id: str,
        payload: ModelParametersUpdate,
        _: Annotated[None, Depends(require_operator)],
    ) -> ModelPublic:
        _require_provider(provider_id)
        try:
            model = discovery.set_model_parameters(
                provider_id,
                model_id,
                input_modalities=payload.input_modalities,
                output_modalities=payload.output_modalities,
                attachment=payload.attachment,
                context_limit=payload.context_limit,
                output_limit=payload.output_limit,
                aliases=payload.aliases,
            )
        except ModelNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return _model_public(model)

    @router.post(
        "/providers/{provider_id}/models/{model_id}/usage/reset",
        status_code=204,
        operation_id="resetModelUsage",
        summary="Reset persistent PP/TG statistics for a model (Task #0087)",
    )
    def reset_model_usage(
        provider_id: str,
        model_id: str,
        _: Annotated[None, Depends(require_operator)],
    ) -> Response:
        """Reset one model's usage across all token endpoints."""
        _require_provider(provider_id)
        if not any(
            model.model_id == model_id for model in config.list_models(provider_id)
        ):
            raise HTTPException(
                status_code=404, detail=f"model '{model_id}' is not registered"
            )
        usage.reset_model(f"{provider_id}/{model_id}")
        return Response(status_code=204)

    # --- Accounts (REQ-004) ------------------------------------------------------

    @router.get(
        "/accounts",
        response_model=list[AccountPublic],
        operation_id="listAccounts",
        summary="List accounts and their selections (REQ-004)",
    )
    def list_accounts(
        _: Annotated[None, Depends(require_operator)],
    ) -> list[AccountPublic]:
        return [_account_public(account) for account in accounts.list_accounts()]

    @router.post(
        "/accounts",
        response_model=AccountPublic,
        status_code=201,
        operation_id="createAccount",
        summary="Create an account (REQ-004)",
    )
    def create_account(
        payload: AccountCreate,
        _: Annotated[None, Depends(require_operator)],
    ) -> AccountPublic:
        try:
            account = accounts.create_account(
                payload.name,
                provider_ids=payload.provider_ids,
                model_refs=payload.model_refs,
            )
        except AccountError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return _account_public(account)

    @router.get(
        "/accounts/{account_id}",
        response_model=AccountPublic,
        operation_id="getAccount",
        summary="Read an account (REQ-004)",
    )
    def get_account(
        account_id: str,
        _: Annotated[None, Depends(require_operator)],
    ) -> AccountPublic:
        account = accounts.get_account(account_id)
        if account is None:
            raise HTTPException(
                status_code=404, detail=f"account '{account_id}' does not exist"
            )
        return _account_public(account)

    @router.put(
        "/accounts/{account_id}/selection",
        response_model=AccountPublic,
        operation_id="setAccountSelection",
        summary="Replace an account's provider/model selection (REQ-004)",
    )
    def set_account_selection(
        account_id: str,
        payload: AccountSelectionUpdate,
        _: Annotated[None, Depends(require_operator)],
    ) -> AccountPublic:
        if accounts.get_account(account_id) is None:
            raise HTTPException(
                status_code=404, detail=f"account '{account_id}' does not exist"
            )
        # Task #0051: distinguish "field omitted" (keep the current default,
        # drop it when the new selection makes it unreachable) from an
        # explicit value - pydantic's model_fields_set tells them apart
        # (JSON null and JSON "" both CLEAR the default).
        if "default_model" in payload.model_fields_set:
            default_model: object = payload.default_model
        else:
            default_model = KEEP_DEFAULT_MODEL
        try:
            account = accounts.set_selection(
                account_id,
                provider_ids=payload.provider_ids,
                model_refs=payload.model_refs,
                alias_targets=payload.alias_targets,
                default_model=default_model,
            )
        except AccountError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return _account_public(account)

    @router.delete(
        "/accounts/{account_id}",
        status_code=204,
        operation_id="removeAccount",
        summary="Remove an account (REQ-004)",
    )
    def remove_account(
        account_id: str,
        _: Annotated[None, Depends(require_operator)],
    ) -> Response:
        if not accounts.remove_account(account_id):
            raise HTTPException(
                status_code=404, detail=f"account '{account_id}' does not exist"
            )
        return Response(status_code=204)

    # --- Proxy keys (REQ-003, REQ-004) -------------------------------------------

    @router.get(
        "/keys",
        response_model=list[ProxyKeyRecordPublic],
        operation_id="listProxyKeys",
        summary="List proxy key records (REQ-003/REQ-004)",
    )
    def list_proxy_keys(
        _: Annotated[None, Depends(require_operator)],
        account: Annotated[str | None, Query(description="Only the keys of this account.")] = None,
    ) -> list[ProxyKeyRecordPublic]:
        return [
            ProxyKeyRecordPublic(
                key_id=record.key_id,
                account_id=record.account_id,
                label=record.label,
                created_at=record.created_at,
                is_master=record.is_master,
            )
            for record in accounts.list_keys(account)
        ]

    @router.post(
        "/keys",
        response_model=ProxyKeyCreated,
        status_code=201,
        operation_id="createProxyKey",
        summary="Create a proxy key for an account (REQ-003/REQ-004)",
    )
    def create_proxy_key(
        payload: ProxyKeyCreate,
        _: Annotated[None, Depends(require_operator)],
    ) -> ProxyKeyCreated:
        if accounts.get_account(payload.account_id) is None:
            raise HTTPException(
                status_code=404, detail=f"account '{payload.account_id}' does not exist"
            )
        try:
            plaintext = accounts.create_proxy_key(
                payload.account_id,
                label=payload.label,
                plaintext=payload.key,
                is_master=payload.is_master,
            )
        except AccountError as exc:
            # Duplicate keys and a second account master are conflicts.
            # The message never contains key material (HARD-003).
            message = str(exc)
            status = (
                409
                if "already registered" in message or "master proxy key" in message
                else 400
            )
            raise HTTPException(status_code=status, detail=str(exc)) from exc
        # One-time key delivery (ADR-0001): the plaintext is returned EXACTLY
        # ONCE here; only the SHA-256 hash is stored and it is never logged,
        # listed, or shown again (REQ-100, HARD-003).
        key_hash = hash_proxy_key(plaintext)
        record = next(
            item
            for item in accounts.list_keys(payload.account_id)
            if item.key_hash == key_hash
        )
        return ProxyKeyCreated(
            key_id=record.key_id,
            account_id=record.account_id,
            label=record.label,
            created_at=record.created_at,
            is_master=record.is_master,
            api_key=plaintext,
        )

    @router.post(
        "/keys/{key_id}/rotate",
        response_model=ProxyKeyCreated,
        operation_id="rotateProxyKey",
        summary="Re-create a proxy key for the Web UI (Task #0100)",
    )
    def rotate_proxy_key(
        key_id: str,
        response: Response,
        _: Annotated[None, Depends(require_operator)],
    ) -> ProxyKeyCreated:
        """Replace one key hash while preserving its record and metadata."""
        if not any(record.key_id == key_id for record in accounts.list_keys()):
            raise HTTPException(
                status_code=404, detail=f"proxy key '{key_id}' does not exist"
            )
        try:
            plaintext = accounts.rotate_key(key_id)
        except AccountError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        record = next(
            item for item in accounts.list_keys() if item.key_id == key_id
        )
        # The replacement secret must never be cached by a browser or proxy.
        response.headers["Cache-Control"] = "no-store"
        return ProxyKeyCreated(
            key_id=record.key_id,
            account_id=record.account_id,
            label=record.label,
            created_at=record.created_at,
            is_master=record.is_master,
            api_key=plaintext,
        )

    @router.delete(
        "/keys/{key_id}",
        status_code=204,
        operation_id="revokeProxyKey",
        summary="Revoke a proxy key (REQ-003/REQ-004)",
    )
    def revoke_proxy_key(
        key_id: str,
        _: Annotated[None, Depends(require_operator)],
    ) -> Response:
        if not accounts.revoke_key(key_id):
            raise HTTPException(
                status_code=404, detail=f"proxy key '{key_id}' does not exist"
            )
        return Response(status_code=204)

    # --- Bridge tokens (Task #0015) ----------------------------------------------

    @router.get(
        "/bridges",
        response_model=list[BridgeTokenPublic],
        operation_id="listBridges",
        summary="List bridge tokens with their live status (Task #0015)",
    )
    def list_bridges(
        _: Annotated[None, Depends(require_operator)],
    ) -> list[BridgeTokenPublic]:
        records = []
        for record in bridge_service.list_tokens():
            connection = bridge_registry.get_for_token(record.token_id)
            records.append(
                BridgeTokenPublic(
                    token_id=record.token_id,
                    label=record.label,
                    created_at=record.created_at,
                    online=connection is not None,
                    provider_url=connection.provider_url if connection is not None else None,
                )
            )
        return records

    @router.post(
        "/bridges",
        response_model=BridgeTokenCreated,
        status_code=201,
        operation_id="createBridge",
        summary="Create a bridge token (Task #0015)",
    )
    def create_bridge(
        request: Request,
        payload: BridgeTokenCreate,
        _: Annotated[None, Depends(require_operator)],
    ) -> BridgeTokenCreated:
        try:
            record, plaintext = bridge_service.create_token(
                label=payload.label, plaintext=payload.token
            )
        except BridgeError as exc:
            # Duplicate tokens are a conflict; everything else is a bad
            # request. The message never contains token material (HARD-003).
            status = 409 if "already registered" in str(exc) else 400
            raise HTTPException(status_code=status, detail=str(exc)) from exc
        # One-time token delivery (like proxy keys, ADR-0001 pattern): the
        # plaintext is returned EXACTLY ONCE here; only the SHA-256 hash is
        # stored and it is never logged, listed, or shown again
        # (REQ-100, HARD-003).
        return BridgeTokenCreated(
            token_id=record.token_id,
            label=record.label,
            created_at=record.created_at,
            online=False,
            provider_url=None,
            bridge_token=plaintext,
            bridge_url=_bridge_url(
                request, bridge_port, bridge_host, bridge_shared
            ),
        )

    @router.post(
        "/bridges/{token_id}/rotate",
        response_model=BridgeTokenCreated,
        operation_id="rotateBridge",
        summary="Re-create a bridge token for the Web UI (Task #0100)",
    )
    def rotate_bridge(
        request: Request,
        token_id: str,
        response: Response,
        _: Annotated[None, Depends(require_operator)],
    ) -> BridgeTokenCreated:
        """Replace one token hash and disconnect any live old-token session."""
        if bridge_service.get_token(token_id) is None:
            raise HTTPException(
                status_code=404, detail=f"bridge token '{token_id}' does not exist"
            )
        try:
            record, plaintext = bridge_service.rotate_token(token_id)
        except BridgeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        # A live connection authenticated with the old token must not survive
        # re-creation. The provider record and scanned models stay intact.
        bridge_registry.disconnect(token_id)
        response.headers["Cache-Control"] = "no-store"
        return BridgeTokenCreated(
            token_id=record.token_id,
            label=record.label,
            created_at=record.created_at,
            online=False,
            provider_url=None,
            bridge_token=plaintext,
            bridge_url=_bridge_url(
                request, bridge_port, bridge_host, bridge_shared
            ),
        )

    @router.delete(
        "/bridges/{token_id}",
        status_code=204,
        operation_id="revokeBridge",
        summary="Revoke a bridge token (Task #0015)",
    )
    def revoke_bridge(
        token_id: str,
        _: Annotated[None, Depends(require_operator)],
    ) -> Response:
        if not bridge_service.revoke_token(token_id):
            raise HTTPException(
                status_code=404, detail=f"bridge token '{token_id}' does not exist"
            )
        # Take a live bridge down immediately (the CLI revoke cannot reach
        # the in-memory registry; the transport's token check covers that
        # path on the next request). The provider record survives.
        bridge_registry.disconnect(token_id)
        return Response(status_code=204)

    # --- Status snapshot (Task #0020) -----------------------------------------

    @router.get(
        "/status",
        response_model=StatusSnapshot,
        operation_id="getStatus",
        summary="Status snapshot for the Web UI status page (Task #0020)",
    )
    def get_status(
        _: Annotated[None, Depends(require_operator)],
    ) -> StatusSnapshot:
        """The status page data: diagram nodes + client activity per token.

        The snapshot carries NO key material - never a plaintext key, not
        even the hash, and no provider credential (HARD-003, REQ-100);
        client identities are only exposed as counts. The builder
        refreshes the config store first, so changes made by the CLI in
        another process are visible without a restart - the Web UI polls
        this endpoint and re-renders as soon as ``config_fingerprint``
        changes (auto-update on config change).
        """
        return build_status(
            config=config, secrets=secrets, activity=activity, usage=usage
        )

    return router
