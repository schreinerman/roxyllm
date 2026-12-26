"""Persistent PP/TG token usage counters (Task #0087).

The store keeps one validated record per ``(key_id, provider_id, model_ref)``
in ``usage.json``. Records contain identifiers and aggregate counts only:
never plaintext proxy keys, key hashes, or provider credentials. Writes use
the same atomic JSON convention as the configuration and secret stores.

A store instance is shared by the proxy and Web UI listeners in one process.
The change detector also lets separately constructed app factories observe
writes made through another instance, while the normal CLI deployment uses
one shared instance (just like the client activity tracker).
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

from pydantic import ValidationError

from roxyllm.storage.models import TokenUsageRecord
from roxyllm.storage.store import (
    StorageError,
    _atomic_write_json,
    _ensure_private_dir,
    default_data_dir,
)

USAGE_FILE_NAME = "usage.json"


class TokenUsageStore:
    """Thread-safe JSON-backed persistent token usage store."""

    def __init__(self, directory: Path | str | None = None) -> None:
        self.directory = Path(directory) if directory is not None else default_data_dir()
        _ensure_private_dir(self.directory)
        self._path = self.directory / USAGE_FILE_NAME
        self._lock = threading.Lock()
        self._data = self._load()
        self._loaded_snapshot = self._file_snapshot()

    def _file_snapshot(self) -> tuple[int, int] | None:
        try:
            stat = self._path.stat()
        except OSError:
            return None
        return (stat.st_mtime_ns, stat.st_size)

    def _load(self) -> list[TokenUsageRecord]:
        if not self._path.exists():
            return []
        try:
            with self._path.open("r", encoding="utf-8") as handle:
                raw = json.load(handle)
        except (json.JSONDecodeError, OSError) as exc:
            raise StorageError(f"cannot read {USAGE_FILE_NAME}: {exc}") from exc
        if not isinstance(raw, dict) or not isinstance(raw.get("records", []), list):
            raise StorageError(f"{USAGE_FILE_NAME} must contain an object with a records list")
        records: list[TokenUsageRecord] = []
        identities: set[tuple[str, str, str]] = set()
        for item in raw.get("records", []):
            try:
                record = TokenUsageRecord.model_validate(item)
            except ValidationError as exc:
                raise StorageError(f"{USAGE_FILE_NAME} contains an invalid usage record") from exc
            identity = (record.key_id, record.provider_id, record.model_ref)
            if identity in identities:
                raise StorageError(f"{USAGE_FILE_NAME} contains duplicate usage records")
            identities.add(identity)
            records.append(record)
        return records

    def _refresh_locked(self) -> None:
        """Reload foreign writes before reading or changing the counters."""
        current = self._file_snapshot()
        if current == self._loaded_snapshot:
            return
        self._data = self._load()
        self._loaded_snapshot = current

    def _save_locked(self) -> None:
        payload = {
            "records": [record.model_dump(mode="json") for record in self._data]
        }
        _atomic_write_json(self._path, payload)
        self._loaded_snapshot = self._file_snapshot()

    def list_records(self) -> list[TokenUsageRecord]:
        """Return a consistent copy of all persistent usage records."""
        with self._lock:
            self._refresh_locked()
            return [record.model_copy(deep=True) for record in self._data]

    def record(
        self,
        *,
        key_id: str,
        provider_id: str,
        model_ref: str,
        pp: int,
        tg: int,
    ) -> TokenUsageRecord:
        """Add one valid provider usage report and persist the new totals."""
        # Constructing the model at this boundary rejects booleans, strings,
        # negative values, and inconsistent model references before storage.
        incoming = TokenUsageRecord(
            key_id=key_id,
            provider_id=provider_id,
            model_ref=model_ref,
            pp=pp,
            tg=tg,
        )
        with self._lock:
            self._refresh_locked()
            identity = (incoming.key_id, incoming.provider_id, incoming.model_ref)
            updated: list[TokenUsageRecord] = []
            found = False
            for existing in self._data:
                existing_identity = (
                    existing.key_id,
                    existing.provider_id,
                    existing.model_ref,
                )
                if existing_identity != identity:
                    updated.append(existing)
                    continue
                found = True
                updated.append(
                    TokenUsageRecord(
                        key_id=existing.key_id,
                        provider_id=existing.provider_id,
                        model_ref=existing.model_ref,
                        pp=existing.pp + incoming.pp,
                        tg=existing.tg + incoming.tg,
                    )
                )
            if not found:
                updated.append(incoming)
            previous = self._data
            self._data = updated
            try:
                self._save_locked()
            except BaseException:
                self._data = previous
                raise
            return incoming if not found else next(
                record
                for record in self._data
                if (record.key_id, record.provider_id, record.model_ref) == identity
            )

    def totals(
        self,
        *,
        key_id: str | None = None,
        provider_id: str | None = None,
        model_ref: str | None = None,
    ) -> tuple[int, int]:
        """Sum PP/TG over records matching all supplied scopes."""
        with self._lock:
            self._refresh_locked()
            selected = [
                record
                for record in self._data
                if (key_id is None or record.key_id == key_id)
                and (provider_id is None or record.provider_id == provider_id)
                and (model_ref is None or record.model_ref == model_ref)
            ]
            return (
                sum(record.pp for record in selected),
                sum(record.tg for record in selected),
            )

    def reset_model(self, model_ref: str) -> bool:
        """Reset one canonical model reference across all token endpoints."""
        with self._lock:
            self._refresh_locked()
            remaining = [record for record in self._data if record.model_ref != model_ref]
            if len(remaining) == len(self._data):
                return False
            previous = self._data
            self._data = remaining
            try:
                self._save_locked()
            except BaseException:
                self._data = previous
                raise
            return True

    def reset_provider(self, provider_id: str) -> bool:
        """Reset every model and token-endpoint counter of one provider."""
        with self._lock:
            self._refresh_locked()
            remaining = [
                record for record in self._data if record.provider_id != provider_id
            ]
            if len(remaining) == len(self._data):
                return False
            previous = self._data
            self._data = remaining
            try:
                self._save_locked()
            except BaseException:
                self._data = previous
                raise
            return True
