"""Persistent storage for roxyllm (foundation for REQ-001..REQ-005).

Two stores share one data directory (``LLMPROXY_DATA_DIR`` environment
variable, default ``~/.llmproxy``):

- ``ConfigStore``  - ``config.json``: providers, models, accounts, proxy
  key hashes and bridge token hashes (Task #0015). No secret material.
- ``SecretsStore`` - ``secrets.json``: provider credentials and other secret
  values. On POSIX the directory is mode ``0o700`` and the file mode
  ``0o600`` (owner read/write only).

Design decisions (see ADR-0001 in project/governance/adr/):

- JSON files with atomic writes (temp file + ``os.replace``): KISS, no
  external database dependency, crash-safe updates.
- Proxy keys are stored only as SHA-256 hashes; lookups compare hashes in
  constant time (``hmac.compare_digest``).
- Secret values are write-only through this API: they are never logged and
  never included in error messages (REQ-100, HARD-003).
- Single-writer assumption: no file locking yet. Add locking if the proxy
  becomes multi-process (Task #0004).

Cross-platform: macOS, Linux, Windows WSL (MAInu Hard Rule #11). File
permission hardening applies on POSIX only; on Windows the ACLs of the
user profile protect the directory.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import tempfile
from pathlib import Path

from roxyllm.storage.models import (
    Account,
    BridgeTokenRecord,
    ModelInfo,
    Provider,
    ProxyKeyRecord,
)

CONFIG_FILE_NAME = "config.json"
SECRETS_FILE_NAME = "secrets.json"

_CONFIG_SECTIONS = ("providers", "models", "accounts", "proxy_keys", "bridge_tokens")


class StorageError(Exception):
    """Storage access error. Messages never contain secret values."""


def default_data_dir() -> Path:
    """Data directory from ``LLMPROXY_DATA_DIR``, else ``~/.llmproxy``."""
    env_value = os.environ.get("LLMPROXY_DATA_DIR", "").strip()
    if env_value:
        return Path(env_value).expanduser()
    return Path.home() / ".llmproxy"


def hash_proxy_key(plaintext_key: str) -> str:
    """SHA-256 hex digest of a secret value (proxy key, bridge token).

    The plaintext value is used for hashing only - it is never stored,
    logged, or included in error messages (REQ-100, HARD-003).
    """
    if not plaintext_key:
        raise StorageError("proxy key must not be empty")
    return hashlib.sha256(plaintext_key.encode("utf-8")).hexdigest()


def _ensure_private_dir(directory: Path) -> None:
    """Create the data directory and restrict it to the owner (POSIX)."""
    directory.mkdir(parents=True, exist_ok=True)
    if os.name == "posix":
        directory.chmod(0o700)


def _atomic_write_json(path: Path, payload: object) -> None:
    """Write JSON atomically: temp file in the same directory + os.replace.

    The file is created with owner-only permissions on POSIX. The payload
    is never part of error messages (it may contain secret values).
    """
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        if os.name == "posix":
            os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise StorageError(f"cannot write {path.name}") from None


class ConfigStore:
    """JSON-backed store for providers, models, accounts and proxy key hashes.

    All records are validated by the pydantic models on the way in and out,
    so the persistent file can only ever hold well-formed records (STD-001).
    """

    def __init__(self, directory: Path | str | None = None) -> None:
        self.directory = Path(directory) if directory is not None else default_data_dir()
        _ensure_private_dir(self.directory)
        self._path = self.directory / CONFIG_FILE_NAME
        self._data: dict[str, list[dict]] = self._load()
        self._loaded_snapshot = self._file_snapshot()

    def _file_snapshot(self) -> tuple[int, int] | None:
        """(mtime_ns, size) of config.json, or None when it does not exist.

        Change detector for ``refresh_if_changed`` (Task #0020): every
        write by THIS process goes through ``_save`` (which updates the
        snapshot), so a mismatch can only come from another process.
        """
        try:
            stat = self._path.stat()
        except OSError:
            return None
        return (stat.st_mtime_ns, stat.st_size)

    def refresh_if_changed(self) -> bool:
        """Reload config.json when another process changed it (Task #0020).

        The store caches at construction (single-writer assumption); the
        status page must however reflect configuration changes made by
        the CLI in ANOTHER process. Compares the file snapshot taken at
        the last load/save with the current one and reloads from disk on
        a mismatch. Returns True when the in-memory data was reloaded.
        """
        current = self._file_snapshot()
        if current == self._loaded_snapshot:
            return False
        self._data = self._load()
        self._loaded_snapshot = current
        return True

    def fingerprint(self) -> str:
        """SHA-256 hex digest of the current configuration (Task #0020).

        Change token for the status page: the value changes as soon as
        the configuration changes (after ``refresh_if_changed`` when the
        change came from another process); the Web UI re-renders its
        diagram when the fingerprint changes.
        """
        payload = json.dumps(self._data, sort_keys=True).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()

    def _load(self) -> dict[str, list[dict]]:
        if not self._path.exists():
            return {section: [] for section in _CONFIG_SECTIONS}
        try:
            with self._path.open("r", encoding="utf-8") as handle:
                raw = json.load(handle)
        except (json.JSONDecodeError, OSError) as exc:
            raise StorageError(f"cannot read {CONFIG_FILE_NAME}: {exc}") from exc
        if not isinstance(raw, dict):
            raise StorageError(f"{CONFIG_FILE_NAME} must contain a JSON object")
        return {section: list(raw.get(section, [])) for section in _CONFIG_SECTIONS}

    def _save(self) -> None:
        _atomic_write_json(self._path, self._data)
        # Keep the change-detector snapshot in sync with THIS process's
        # writes (Task #0020): only foreign writes may trigger a reload.
        self._loaded_snapshot = self._file_snapshot()

    # --- Providers (REQ-001) ------------------------------------------------

    def add_provider(self, provider: Provider) -> Provider:
        """Register a provider. Fails if the id already exists."""
        if self.get_provider(provider.id) is not None:
            raise StorageError(f"provider {provider.id} already exists")
        self._data["providers"].append(provider.model_dump(mode="json"))
        self._save()
        return provider

    def get_provider(self, provider_id: str) -> Provider | None:
        for record in self._data["providers"]:
            if record.get("id") == provider_id:
                return Provider.model_validate(record)
        return None

    def list_providers(self) -> list[Provider]:
        return [Provider.model_validate(record) for record in self._data["providers"]]

    def remove_provider(self, provider_id: str) -> bool:
        """Remove a provider and cascade-delete its models.

        The provider credential in the ``SecretsStore`` is NOT deleted here
        (the stores are independent); the registration API (Task #0003)
        must delete it explicitly.
        """
        before = len(self._data["providers"])
        self._data["providers"] = [
            record for record in self._data["providers"] if record.get("id") != provider_id
        ]
        self._data["models"] = [
            record for record in self._data["models"] if record.get("provider_id") != provider_id
        ]
        removed = len(self._data["providers"]) < before
        if removed:
            self._save()
        return removed

    def update_provider(self, provider: Provider) -> Provider:
        """Replace an existing provider record (same id), keeping its models.

        Fails with ``StorageError`` when the provider does not exist. Used
        by the bridge registration (Task #0015): a reconnecting bridge
        updates its provider's name/base URL WITHOUT losing the scanned
        models (remove+add would cascade-delete them, like accounts).
        """
        for index, record in enumerate(self._data["providers"]):
            if record.get("id") == provider.id:
                self._data["providers"][index] = provider.model_dump(mode="json")
                self._save()
                return provider
        raise StorageError(f"provider {provider.id} does not exist")

    # --- Models (REQ-002) ---------------------------------------------------

    def upsert_model(self, model: ModelInfo) -> ModelInfo:
        """Insert or replace a model, identified by (provider_id, model_id)."""
        self._data["models"] = [
            record
            for record in self._data["models"]
            if not (
                record.get("provider_id") == model.provider_id
                and record.get("model_id") == model.model_id
            )
        ]
        self._data["models"].append(model.model_dump(mode="json"))
        self._save()
        return model

    def list_models(self, provider_id: str | None = None) -> list[ModelInfo]:
        records = self._data["models"]
        if provider_id is not None:
            records = [record for record in records if record.get("provider_id") == provider_id]
        return [ModelInfo.model_validate(record) for record in records]

    def remove_model(self, provider_id: str, model_id: str) -> bool:
        before = len(self._data["models"])
        self._data["models"] = [
            record
            for record in self._data["models"]
            if not (
                record.get("provider_id") == provider_id and record.get("model_id") == model_id
            )
        ]
        removed = len(self._data["models"]) < before
        if removed:
            self._save()
        return removed

    # --- Accounts (REQ-004) -------------------------------------------------

    def add_account(self, account: Account) -> Account:
        if self.get_account(account.id) is not None:
            raise StorageError(f"account {account.id} already exists")
        self._data["accounts"].append(account.model_dump(mode="json"))
        self._save()
        return account

    def get_account(self, account_id: str) -> Account | None:
        for record in self._data["accounts"]:
            if record.get("id") == account_id:
                return Account.model_validate(record)
        return None

    def update_account(self, account: Account) -> Account:
        """Replace an existing account record (same id), keeping its keys.

        Fails with ``StorageError`` when the account does not exist. Used
        by the account selection update (Task #0004); unlike remove+add it
        does NOT cascade-delete the account's proxy key records.
        """
        for index, record in enumerate(self._data["accounts"]):
            if record.get("id") == account.id:
                self._data["accounts"][index] = account.model_dump(mode="json")
                self._save()
                return account
        raise StorageError(f"account {account.id} does not exist")

    def list_accounts(self) -> list[Account]:
        return [Account.model_validate(record) for record in self._data["accounts"]]

    def remove_account(self, account_id: str) -> bool:
        """Remove an account and cascade-delete its proxy key records."""
        before = len(self._data["accounts"])
        self._data["accounts"] = [
            record for record in self._data["accounts"] if record.get("id") != account_id
        ]
        self._data["proxy_keys"] = [
            record for record in self._data["proxy_keys"] if record.get("account_id") != account_id
        ]
        removed = len(self._data["accounts"]) < before
        if removed:
            self._save()
        return removed

    # --- Proxy keys (REQ-003, REQ-004; hashes only) --------------------------

    def add_proxy_key(
        self,
        plaintext_key: str,
        account_id: str,
        label: str = "",
        *,
        is_master: bool = False,
    ) -> ProxyKeyRecord:
        """Store a proxy key as a SHA-256 hash bound to an account.

        The plaintext key is hashed, never stored, logged, or returned.
        Fails if the account does not exist, the hash is already stored, or
        the account already has a master key (Task #0099, ADR-0011).
        """
        if self.get_account(account_id) is None:
            raise StorageError(f"account {account_id} does not exist")
        key_hash = hash_proxy_key(plaintext_key)
        if any(record.get("key_hash") == key_hash for record in self._data["proxy_keys"]):
            raise StorageError("this proxy key is already registered")
        if is_master and any(
            record.get("account_id") == account_id and record.get("is_master", False)
            for record in self._data["proxy_keys"]
        ):
            raise StorageError("account already has a master proxy key")
        record = ProxyKeyRecord(
            key_hash=key_hash, account_id=account_id, label=label, is_master=is_master
        )
        self._data["proxy_keys"].append(record.model_dump(mode="json"))
        self._save()
        return record

    def resolve_proxy_key(self, plaintext_key: str) -> ProxyKeyRecord | None:
        """Look up a proxy key by its plaintext value (constant-time hash compare).

        Returns the record or None. Used by the proxy authentication
        (Task #0004): the client key selects the account, the provider
        credentials are resolved server-side from the registration only
        (HARD-001).
        """
        try:
            key_hash = hash_proxy_key(plaintext_key)
        except StorageError:
            return None
        for record in self._data["proxy_keys"]:
            stored = str(record.get("key_hash", ""))
            if hmac.compare_digest(stored, key_hash):
                return ProxyKeyRecord.model_validate(record)
        return None

    def replace_proxy_key(self, key_id: str, plaintext_key: str) -> ProxyKeyRecord:
        """Replace the hash of one existing key, preserving its record metadata.

        Rotation is a single atomic store update: the old hash is not removed
        in a separate operation, and the account, label, key id and creation
        timestamp remain unchanged. Only the new SHA-256 hash is persisted.
        """
        target_index = next(
            (
                index
                for index, record in enumerate(self._data["proxy_keys"])
                if record.get("key_id") == key_id
            ),
            None,
        )
        if target_index is None:
            raise StorageError("proxy key does not exist")
        key_hash = hash_proxy_key(plaintext_key)
        if any(record.get("key_hash") == key_hash for record in self._data["proxy_keys"]):
            raise StorageError("this proxy key is already registered")
        record = ProxyKeyRecord.model_validate(self._data["proxy_keys"][target_index])
        updated = record.model_copy(update={"key_hash": key_hash})
        self._data["proxy_keys"][target_index] = updated.model_dump(mode="json")
        self._save()
        return updated

    def list_proxy_keys(self, account_id: str | None = None) -> list[ProxyKeyRecord]:
        records = self._data["proxy_keys"]
        if account_id is not None:
            records = [record for record in records if record.get("account_id") == account_id]
        return [ProxyKeyRecord.model_validate(record) for record in records]

    def remove_proxy_key(self, key_id: str) -> bool:
        before = len(self._data["proxy_keys"])
        self._data["proxy_keys"] = [
            record for record in self._data["proxy_keys"] if record.get("key_id") != key_id
        ]
        removed = len(self._data["proxy_keys"]) < before
        if removed:
            self._save()
        return removed

    # --- Bridge tokens (Task #0015; hashes only) ---------------------------------

    def add_bridge_token(self, plaintext_token: str, label: str = "") -> BridgeTokenRecord:
        """Store a bridge token as a SHA-256 hash.

        The plaintext token is hashed, never stored, logged, or returned.
        Fails if the hash is already stored (uuid4 collisions are
        impossible in practice; kept for boundary completeness).
        """
        token_hash = hash_proxy_key(plaintext_token)
        if any(record.get("token_hash") == token_hash for record in self._data["bridge_tokens"]):
            raise StorageError("this bridge token is already registered")
        record = BridgeTokenRecord(token_hash=token_hash, label=label)
        self._data["bridge_tokens"].append(record.model_dump(mode="json"))
        self._save()
        return record

    def replace_bridge_token(
        self, token_id: str, plaintext_token: str
    ) -> BridgeTokenRecord:
        """Replace one bridge token hash while preserving its record metadata.

        Rotation keeps the token id, label and creation timestamp unchanged so
        the bound provider id and all scanned models remain valid. Only the
        new SHA-256 hash is persisted; the plaintext is never stored.
        """
        target_index = next(
            (
                index
                for index, record in enumerate(self._data["bridge_tokens"])
                if record.get("token_id") == token_id
            ),
            None,
        )
        if target_index is None:
            raise StorageError("bridge token does not exist")
        token_hash = hash_proxy_key(plaintext_token)
        if any(record.get("token_hash") == token_hash for record in self._data["bridge_tokens"]):
            raise StorageError("this bridge token is already registered")
        record = BridgeTokenRecord.model_validate(self._data["bridge_tokens"][target_index])
        updated = record.model_copy(update={"token_hash": token_hash})
        previous = self._data["bridge_tokens"][target_index]
        self._data["bridge_tokens"][target_index] = updated.model_dump(mode="json")
        try:
            self._save()
        except StorageError:
            self._data["bridge_tokens"][target_index] = previous
            raise
        return updated

    def resolve_bridge_token(self, plaintext_token: str) -> BridgeTokenRecord | None:
        """Look up a bridge token by its plaintext value (constant-time compare).

        Returns the record or None. Used by the bridge WebSocket endpoint
        (Task #0015): the token authenticates the bridge connection, never
        a client or the operator.
        """
        try:
            token_hash = hash_proxy_key(plaintext_token)
        except StorageError:
            return None
        for record in self._data["bridge_tokens"]:
            stored = str(record.get("token_hash", ""))
            if hmac.compare_digest(stored, token_hash):
                return BridgeTokenRecord.model_validate(record)
        return None

    def get_bridge_token(self, token_id: str) -> BridgeTokenRecord | None:
        for record in self._data["bridge_tokens"]:
            if record.get("token_id") == token_id:
                return BridgeTokenRecord.model_validate(record)
        return None

    def list_bridge_tokens(self) -> list[BridgeTokenRecord]:
        return [BridgeTokenRecord.model_validate(record) for record in self._data["bridge_tokens"]]

    def remove_bridge_token(self, token_id: str) -> bool:
        before = len(self._data["bridge_tokens"])
        self._data["bridge_tokens"] = [
            record for record in self._data["bridge_tokens"] if record.get("token_id") != token_id
        ]
        removed = len(self._data["bridge_tokens"]) < before
        if removed:
            self._save()
        return removed


class SecretsStore:
    """Owner-read-only JSON store for secret values (provider credentials).

    Values are write-only through this API: ``set_credential`` stores a
    value for a provider id, ``get_credential`` returns it for the
    server-side upstream call only (REQ-003, HARD-001). Values are never
    logged and never included in error messages (REQ-100, HARD-003).
    """

    def __init__(self, directory: Path | str | None = None) -> None:
        self.directory = Path(directory) if directory is not None else default_data_dir()
        _ensure_private_dir(self.directory)
        self._path = self.directory / SECRETS_FILE_NAME
        self._data: dict[str, str] = self._load()

    def _load(self) -> dict[str, str]:
        if not self._path.exists():
            return {}
        try:
            with self._path.open("r", encoding="utf-8") as handle:
                raw = json.load(handle)
        except (json.JSONDecodeError, OSError) as exc:
            raise StorageError(f"cannot read {SECRETS_FILE_NAME}: {exc}") from exc
        if not isinstance(raw, dict) or not all(isinstance(k, str) and isinstance(v, str)
                                                for k, v in raw.items()):
            raise StorageError(f"{SECRETS_FILE_NAME} must contain a JSON object of strings")
        return dict(raw)

    def _save(self) -> None:
        _atomic_write_json(self._path, self._data)

    def set_credential(self, provider_id: str, value: str) -> None:
        """Store (or replace) the credential value for a provider id."""
        if not provider_id.strip():
            raise StorageError("provider_id must not be empty")
        self._data[provider_id] = value
        self._save()

    def get_credential(self, provider_id: str) -> str | None:
        """Return the stored credential value, or None if not registered."""
        return self._data.get(provider_id)

    def has_credential(self, provider_id: str) -> bool:
        return provider_id in self._data

    def delete_credential(self, provider_id: str) -> bool:
        if provider_id in self._data:
            del self._data[provider_id]
            self._save()
            return True
        return False

    def list_provider_ids(self) -> list[str]:
        return sorted(self._data)
