"""Web interface HTTP surface on its configured listener (Task #0016, REQ-006).

Independent or shared listeners (``roxyllm serve --port 8000 --web-port
80``; ports and hosts assignable via CLI or environment - LLMPROXY_PORT /
LLMPROXY_WEB_PORT, Task #0035 and Task #0079): the PROXY surface listens
on ``--host``/``--port``; the WEB INTERFACE built here listens on
``--web-host``/``--web-port``. The BRIDGE surface can share either
listener or use its own ``--bridge-host``/``--bridge-port``:

- web listener: ``GET /health``, ``GET /`` / ``GET /ui``
  (the operator Web UI shell - Task #0035: the UI lives at the root on
  its own listener), ``GET /webui`` (forwards to ``/``), ``/api/v1/*``
  (the management API, ADR-0002) and ``GET /openconfig.json``.
- proxy listener: ``GET /health``, ``/v1/models``,
  ``POST /v1/chat/completions``, ``GET /openconfig.json`` and optionally
  ``WS /bridge`` (see ``roxyllm/proxy/server.py``).
- bridge listener: ``GET /health`` and ``WS /bridge`` only (see
  ``roxyllm/proxy/bridge_server.py``).

The Web UI page and its JavaScript use RELATIVE api paths, so serving
the page and the management API from the SAME app keeps the UI
same-origin on the web listener - no CORS, no token leak across origins.

``GET /openconfig.json`` is served by BOTH surfaces (the contract
documents the union): the web interface copy points its ``baseURL`` at
the PROXY listener (``proxy_port``), because clients must never be pointed
at the web listener. The export keeps its proxy-key authentication and
account scoping there (HARD-002/HARD-004), identical to the proxy copy.

When the proxy and WebUI have the same bind host and port, ``serve`` runs
ONE ``create_app`` server (full surface; the Web UI is served at
``/webui`` and ``/`` / ``/ui`` forward there - Task #0035) and this module
is not used for that listener. Equal numeric ports on different hosts
remain independent listeners.

Note: like ``server.py`` this module deliberately does NOT use
``from __future__ import annotations`` - FastAPI resolves the endpoint
signatures at definition time, and the routes are closures over the app
services.
"""

from collections.abc import Iterable
from typing import Annotated, Callable

import httpx
from fastapi import FastAPI, HTTPException, Request, Security
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from roxyllm import __version__
from roxyllm.bridge.registry import BridgeRegistry
from roxyllm.bridge.server import HELLO_TIMEOUT, build_bridge_router
from roxyllm.providers.registry import AdapterRegistry
from roxyllm.proxy.activity import ClientActivityTracker
from roxyllm.proxy.management import ManagementAuth, build_management_router
from roxyllm.proxy.network import NetworkAllowlistMiddleware
from roxyllm.proxy.openconfig import build_openconfig
from roxyllm.proxy.security_headers import SecurityHeadersMiddleware
from roxyllm.proxy.security_txt import build_security_txt_router
from roxyllm.proxy.server import build_services
from roxyllm.proxy.webui import build_webui_router
from roxyllm.storage.store import ConfigStore, SecretsStore
from roxyllm.storage.usage import TokenUsageStore

# Bearer scheme; auto_error=False so the dependency answers with the
# 401 + WWW-Authenticate challenge required by the contract (HARD-002),
# exactly like the proxy surface in server.py.
_bearer_scheme = HTTPBearer(auto_error=False)


def proxy_base_url(request: Request, proxy_port: int | None) -> str:
    """The base URL clients must use for the PROXY (not the web listener).

    ``proxy_port`` is None (standalone web app / shared-port mode): the
    request's own base URL - the web interface IS the proxy there. With
    a proxy port (independent proxy listener): keep the scheme and hostname
    the browser used and swap the port, so the exported openconfig.json
    points clients at the proxy surface instead of this web listener.
    """
    if proxy_port is None:
        return str(request.base_url).rstrip("/")
    url = request.url
    hostname = url.hostname or "127.0.0.1"
    # IPv6 literals appear bracketed in the Host header; keep them valid.
    netloc = f"[{hostname}]" if ":" in hostname else hostname
    return f"{url.scheme}://{netloc}:{proxy_port}"


