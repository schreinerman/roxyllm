"""FastAPI HTTP surface of roxyllm (REQ-003, REQ-004).

Contract-first (governance P-002): the contract is
``project/openapi/roxyllm.yaml``; this module implements it and the test
``tests/unit/test_openapi_contract.py`` keeps both in sync.

Endpoints:

- ``GET /health``               - liveness, no authentication (HARD-002
  exception class; alongside the Web UI shell routes).
- ``GET /.well-known/security.txt`` and ``GET /security.txt``
                                  - the operator-supplied RFC 9116
    security.txt (Task #0040, EU CRA Art. 13): fields from the
    ``LLMPROXY_SECURITY_*`` environment (docker-compose.yml / .env),
    404 when no contact is configured. Implemented in
    ``roxyllm/proxy/security_txt.py``.
- ``GET /v1/models``            - the account-scoped model list (REQ-004,
  HARD-004): only providers/models selected inside the account are listed.
- ``POST /v1/chat/completions`` - forwards the request to the provider
  with the registered provider credential (REQ-003, HARD-001).
- ``GET /openconfig.json``       - the openconfig.json client export
  (REQ-005): opencode config format, account-scoped models with their
  parameters, the proxy baseURL and the client's OWN proxy key.
- ``POST /v1/keys``             - an account master registers an ordinary
  key for its own account (Task #0099, ADR-0011).
- ``/api/v1/*``                  - the management API for the Web UI
  (REQ-006, Task #0011): providers, models, accounts and proxy keys,
  authenticated with the operator's management token (ADR-0002); client
  proxy keys never grant management access. Implemented in
  ``roxyllm/proxy/management.py``.
- ``GET /ui``, ``GET /`` and ``GET /webui``
                                  - the operator Web UI routes (REQ-006,
  Task #0012; Task #0035 port routing): this full surface IS the
  shared-port mode - the Web UI shell is served at the dedicated
  ``/webui`` location while ``/`` (Task #0013, REQ-007: a web preview
  opened at its base URL must reach the UI) and the legacy ``/ui``
  forward there (307, relative Location). A static self-contained
  page; all its data comes from the authenticated ``/api/v1`` API.
  Implemented in ``roxyllm/proxy/webui.py``.
- ``WS /bridge``                 - the provider bridge endpoint
  (Task #0015): a running ``roxyllm bridge`` CLI connects OUTBOUND with
  a bridge token and brings its LOCAL LLM provider into the proxy; the
  WebSocket protocol is documented in ``roxyllm/bridge/server.py`` (a
  WebSocket upgrade is not an HTTP operation, so the route is not part of
  the OpenAPI contract). Implemented in ``roxyllm/bridge/server.py``.

Listener configuration (Task #0016, Task #0079): ``roxyllm serve`` can
run the PROXY surface on ``--host``/``--port`` (default ``0.0.0.0:8000``),
the WEB INTERFACE (Web UI + ``/api/v1`` management API + openconfig
download pointing at the proxy port) on ``--web-host``/``--web-port``
(default ``0.0.0.0:80``), and the BRIDGE surface on
``--bridge-host``/``--bridge-port`` (default ``0.0.0.0`` and the proxy
port). All three can be assigned through environment variables; CLI flags
take precedence. Equal host/port pairs share one listener and app, while
distinct pairs get independent listeners in one process over shared
services (``build_services``). The web interface is built by
``roxyllm/proxy/webserver.py`` (``create_web_app``), the bridge-only
surface by ``roxyllm/proxy/bridge_server.py`` (``create_bridge_app``), and
this module's ``create_app`` builds the proxy surface (and, by default,
the FULL surface for shared-port mode and single-process use). When the
proxy and WebUI share a listener, the Web UI is served at ``/webui`` and
``/`` / ``/ui`` forward there (Task #0035).

Authentication (REQ-003): every endpoint except ``/health`` requires the
``Authorization: Bearer <proxy key>`` header with a valid proxy key; the
key maps to the account that scopes the request (HARD-002, HARD-004).

Requests without or with a wrong proxy key are rejected with 401 and the
``WWW-Authenticate: Bearer`` challenge.

Note: this module deliberately does NOT use ``from __future__ import
annotations`` - FastAPI resolves the endpoint signatures at definition
time, and the routes are closures over the app services.
"""

