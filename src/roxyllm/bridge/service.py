"""Bridge token management (Task #0015).

The provider BRIDGE brings a LOCAL LLM provider (behind NAT/firewall, e.g.
a llama.cpp server on a laptop) into the proxy: the proxy generates a
bridge token, and a ``roxyllm bridge`` CLI running next to the local
provider authenticates with that token over an outbound WebSocket
connection (encrypted when the proxy URL is https - see
``roxyllm/bridge/server.py`` for the protocol).

Security design (same class as proxy keys - REQ-100, HARD-003, STD-001):

- Tokens are generated with the ``secrets`` module (256 bits of entropy)
  and stored only as SHA-256 hashes by the ``ConfigStore``. A freshly
  generated plaintext token is returned to the caller exactly once (key
  delivery at creation) and never persisted, logged, or listed again.
- Authentication resolves the token hash in constant time
  (``ConfigStore.resolve_bridge_token``). Error messages never contain
  token material.
"""

from __future__ import annotations

import secrets

from roxyllm.storage.models import BridgeTokenRecord, Provider
from roxyllm.storage.store import ConfigStore, StorageError

#: Entropy of generated bridge tokens: ``secrets.token_urlsafe(32)`` yields
#: a 43-character URL-safe string with 256 bits of entropy (same as proxy
#: keys; governance STD-001).
BRIDGE_TOKEN_BYTES = 32

#: The provider type of a bridge-registered provider. Bridge providers are
#: first-class ``Provider`` records: accounts select them like any other
#: provider (HARD-004), models can be scanned through the bridge (REQ-002)
#: and they appear in the openconfig export (REQ-005).
BRIDGE_PROVIDER_TYPE = "bridge"


class BridgeError(Exception):
    """Bridge token management error.

    Messages never contain token material (HARD-003).
    """


def generate_bridge_token() -> str:
    """Generate a high-entropy bridge token (cryptographically random)."""
    return secrets.token_urlsafe(BRIDGE_TOKEN_BYTES)


def bridge_provider_id(token_id: str) -> str:
    """Deterministic provider id bound to a bridge token.

    Deriving the id from the token keeps the binding stable across
    restarts and reconnects without an extra stored reference: the provider
    record of token ``<id>`` is always ``bridge-<id>``.
    """
    return f"{BRIDGE_PROVIDER_TYPE}-{token_id}"


class BridgeService:
    """Manages bridge tokens and their bound provider records (Task #0015).

    Thin business-logic layer over the ``ConfigStore``: it validates input
    at the boundary (STD-001), generates token material, and keeps every
    secret out of logs and error messages (HARD-003).
    """

    def __init__(self, config: ConfigStore) -> None:
        self.config = config

    # --- Tokens ---------------------------------------------------------------

    def create_token(
        self,
        *,
        label: str = "",
        plaintext: str | None = None,
    ) -> tuple[BridgeTokenRecord, str]:
        """Create a bridge token and return ``(record, plaintext)``.

        When ``plaintext`` is None a high-entropy token is generated with
        the ``secrets`` module. Only the SHA-256 hash is stored; the
        plaintext is returned to the caller exactly once (key delivery at
        creation) and never persisted, logged, or listed again
        (REQ-100, HARD-003). Raises ``BridgeError`` on empty or duplicate
        tokens.
        """
        token = plaintext.strip() if plaintext else generate_bridge_token()
        if not token:
            raise BridgeError("bridge token must not be empty")
        try:
            record = self.config.add_bridge_token(token, label=label)
        except StorageError as exc:
            raise BridgeError(str(exc)) from exc
        return record, token

    def rotate_token(
        self, token_id: str, *, plaintext: str | None = None
    ) -> tuple[BridgeTokenRecord, str]:
        """Replace a token hash and return ``(record, plaintext)`` once.

        The record id and metadata stay unchanged, which preserves the bound
        provider id and scanned models. A generated token is used when no
        plaintext is supplied; only its hash is persisted (HARD-003).
        """
        token = plaintext.strip() if plaintext is not None else generate_bridge_token()
        if not token:
            raise BridgeError("bridge token must not be empty")
        try:
            record = self.config.replace_bridge_token(token_id, token)
        except StorageError as exc:
            raise BridgeError(str(exc)) from exc
        return record, token

    def get_token(self, token_id: str) -> BridgeTokenRecord | None:
        """The token record (hash only), or None when unknown/revoked."""
        return self.config.get_bridge_token(token_id)

    def list_tokens(self) -> list[BridgeTokenRecord]:
        """List token records (hash only - never the plaintext token)."""
        return self.config.list_bridge_tokens()

    def revoke_token(self, token_id: str) -> bool:
        """Revoke a bridge token by its record id."""
        return self.config.remove_bridge_token(token_id)

    def authenticate(self, plaintext_token: str | None) -> BridgeTokenRecord | None:
        """Resolve a plaintext bridge token to its record.

        Returns None for missing/unknown tokens (constant-time hash compare
        in the store). The plaintext token is never logged (HARD-003).
        """
        if not plaintext_token:
            return None
        return self.config.resolve_bridge_token(plaintext_token)

    # --- Bound provider record --------------------------------------------------

    def upsert_bridge_provider(self, *, token_id: str, name: str, provider_url: str) -> Provider:
        """Create or update the provider record bound to a bridge token.

        Called when a bridge connects (Task #0015): the provider gets the
        deterministic id ``bridge-<token_id>``, type ``"bridge"`` and the
        local provider URL the bridge declared. An update replaces the
        record IN PLACE - the scanned models of the provider survive a
        reconnect (``ConfigStore.update_provider``, like accounts).
        Raises ``ValueError`` for an invalid provider URL (pydantic
        boundary check: http/https only).
        """
        provider_id = bridge_provider_id(token_id)
        provider = Provider(
            id=provider_id,
            type=BRIDGE_PROVIDER_TYPE,
            name=name,
            base_url=provider_url,
        )
        existing = self.config.get_provider(provider_id)
        if existing is None:
            return self.config.add_provider(provider)
        provider.created_at = existing.created_at
        return self.config.update_provider(provider)
