"""Account and proxy key management (REQ-003, REQ-004).

Public API: ``AccountService``, ``AuthenticatedSession``, ``AccountError``,
``generate_proxy_key``, ``PROXY_KEY_BYTES``, ``KEEP_DEFAULT_MODEL``.
"""

from roxyllm.accounts.service import (
    KEEP_DEFAULT_MODEL,
    PROXY_KEY_BYTES,
    AccountError,
    AccountService,
    AuthenticatedSession,
    generate_proxy_key,
)

__all__ = [
    KEEP_DEFAULT_MODEL,
    PROXY_KEY_BYTES,
    "AccountError",
    "AccountService",
    "AuthenticatedSession",
    "generate_proxy_key",
]