import json
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Annotated, Callable

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request, Response, Security
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict
from starlette.concurrency import run_in_threadpool

from roxyllm import __version__
from roxyllm.accounts import AccountError, AccountService, AuthenticatedSession
from roxyllm.bridge.registry import BridgeRegistry
from roxyllm.bridge.server import HELLO_TIMEOUT, build_bridge_router
from roxyllm.bridge.service import BridgeService
from roxyllm.bridge.transport import make_bridge_client
from roxyllm.discovery import ModelDiscovery
from roxyllm.providers.registry import (
    AdapterRegistry,
    ProviderRegistry,
    default_adapter_registry,
)
from roxyllm.proxy.activity import ClientActivityTracker
from roxyllm.proxy.forwarding import ForwardingError, RequestForwarder
from roxyllm.proxy.management import ManagementAuth, ProxyKeyCreated, build_management_router
from roxyllm.proxy.model_views import client_model_views, default_client_model
from roxyllm.proxy.network import NetworkAllowlistMiddleware
from roxyllm.proxy.openconfig import build_openconfig
from roxyllm.proxy.security_headers import SecurityHeadersMiddleware
from roxyllm.proxy.security_txt import build_security_txt_router
from roxyllm.proxy.webui import build_webui_router
from roxyllm.storage.store import ConfigStore, SecretsStore, hash_proxy_key
from roxyllm.storage.usage import TokenUsageStore

# Bearer scheme; auto_error=False so the dependency answers with the
# 401 + WWW-Authenticate challenge required by the contract (REQ-003).
_bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class ExportRequest:
    """An authenticated openconfig export request (REQ-005).

    Carries the authenticated session AND the client's own plaintext
    proxy key - the export hands the key back to the client that owns it
    (REQ-100 allows the account's own key in the export). The key is used
    for this response only; it is never logged (HARD-003).
    """

    session: AuthenticatedSession
    api_key: str


class ApiKeyRotated(BaseModel):
    """One-time plaintext delivery after rotating the current client key."""

    api_key: str


class ProxyKeyRegistration(BaseModel):
    """Label-only input for delegated ordinary-key registration (Task #0099)."""

    model_config = ConfigDict(extra="forbid")

    label: str = ""


@dataclass(frozen=True)
class AppServices:
    """The shared service objects behind the HTTP surfaces (Task #0016).

    ``create_app`` (proxy surface), ``create_web_app`` (web interface,
    ``roxyllm/proxy/webserver.py``) and ``create_bridge_app`` (bridge-only
    surface) build their routes over ONE instance of this container, so a
    multi-listener deployment shares the stores, the discovery/forwarding
    services and the LIVE bridge connections between all listeners of the
    same process - e.g. a bridge token created through the web interface
    is immediately usable on the proxy listener, and bridge provider scans
    see the live bridge connections.
    """

    config: ConfigStore
    secrets: SecretsStore
    providers: ProviderRegistry
    accounts: AccountService
    discovery: ModelDiscovery
    forwarder: RequestForwarder
    bridge_registry: BridgeRegistry
    bridge_service: BridgeService
    #: Live client activity per proxy key token endpoint (Task #0020).
    #: Shared between all surfaces of a multi-listener deployment so the
    #: status page (web interface) sees the clients of the proxy listener.
    activity: ClientActivityTracker
    #: Persistent PP/TG counters shared by every HTTP surface (Task #0087).
    usage: TokenUsageStore