def create_web_app(
    *,
    config: ConfigStore | None = None,
    secrets: SecretsStore | None = None,
    adapters: AdapterRegistry | None = None,
    client_factory: Callable[[], httpx.Client] | None = None,
    management_token: str | None = None,
    bridge_port: int | None = None,
    bridge_host: str | None = None,
    bridge_shared: bool | None = None,
    bridge_registry: BridgeRegistry | None = None,
    activity: ClientActivityTracker | None = None,
    usage: TokenUsageStore | None = None,
    proxy_port: int | None = None,
    bridge: bool = False,
    bridge_hello_timeout: float = HELLO_TIMEOUT,
    allowed_hostnames: Iterable[str] | str | None = None,
    allowed_ips: Iterable[str] | str | None = None,
) -> FastAPI:
    """Build the roxyllm WEB INTERFACE app (Task #0016).

    Same injection points as ``create_app`` (tests stub the provider HTTP
    via ``client_factory``); ``management_token`` follows the ADR-0002
    rules (None reads ``LLMPROXY_MANAGEMENT_TOKEN``; without a token
    every management request answers 401 - secure by default).

    ``bridge_registry`` should be the SAME registry the proxy app uses
    (``serve`` shares one across all listeners in a multi-listener
    deployment) so bridge provider scans see the live connections.
    ``proxy_port`` is the port the PROXY surface listens on; the
    openconfig export served here points its ``baseURL`` at it.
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
    accounts = services.accounts
    activity = services.activity
    usage = services.usage
    management_auth = ManagementAuth(management_token, config=config)

    # Task #0066: disable FastAPI's automatic documentation surface.
    app = FastAPI(
        title="RoxyLLM web interface",
        version=__version__,
        openapi_url=None,
        docs_url=None,
        redoc_url=None,
        swagger_ui_oauth2_redirect_url=None,
        description=(
            "Operator Web interface of RoxyLLM (Task #0016): the "
            "self-contained Web UI (GET /, /ui, /webui), the management "
            "API (/api/v1, operator token, ADR-0002), the liveness probe "
            "(/health) and the openconfig.json download whose baseURL "
            "points at the proxy surface. Clients talk to the proxy "
            "surface (/v1/*), never to this web interface."
        ),
    )
    # Security response headers on EVERY response (Task #0039,
    # BeST security.md section 8; same middleware as the proxy surface).
    # Keep security headers outside the allowlist rejection response.
    app.add_middleware(
        NetworkAllowlistMiddleware,
        allowed_hostnames=allowed_hostnames,
        allowed_ips=allowed_ips,
    )
    app.add_middleware(SecurityHeadersMiddleware)

    # RFC 9116 security.txt from the operator-supplied LLMPROXY_SECURITY_*
    # environment (Task #0040, EU CRA Art. 13) - same routes and rules as
    # the proxy surface (served by BOTH surfaces, like /health).
    app.include_router(build_security_txt_router())

    @app.get(
        "/health",
        operation_id="health",
        summary="Liveness probe (no authentication)",
    )
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get(
        "/openconfig.json",
        operation_id="openconfigExport",
        summary="openconfig.json client export (REQ-005)",
    )
    def openconfig_export(
        request: Request,
        credentials: Annotated[
            HTTPAuthorizationCredentials | None, Security(_bearer_scheme)
        ],
    ) -> JSONResponse:
        """The openconfig download on the web interface (Task #0016).

        Identical authentication and scoping to the proxy surface copy
        (the client's OWN proxy key, account-scoped models, HARD-002 /
        HARD-004 / HARD-001); only the exported ``baseURL`` differs - it
        points at the PROXY port so clients are configured against the
        proxy surface, never against this web interface.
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
        # The openconfig download is a token endpoint too: record the
        # client activity for the status page (Task #0020). Key ID and a
        # privacy-safe fingerprint only - never key material (HARD-003).
        activity.record(
            session.key_record.key_id,
            user_agent=request.headers.get("user-agent", ""),
            client_host=request.client.host if request.client else "",
        )
        document = build_openconfig(
            account=session.account,
            models=config.list_models(),
            providers=config.list_providers(),
            api_key=credentials.credentials,
            base_url=proxy_base_url(request, proxy_port),
        )
        return JSONResponse(
            content=document,
            headers={"Content-Disposition": 'attachment; filename="openconfig.json"'},
        )

    # Management API (REQ-006, Task #0011): the operator surface the Web
    # UI talks to - same origin as the page, no CORS needed.
    app.include_router(
        build_management_router(
            config=config,
            providers=services.providers,
            accounts=accounts,
            discovery=services.discovery,
            secrets=secrets,
            auth=management_auth,
            bridge_service=services.bridge_service,
            bridge_registry=services.bridge_registry,
            client_factory=client_factory,
            activity=activity,
            usage=usage,
            bridge_port=bridge_port,
            bridge_host=bridge_host,
            bridge_shared=bridge_shared,
        )
    )

    # Web UI shell (REQ-006, Task #0012). Task #0035 (port routing): on
    # the web interface's own port the UI is served at / and /ui; /webui
    # forwards back to /.
    app.include_router(build_webui_router(shared_port=False))

    if bridge:
        app.include_router(
            build_bridge_router(
                bridge_service=services.bridge_service,
                bridge_registry=services.bridge_registry,
                hello_timeout=bridge_hello_timeout,
            )
        )

    # Test/inspection access to the live bridge state (in memory, no
    # secret material - the registry holds connections, never tokens).
    app.state.bridge_registry = services.bridge_registry
    app.state.bridge_service = services.bridge_service
    app.state.usage = services.usage

    return app
