"""Proxy HTTP surface: authentication, account scoping, forwarding, management API.

Public API: ``create_app`` (FastAPI app factory), ``RequestForwarder``,
``ForwardedResponse``, ``ForwardingError``, ``InvalidModelReference``,
``ModelNotReachable``, ``BridgeOffline``, ``redact_credential``,
``CHAT_COMPLETIONS_PATH``, ``FORWARD_TIMEOUT``, ``ManagementAuth``,
``MANAGEMENT_TOKEN_ENV_VAR``, ``build_management_router``. The provider
bridge (Task #0015) lives in ``roxyllm.bridge``; its WebSocket endpoint
is mounted by ``create_app``.
"""

from roxyllm.proxy.forwarding import (
    CHAT_COMPLETIONS_PATH,
    FORWARD_TIMEOUT,
    BridgeOffline,
    ForwardedResponse,
    ForwardingError,
    InvalidModelReference,
    ModelNotReachable,
    RequestForwarder,
    redact_credential,
)
from roxyllm.proxy.management import (
    MANAGEMENT_TOKEN_ENV_VAR,
    ManagementAuth,
    build_management_router,
)
from roxyllm.proxy.server import create_app

__all__ = [
    CHAT_COMPLETIONS_PATH,
    FORWARD_TIMEOUT,
    MANAGEMENT_TOKEN_ENV_VAR,
    "BridgeOffline",
    "ForwardedResponse",
    "ForwardingError",
    "InvalidModelReference",
    "ManagementAuth",
    "ModelNotReachable",
    "RequestForwarder",
    "build_management_router",
    "create_app",
    "redact_credential",
]