def build_services(
    *,
    config: ConfigStore | None = None,
    secrets: SecretsStore | None = None,
    adapters: AdapterRegistry | None = None,
    client_factory: Callable[[], httpx.Client] | None = None,
    bridge_registry: BridgeRegistry | None = None,
    activity: ClientActivityTracker | None = None,
    usage: TokenUsageStore | None = None,
) -> AppServices:
    """Build the service container shared by all HTTP surfaces.

    Stores default to the data directory (``LLMPROXY_DATA_DIR``);
    ``client_factory`` is injectable for tests (stub providers);
    ``bridge_registry`` is injectable so all listeners of a multi-listener
    deployment share one live-connection registry (Task #0016 and #0079);
    ``activity`` is injectable so all surfaces share one client activity
    tracker (Task #0020 - the web interface's status page shows the clients
    of the proxy listener). ``usage`` likewise shares the persistent PP/TG
    counters between the proxy and Web UI listeners (Task #0087).
    """
    config = config if config is not None else ConfigStore()
    secrets = secrets if secrets is not None else SecretsStore()
    adapter_registry = (
        adapters if adapters is not None else default_adapter_registry()
    )
    providers = ProviderRegistry(config, secrets, adapter_registry)
    accounts = AccountService(config)
    bridge_registry = bridge_registry if bridge_registry is not None else BridgeRegistry()
    bridge_service = BridgeService(config)
    activity = activity if activity is not None else ClientActivityTracker()
    usage = usage if usage is not None else TokenUsageStore(directory=config.directory)

    def bridge_client_factory(provider_id: str) -> httpx.Client:
        """Relay client of a bridge provider (Task #0015).

        The local provider URL is only reachable through the live bridge
        connection; the transport also re-checks the token on every
        request, so a revoked token stops serving at once even when the
        tunnel is still up (the CLI revoke cannot reach this registry).
        """
        return make_bridge_client(
            get_connection=lambda: bridge_registry.get_for_provider(provider_id),
            is_token_active=lambda token_id: bridge_service.get_token(token_id) is not None,
        )

    discovery = ModelDiscovery(
        config, secrets, adapter_registry, bridge_client_factory=bridge_client_factory
    )
    forwarder = RequestForwarder(
        providers,
        client_factory=client_factory,
        bridge_client_factory=bridge_client_factory,
    )
    return AppServices(
        config=config,
        secrets=secrets,
        providers=providers,
        accounts=accounts,
        discovery=discovery,
        forwarder=forwarder,
        bridge_registry=bridge_registry,
        bridge_service=bridge_service,
        activity=activity,
        usage=usage,
    )


