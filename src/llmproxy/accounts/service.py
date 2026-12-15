"""Account and proxy key management (REQ-003, REQ-004).

Public API: ``AccountService``, ``AuthenticatedSession``, ``AccountError``,
``generate_proxy_key``, ``PROXY_KEY_BYTES``.

Security design (REQ-100, HARD-001, HARD-003, governance STD-001):

- Proxy keys are generated with the ``secrets`` module (256 bits of
  entropy) and stored only as SHA-256 hashes by the ``ConfigStore``. A
  freshly generated plaintext key is returned to the caller exactly once
  (key delivery at creation) and never persisted, logged, or listed again.
- Authentication resolves the key hash in constant time
  (``ConfigStore.resolve_proxy_key``) and returns the bound account.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass

from llmproxy.storage.models import Account, ProxyKeyRecord
from llmproxy.storage.store import ConfigStore, StorageError

#: Entropy of generated proxy keys: ``secrets.token_urlsafe(32)`` yields a
#: 43-character URL-safe string with 256 bits of entropy (governance
#: STD-001; storage conventions knowledge: keys must be high-entropy).
PROXY_KEY_BYTES = 32


class AccountError(Exception):
    """Account / proxy key management error.

    Messages never contain key material or credentials (HARD-003).
    """


def generate_proxy_key() -> str:
    """Generate a high-entropy proxy key (cryptographically random)."""
    return secrets.token_urlsafe(PROXY_KEY_BYTES)


@dataclass(frozen=True)
class AuthenticatedSession:
    """The result of a successful proxy key authentication (REQ-003).

    Holds the account bound to the key (REQ-004) and the key record. The
    key record contains only the hash - never the plaintext key.
    """

    account: Account
    key_record: ProxyKeyRecord


class AccountService:
    """Manages accounts, their provider/model selection, and proxy keys.

    Thin business-logic layer over the ``ConfigStore``: it validates input
    at the boundary (STD-001), generates key material, and keeps every
    secret out of logs and error messages (HARD-003).
    """

    def __init__(self, config: ConfigStore) -> None:
        self.config = config

    # --- Accounts (REQ-004) ---------------------------------------------------

    def create_account(
        self,
        name: str,
        *,
        provider_ids: list[str] | None = None,
        model_refs: list[str] | None = None,
    ) -> Account:
        """Create an account with an optional provider/model selection.

        Raises ``AccountError`` when the selection references unknown
        providers or malformed model references (STD-001 boundary check).
        """
        account = Account(
            name=name,
            provider_ids=list(provider_ids or []),
            model_refs=list(model_refs or []),
        )
        self._validate_selection(account.provider_ids, account.model_refs)
        return self.config.add_account(account)

    def get_account(self, account_id: str) -> Account | None:
        return self.config.get_account(account_id)

    def list_accounts(self) -> list[Account]:
        return self.config.list_accounts()

    def set_selection(
        self,
        account_id: str,
        *,
        provider_ids: list[str] | None = None,
        model_refs: list[str] | None = None,
    ) -> Account:
        """Replace the account's provider/model selection (REQ-004).

        Only the given lists are replaced; ``None`` keeps the current
        value. The new selection is validated before it is stored.
        """
        account = self._require_account(account_id)
        new_provider_ids = account.provider_ids if provider_ids is None else list(provider_ids)
        new_model_refs = account.model_refs if model_refs is None else list(model_refs)
        self._validate_selection(new_provider_ids, new_model_refs)
        updated = account.model_copy(update={
            "provider_ids": new_provider_ids,
            "model_refs": new_model_refs,
        })
        # Update in place: the proxy keys bound to the account survive the
        # selection change (remove+add would cascade-delete them).
        return self.config.update_account(updated)

    def remove_account(self, account_id: str) -> bool:
        """Remove an account; its proxy key records cascade-delete."""
        return self.config.remove_account(account_id)

    # --- Proxy keys (REQ-003, REQ-004) -----------------------------------------

    def create_proxy_key(
        self,
        account_id: str,
        *,
        label: str = "",
        plaintext: str | None = None,
    ) -> str:
        """Create a proxy key for an account and return the plaintext ONCE.

        When ``plaintext`` is None a high-entropy key is generated with the
        ``secrets`` module. Only the SHA-256 hash is stored; the plaintext
        is returned to the caller exactly once (key delivery at creation)
        and never persisted, logged, or listed again (REQ-100, HARD-003).
        """
        self._require_account(account_id)
        key = plaintext.strip() if plaintext else generate_proxy_key()
        if not key:
            raise AccountError("proxy key must not be empty")
        try:
            self.config.add_proxy_key(key, account_id, label=label)
        except StorageError as exc:
            raise AccountError(str(exc)) from exc
        return key

    def authenticate(self, plaintext_key: str | None) -> AuthenticatedSession | None:
        """Resolve a plaintext proxy key to its account (REQ-003, REQ-004).

        Returns None for missing/unknown keys (constant-time hash compare
        in the store). The plaintext key is never logged (HARD-003).
        """
        if not plaintext_key:
            return None
        record = self.config.resolve_proxy_key(plaintext_key)
        if record is None:
            return None
        account = self.config.get_account(record.account_id)
        if account is None:  # pragma: no cover - cascade delete prevents this
            return None
        return AuthenticatedSession(account=account, key_record=record)

    def list_keys(self, account_id: str | None = None) -> list[ProxyKeyRecord]:
        """List key records (hash only - never the plaintext key)."""
        return self.config.list_proxy_keys(account_id)

    def revoke_key(self, key_id: str) -> bool:
        """Revoke a proxy key by its record id."""
        return self.config.remove_proxy_key(key_id)

    # --- Internals ---------------------------------------------------------------

    def _require_account(self, account_id: str) -> Account:
        account = self.config.get_account(account_id)
        if account is None:
            raise AccountError(f"account '{account_id}' does not exist")
        return account

    def _validate_selection(self, provider_ids: list[str], model_refs: list[str]) -> None:
        """Validate the selection against the registered providers (STD-001)."""
        for provider_id in provider_ids:
            if not provider_id.strip():
                raise AccountError("provider_id must not be empty")
            if self.config.get_provider(provider_id) is None:
                raise AccountError(f"provider '{provider_id}' is not registered")
        for model_ref in model_refs:
            provider_id, _, model_id = model_ref.strip().partition("/")
            if not provider_id or not model_id:
                raise AccountError(
                    f"model_ref '{model_ref}' must have the format <provider_id>/<model_id>"
                )
            if self.config.get_provider(provider_id) is None:
                raise AccountError(f"provider '{provider_id}' is not registered")
