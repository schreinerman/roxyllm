"""Bridge-only HTTP/WebSocket surface for a dedicated bridge port."""

from collections.abc import Iterable

from fastapi import FastAPI

from roxyllm import __version__
from roxyllm.bridge.registry import BridgeRegistry
from roxyllm.bridge.server import HELLO_TIMEOUT, build_bridge_router
from roxyllm.proxy.activity import ClientActivityTracker
from roxyllm.proxy.network import NetworkAllowlistMiddleware
from roxyllm.proxy.security_headers import SecurityHeadersMiddleware
from roxyllm.proxy.server import build_services
from roxyllm.storage.store import ConfigStore, SecretsStore
from roxyllm.storage.usage import TokenUsageStore


def create_bridge_app(
    *,
    config: ConfigStore | None = None,
    secrets: SecretsStore | None = None,
    bridge_registry: BridgeRegistry | None = None,
    activity: ClientActivityTracker | None = None,
    usage: TokenUsageStore | None = None,
    bridge_hello_timeout: float = HELLO_TIMEOUT,
    allowed_hostnames: Iterable[str] | str | None = None,
    allowed_ips: Iterable[str] | str | None = None,
) -> FastAPI:
    """Build the minimal bridge surface with a liveness endpoint."""
    services = build_services(
        config=config,
        secrets=secrets,
        bridge_registry=bridge_registry,
        activity=activity,
        usage=usage,
    )
    app = FastAPI(
        title="RoxyLLM bridge",
        version=__version__,
        openapi_url=None,
        docs_url=None,
        redoc_url=None,
        swagger_ui_oauth2_redirect_url=None,
        description="Dedicated provider bridge WebSocket surface.",
    )
    # Keep security headers outside the allowlist rejection response.
    app.add_middleware(
        NetworkAllowlistMiddleware,
        allowed_hostnames=allowed_hostnames,
        allowed_ips=allowed_ips,
    )
    app.add_middleware(SecurityHeadersMiddleware)

    @app.get("/health", operation_id="health", summary="Liveness probe")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(
        build_bridge_router(
            bridge_service=services.bridge_service,
            bridge_registry=services.bridge_registry,
            hello_timeout=bridge_hello_timeout,
        )
    )
    app.state.bridge_registry = services.bridge_registry
    app.state.bridge_service = services.bridge_service
    app.state.usage = services.usage
    return app