def create_app(
    *,
    config: ConfigStore | None = None,
    secrets: SecretsStore | None = None,
    adapters: AdapterRegistry | None = None,
    client_factory: Callable[[], httpx.Client] | None = None,
    management_token: str | None = None,
    bridge_hello_timeout: float = HELLO_TIMEOUT,
    bridge_port: int | None = None,
    bridge_host: str | None = None,
    bridge_shared: bool | None = None,
    bridge_registry: BridgeRegistry | None = None,
    activity: ClientActivityTracker | None = None,
    usage: TokenUsageStore | None = None,
    management: bool = True,
    webui: bool = True,
    bridge: bool = True,
    allowed_hostnames: Iterable[str] | str | None = None,
    allowed_ips: Iterable[str] | str | None = None,
) -> FastAPI:
    """Build the roxyllm FastAPI app.

    Stores default to the data directory (``LLMPROXY_DATA_DIR``);
    ``client_factory`` is injectable for tests (stub providers).
    ``management_token`` sets the operator token of the management API
    (REQ-006, ADR-0002); when None it is read from the
    ``LLMPROXY_MANAGEMENT_TOKEN`` environment variable. Without a token
    every management request is rejected with 401 (secure by default).
    ``bridge_hello_timeout`` bounds the hello phase of a bridge
    connection (Task #0015; short values make the timeout testable).

    Task #0016 (port separation): ``management=False, webui=False``
    builds the PROXY surface only (client endpoints + bridge); the web
    interface (Web UI + ``/api/v1``) then runs on its own listener via
    ``roxyllm.proxy.webserver.create_web_app``. ``bridge_registry``
    injects a shared live-connection registry. The defaults keep the
    FULL surface on one app - shared-port mode (same bind host and
    ``--web-port`` == ``--port``, Web UI additionally at ``/webui``) and
    single-process use keep working unchanged.
    """
    services = build_services(
        config=config,
        secrets=secrets,
        adapters=adapters,
        client_factory=client_factory,
        bridge_registry=bridge_registry,
        activity=activity,
        usage=usage,
    )
    config = services.config
    secrets = services.secrets
    providers = services.providers
    accounts = services.accounts
    discovery = services.discovery
    forwarder = services.forwarder
    bridge_registry = services.bridge_registry
    bridge_service = services.bridge_service
    activity = services.activity
    usage = services.usage
    management_auth = ManagementAuth(management_token, config=config)

    # Task #0066: disable FastAPI's automatic documentation surface.
    app = FastAPI(
        title="roxyllm",
        version=__version__,
        openapi_url=None,
        docs_url=None,
        redoc_url=None,
        swagger_ui_oauth2_redirect_url=None,
        description=(
            "Proxy in front of heterogeneous LLM providers. Clients "
            "authenticate with proxy keys; requests are forwarded with the "
            "registered provider credentials (the client key is never "
            "forwarded). The /api/v1 management surface configures the "
            "proxy for the Web UI and authenticates the operator with a "
            "dedicated management token (ADR-0002). The provider bridge "
            "(Task #0015) brings local LLM providers into the proxy over "
            "outbound WebSocket connections authenticated with bridge "
            "tokens."
        ),
    )
    # Security response headers on EVERY response (Task #0039,
    # BeST security.md section 8; values tuned for the self-contained
    # Web UI page - see roxyllm/proxy/security_headers.py).
    # Starlette wraps middleware in reverse registration order. Register the
    # allowlist first so the security headers also cover its 403 responses.
    app.add_middleware(
        NetworkAllowlistMiddleware,
        allowed_hostnames=allowed_hostnames,
        allowed_ips=allowed_ips,
    )
    app.add_middleware(SecurityHeadersMiddleware)

    # RFC 9116 security.txt from the operator-supplied LLMPROXY_SECURITY_*
    # environment (Task #0040, EU CRA Art. 13): /.well-known/security.txt
    # + /security.txt alias; 404 when no contact is configured.
    app.include_router(build_security_txt_router())

    def _resolve_session(
        credentials: HTTPAuthorizationCredentials | None,
        request: Request,
    ) -> AuthenticatedSession:
        """Resolve the proxy key to its account or reject with 401 (REQ-003).

        On success the client activity is recorded for the token endpoint
        (Task #0020): the status page counts the clients connected to
        every proxy key. Only the key ID and a privacy-safe client
        fingerprint are stored - never key material (HARD-003).
        """
        presented = credentials.credentials if credentials else None
        session = (
            None
            if management_auth.is_management_token(presented)
            else accounts.authenticate(presented)
        )
        if session is None:
            raise HTTPException(
                status_code=401,
                detail="missing or invalid proxy key",
                headers={"WWW-Authenticate": "Bearer"},
            )
        activity.record(
            session.key_record.key_id,
            user_agent=request.headers.get("user-agent", ""),
            client_host=request.client.host if request.client else "",
        )
        return session

    def require_session(
        credentials: Annotated[
            HTTPAuthorizationCredentials | None, Security(_bearer_scheme)
        ],
        request: Request,
    ) -> AuthenticatedSession:
        return _resolve_session(credentials, request)

    def require_master_session(
        credentials: Annotated[
            HTTPAuthorizationCredentials | None, Security(_bearer_scheme)
        ],
        request: Request,
    ) -> AuthenticatedSession:
        """Require an account master before validating registration input."""
        session = _resolve_session(credentials, request)
        if not session.key_record.is_master:
            raise HTTPException(
                status_code=403, detail="account master proxy key required"
            )
        return session

    def require_export_request(
        credentials: Annotated[
            HTTPAuthorizationCredentials | None, Security(_bearer_scheme)
        ],
        request: Request,
    ) -> ExportRequest:
        """Like ``require_session`` but also carries the client's own key.

        The openconfig export (REQ-005) needs the plaintext key to hand
        back to the client - REQ-100 explicitly allows the account's own
        proxy key in the export. Only reachable after successful
        authentication, so ``credentials`` is guaranteed to be set.
        """
        session = _resolve_session(credentials, request)
        return ExportRequest(session=session, api_key=credentials.credentials)

    @app.get(
        "/health",
        operation_id="health",
        summary="Liveness probe (no authentication)",
    )
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get(
        "/v1/models",
        operation_id="listModels",
        summary="Account-scoped model list (REQ-004)",
    )
    def list_models(
        session: Annotated[AuthenticatedSession, Depends(require_session)],
    ) -> dict:
        views = client_model_views(
            session.account,
            config.list_models(),
            config.list_providers(),
        )
        default = default_client_model(session.account, views)
        data = [
            {
                "id": view.handle,
                "name": view.label,
                "aliases": list(view.model.aliases),
                "default": view is default,
                "object": "model",
                "created": int(view.model.created_at.timestamp()),
                "owned_by": view.provider_handle,
            }
            for view in views
        ]
        return {
            "object": "list",
            "default": default.handle if default is not None else None,
            "data": data,
        }

    @app.post(
        "/v1/chat/completions",
        operation_id="chatCompletions",
        summary="Forwarded chat completion (REQ-003)",
    )
    async def chat_completions(
        request: Request,
        session: Annotated[AuthenticatedSession, Depends(require_session)],
    ) -> Response:
        raw_body = await request.body()
        try:
            payload = json.loads(raw_body)
        except ValueError:
            raise HTTPException(status_code=400, detail="request body must be valid JSON") from None
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="request body must be a JSON object")
        # The forwarder blocks on upstream HTTP; keep the event loop free.
        try:
            forwarded = await run_in_threadpool(forwarder.forward_chat, session.account, payload)
        except ForwardingError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
        # Task #0069: the forwarder returns the canonical resolved model
        # reference. Record only actual forwarded chat requests, never raw
        # selectors, invalid requests, or client credentials.
        activity.record_model(
            session.key_record.key_id,
            forwarded.model_ref,
            user_agent=request.headers.get("user-agent", ""),
            client_host=request.client.host if request.client else "",
        )
        # Task #0087: only a successful response with two valid standard
        # usage fields reaches the persistent counter. The forwarder sets
        # both fields to None for errors and missing/malformed usage.
        if (
            200 <= forwarded.status_code < 300
            and forwarded.pp is not None
            and forwarded.tg is not None
        ):
            provider_id, separator, _model_id = forwarded.model_ref.partition("/")
            if separator:
                usage.record(
                    key_id=session.key_record.key_id,
                    provider_id=provider_id,
                    model_ref=forwarded.model_ref,
                    pp=forwarded.pp,
                    tg=forwarded.tg,
                )
        return Response(
            content=forwarded.body,
            status_code=forwarded.status_code,
            media_type=forwarded.content_type,
        )

    @app.get(
        "/openconfig.json",
        operation_id="openconfigExport",
        summary="openconfig.json client export (REQ-005)",
    )
    def openconfig_export(
        request: Request,
        authorized: Annotated[ExportRequest, Depends(require_export_request)],
    ) -> JSONResponse:
        """The client's ready-to-use opencode configuration (REQ-005).

        Account-scoped (HARD-004): only the account's reachable models
        are exported. The ``apiKey`` is the client's OWN proxy key (the
        one it presented); provider credentials never appear (HARD-001).
        """
        document = build_openconfig(
            account=authorized.session.account,
            models=config.list_models(),
            providers=config.list_providers(),
            api_key=authorized.api_key,
            base_url=str(request.base_url).rstrip("/"),
        )
        return JSONResponse(
            content=document,
            headers={"Content-Disposition": 'attachment; filename="openconfig.json"'},
        )

    @app.post(
        "/v1/keys",
        response_model=ProxyKeyCreated,
        status_code=201,
        operation_id="registerProxyKey",
        summary="Register an ordinary key with an account master key (Task #0099)",
    )
    def register_proxy_key(
        payload: ProxyKeyRegistration,
        session: Annotated[AuthenticatedSession, Depends(require_master_session)],
        response: Response,
    ) -> ProxyKeyCreated:
        """Create an ordinary key for the authenticated master's account."""
        try:
            plaintext = accounts.create_proxy_key(
                session.account.id, label=payload.label, is_master=False
            )
        except AccountError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        key_hash = hash_proxy_key(plaintext)
        record = next(
            item
            for item in accounts.list_keys(session.account.id)
            if item.key_hash == key_hash
        )
        response.headers["Cache-Control"] = "no-store"
        return ProxyKeyCreated(
            key_id=record.key_id,
            account_id=record.account_id,
            label=record.label,
            created_at=record.created_at,
            is_master=record.is_master,
            api_key=plaintext,
        )

    @app.post(
        "/v1/apikey/rotate",
        operation_id="rotateApiKey",
        summary="Rotate the current client proxy key (Task #0071)",
    )
    def rotate_api_key(
        session: Annotated[AuthenticatedSession, Depends(require_session)],
        response: Response,
    ) -> ApiKeyRotated:
        """Rotate only the key bound to the authenticated session."""
        try:
            new_key = accounts.rotate_key(session.key_record.key_id)
        except AccountError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        response.headers["Cache-Control"] = "no-store"
        return ApiKeyRotated(api_key=new_key)

    @app.delete(
        "/v1/apikey",
        operation_id="invalidateApiKey",
        summary="Invalidate the current client proxy key (Task #0071)",
        status_code=204,
    )
    def invalidate_api_key(
        session: Annotated[AuthenticatedSession, Depends(require_session)],
    ) -> Response:
        """Revoke only the key bound to the authenticated session."""
        accounts.revoke_key(session.key_record.key_id)
        return Response(status_code=204)

    # Management API for the Web UI (REQ-006, Task #0011): operators
    # authenticate with the management token, never with client proxy keys.
    # Task #0016: skipped in the proxy-only surface (management=False);
    # the web interface then serves /api/v1 on its own listener.
    if management:
        app.include_router(
            build_management_router(
                config=config,
                providers=providers,
                accounts=accounts,
                discovery=discovery,
                secrets=secrets,
                auth=management_auth,
                bridge_service=bridge_service,
                bridge_registry=bridge_registry,
                client_factory=client_factory,
                activity=activity,
                usage=usage,
                bridge_port=bridge_port,
                bridge_host=bridge_host,
                bridge_shared=bridge_shared,
            )
        )

    # Provider bridge (Task #0015): the WS /bridge endpoint a running
    # roxyllm bridge CLI connects to with its bridge token.
    if bridge:
        app.include_router(
            build_bridge_router(
                bridge_service=bridge_service,
                bridge_registry=bridge_registry,
                hello_timeout=bridge_hello_timeout,
            )
        )
    # Test/inspection access to the live bridge state (in memory, no
    # secret material - the registry holds connections, never tokens).
    app.state.bridge_registry = bridge_registry
    app.state.bridge_service = bridge_service
    app.state.usage = usage

    # Web UI shell (REQ-006, Task #0012): all configuration data flows
    # through the authenticated /api/v1 API. Task #0016: skipped in the
    # proxy-only surface (webui=False); the web interface serves /, /ui
    # and /webui on its own listener. Task #0035 (port routing): the full
    # surface IS shared-port mode - the Web UI lives at /webui and / and
    # /ui forward there (the root namespace belongs to the proxy).
    if webui:
        app.include_router(build_webui_router(shared_port=True))

    return app
