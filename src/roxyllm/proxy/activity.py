"""Client activity tracking for the status page (Task #0020).

The proxy is stateless HTTP: clients do not hold persistent connections,
they authenticate per request with a proxy key (the "token endpoint").
This tracker records, per proxy key, WHICH clients used it and how often
- the status page (``GET /api/v1/status``, Task #0020) shows how many
clients are connected to the token endpoints.

Privacy and security design (HARD-003, REQ-100, STD-001):

- A client is identified by a SHA-256 fingerprint of its User-Agent and
  source address. Only COUNTS and ANONYMIZED machine ids (a truncated
  prefix of the fingerprint - Task #0038) ever leave the process; the
  raw fingerprint, the User-Agent and the source address are never
  exposed, logged, or returned.
- No key material is ever stored here: the tracker is keyed by the key
  ID (a record id), never by the key hash or the plaintext key.
- In-memory only, pruned to a recency window (default 300 s): a client
  counts as "active" while it is seen within the window. Task #0069 also
  records the RESOLVED model of forwarded chat requests so the status page
  can highlight models currently used by clients; only aggregate model
  counts and timestamps leave the process.

Thread safety: requests are served from multiple threads (the forwarding
runs in a thread pool), so every operation takes a lock.
"""

from __future__ import annotations

import hashlib
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

#: A client counts as active while it was seen within this many seconds.
ACTIVITY_WINDOW_SECONDS = 300.0

#: Length (hex characters) of the ANONYMIZED machine id exposed by the
#: status page (Task #0038) - a prefix of the one-way fingerprint.
MACHINE_ID_LENGTH = 8


@dataclass
class _ModelActivity:
    """In-memory activity of one resolved model on a token endpoint."""

    # fingerprint -> last seen (epoch seconds); pruned to the window.
    clients: dict[str, float] = field(default_factory=dict)
    last_seen: float = 0.0


@dataclass
class _KeyActivity:
    """In-memory activity of one proxy key token endpoint."""

    requests_total: int = 0
    last_seen: float = 0.0
    # fingerprint -> last seen (epoch seconds); pruned to the window.
    clients: dict[str, float] = field(default_factory=dict)
    # canonical model reference -> model activity (Task #0069).
    models: dict[str, _ModelActivity] = field(default_factory=dict)


class ClientActivityTracker:
    """Per-token client activity counters (Task #0020, in memory only)."""

    def __init__(self, window_seconds: float = ACTIVITY_WINDOW_SECONDS) -> None:
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._data: dict[str, _KeyActivity] = {}

    @staticmethod
    def _fingerprint(user_agent: str, client_host: str) -> str:
        """Privacy-safe client identity (never exposed, only counted)."""
        raw = f"{user_agent}|{client_host}".encode("utf-8")
        return hashlib.sha256(raw).hexdigest()[:16]

    def record(
        self,
        key_id: str,
        user_agent: str = "",
        client_host: str = "",
        now: float | None = None,
    ) -> None:
        """Record one authenticated request on a token endpoint.

        Called by the proxy surface after successful proxy key
        authentication. ``now`` is injectable for tests (epoch seconds).
        """
        moment = time.time() if now is None else now
        fingerprint = self._fingerprint(user_agent, client_host)
        with self._lock:
            activity = self._data.setdefault(key_id, _KeyActivity())
            activity.requests_total += 1
            activity.last_seen = moment
            activity.clients[fingerprint] = moment
            self._prune_locked(moment)

    def record_model(
        self,
        key_id: str,
        model_ref: str,
        user_agent: str = "",
        client_host: str = "",
        now: float | None = None,
    ) -> None:
        """Record one forwarded chat request for a resolved model (Task #0069).

        ``model_ref`` is the canonical ``<provider_id>/<model_id>`` reference,
        never the client's raw selector. No key material or raw client
        identity is stored here.
        """
        model_ref = model_ref.strip()
        if not model_ref:
            raise ValueError("model_ref must not be empty")
        moment = time.time() if now is None else now
        fingerprint = self._fingerprint(user_agent, client_host)
        with self._lock:
            activity = self._data.setdefault(key_id, _KeyActivity())
            model = activity.models.setdefault(model_ref, _ModelActivity())
            model.clients[fingerprint] = moment
            model.last_seen = moment
            self._prune_locked(moment)

    def _prune_locked(self, now: float) -> None:
        cutoff = now - self.window_seconds
        for activity in self._data.values():
            activity.clients = {
                fp: seen for fp, seen in activity.clients.items() if seen >= cutoff
            }
            for model in activity.models.values():
                model.clients = {
                    fp: seen
                    for fp, seen in model.clients.items()
                    if seen >= cutoff
                }

    def stats(self, key_id: str, now: float | None = None) -> dict:
        """Activity stats of one token endpoint (empty counters when unused).

        Returns ``clients_active`` (distinct clients within the window),
        ``requests_total`` and ``last_seen`` (aware UTC datetime or None).
        """
        moment = time.time() if now is None else now
        with self._lock:
            self._prune_locked(moment)
            activity = self._data.get(key_id)
            if activity is None:
                return {"clients_active": 0, "requests_total": 0, "last_seen": None}
            last_seen = (
                datetime.fromtimestamp(activity.last_seen, tz=timezone.utc)
                if activity.last_seen > 0
                else None
            )
            return {
                "clients_active": len(activity.clients),
                "requests_total": activity.requests_total,
                "last_seen": last_seen,
            }

    def machines(self, key_id: str, now: float | None = None) -> list[dict]:
        """Machines (distinct clients) seen on one token endpoint, newest first.

        Returns ``[{"machine_id": ..., "last_seen": ...}]`` for every
        client within the window (Task #0038). ``machine_id`` is a
        truncated prefix of the SHA-256 fingerprint - a one-way,
        anonymized label; the raw fingerprint, the User-Agent and the
        source address are never exposed (privacy design of Task
        #0020, extended by Task #0038).
        """
        moment = time.time() if now is None else now
        with self._lock:
            self._prune_locked(moment)
            activity = self._data.get(key_id)
            if activity is None:
                return []
            entries = [
                {
                    "machine_id": fingerprint[:MACHINE_ID_LENGTH],
                    "last_seen": datetime.fromtimestamp(seen, tz=timezone.utc),
                }
                for fingerprint, seen in activity.clients.items()
            ]
        entries.sort(key=lambda entry: entry["last_seen"], reverse=True)
        return entries

    def model_stats(self, key_id: str, now: float | None = None) -> dict:
        """Resolved-model activity for one token endpoint (Task #0069).

        Returns ``model_ref -> {"clients_active": int, "last_seen": datetime|None}``
        for every model seen on this token. Models outside the recency window
        keep their last-seen timestamp but have zero active clients. Only
        aggregate counts and timestamps leave the tracker.
        """
        moment = time.time() if now is None else now
        with self._lock:
            self._prune_locked(moment)
            activity = self._data.get(key_id)
            if activity is None:
                return {}
            return {
                ref: {
                    "clients_active": len(model.clients),
                    "last_seen": (
                        datetime.fromtimestamp(model.last_seen, tz=timezone.utc)
                        if model.last_seen > 0
                        else None
                    ),
                }
                for ref, model in activity.models.items()
            }

    def active_total(self, now: float | None = None) -> int:
        """Distinct active clients over all token endpoints (sum of counts).

        The same client using two different keys counts once per key -
        the status page shows the total number of client connections.
        """
        moment = time.time() if now is None else now
        with self._lock:
            self._prune_locked(moment)
            return sum(len(activity.clients) for activity in self._data.values())
