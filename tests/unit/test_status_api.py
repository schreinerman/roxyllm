"""Status page tests (Task #0020): GET /api/v1/status + auto-refresh.

Proves:

- the status snapshot is operator-authenticated (HARD-002) and carries
  NO key material - never a plaintext key, not even the hash, and no
  provider credential (HARD-003/REQ-100);
- the snapshot reflects the whole configuration (providers with model
  counts, models, accounts with their selections, proxy key tokens);
- the client activity of every token endpoint is counted: distinct
  clients (User-Agent + source address) within the activity window,
  requests total and last seen - invalid keys are never counted;
- the page auto-updates as soon as the config changes: the store reloads
  config.json when ANOTHER process wrote it (the CLI case), so the
  snapshot and its config_fingerprint change without a restart;
- the Web UI shell carries the status page (node diagram + client
  table) and polls the status endpoint.
"""

from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from roxyllm.proxy.activity import ClientActivityTracker
from roxyllm.proxy.server import create_app
from roxyllm.storage.models import Account
from roxyllm.storage.store import ConfigStore, SecretsStore

MANAGEMENT_TOKEN = "status-management-token-0123456789"
PROVIDER_CREDENTIAL = "super-secret-provider-credential"


def _operator() -> dict[str, str]:
    return {"Authorization": f"Bearer {MANAGEMENT_TOKEN}"}


def _stub_handler(request: httpx.Request) -> httpx.Response:
    """Ollama-style stub: one model."""
    if request.url.path == "/api/tags":
        return httpx.Response(200, json={"models": [{"name": "stub-model"}]})
    return httpx.Response(200, json={})


@pytest.fixture()
def environment(tmp_path: Path) -> SimpleNamespace:
    app = create_app(
        config=ConfigStore(directory=tmp_path),
        secrets=SecretsStore(directory=tmp_path),
        client_factory=lambda: httpx.Client(transport=httpx.MockTransport(_stub_handler)),
        management_token=MANAGEMENT_TOKEN,
    )
    return SimpleNamespace(client=TestClient(app), directory=tmp_path)


def _seed_configuration(client: TestClient) -> dict:
    """Provider + scan + account + selection + key; returns the ids/key."""
    headers = _operator()
    provider = client.post(
        "/api/v1/providers",
        headers=headers,
        json={
            "type": "ollama",
            "name": "Stub Provider",
            "base_url": "http://stub.example",
            "credential": PROVIDER_CREDENTIAL,
        },
    ).json()
    client.post(f"/api/v1/providers/{provider['id']}/models/scan", headers=headers)
    account = client.post(
        "/api/v1/accounts", headers=headers, json={"name": "team-a"}
    ).json()
    ref = f"{provider['id']}/stub-model"
    client.put(
        f"/api/v1/accounts/{account['id']}/selection",
        headers=headers,
        json={"provider_ids": [provider["id"]], "model_refs": [ref]},
    )
    key = client.post(
        "/api/v1/keys",
        headers=headers,
        json={"account_id": account["id"], "label": "laptop"},
    ).json()
    return {"provider": provider, "account": account, "key": key, "ref": ref}


# --- Authentication and secrecy (HARD-002, HARD-003) ------------------------------


def test_status_requires_the_management_token(environment) -> None:
    client = environment.client
    assert client.get("/api/v1/status").status_code == 401
    assert (
        client.get("/api/v1/status", headers={"Authorization": "Bearer wrong"}).status_code
        == 401
    )


def test_status_never_carries_key_material(environment) -> None:
    """HARD-003/REQ-100: no plaintext key, not even the hash, no credential."""
    client = environment.client
    seeded = _seed_configuration(client)
    api_key = seeded["key"]["api_key"]
    key_hash = hashlib.sha256(api_key.encode("utf-8")).hexdigest()
    response = client.get("/api/v1/status", headers=_operator())
    assert response.status_code == 200, response.text
    body = response.text
    assert api_key not in body
    assert key_hash not in body
    assert PROVIDER_CREDENTIAL not in body
    assert "key_hash" not in body
    token_entry = next(k for k in response.json()["keys"] if k["key_id"] == seeded["key"]["key_id"])
    assert set(token_entry) == {
        "key_id", "account_id", "label", "created_at",
        "clients_active", "requests_total", "last_seen", "machines", "pp", "tg",
    }


def test_status_locked_without_management_token(tmp_path: Path) -> None:
    import os

    app = create_app(
        config=ConfigStore(directory=tmp_path),
        secrets=SecretsStore(directory=tmp_path),
        management_token=None,
    )
    os.environ.pop("LLMPROXY_MANAGEMENT_TOKEN", None)
    assert TestClient(app).get("/api/v1/status").status_code == 401


# --- Snapshot content (the diagram nodes) ------------------------------------------


def test_status_reflects_the_whole_configuration(environment) -> None:
    client = environment.client
    seeded = _seed_configuration(client)
    snapshot = client.get("/api/v1/status", headers=_operator()).json()

    assert snapshot["providers"] == [
        {
            "id": seeded["provider"]["id"],
            "name": "Stub Provider",
            "type": "ollama",
            "credential_set": True,
            "model_count": 1,
            "pp": 0,
            "tg": 0,
        }
    ]
    assert [m["ref"] for m in snapshot["models"]] == [seeded["ref"]]
    account = snapshot["accounts"][0]
    assert account["id"] == seeded["account"]["id"]
    assert account["provider_ids"] == [seeded["provider"]["id"]]
    assert account["model_refs"] == [seeded["ref"]]
    token = snapshot["keys"][0]
    assert token["key_id"] == seeded["key"]["key_id"]
    assert token["label"] == "laptop"
    assert token["clients_active"] == 0
    assert token["requests_total"] == 0
    assert token["last_seen"] is None
    assert snapshot["clients"]["active_total"] == 0
    assert snapshot["clients"]["window_seconds"] > 0
    # The fingerprint is a SHA-256 hex digest and generated_at is present.
    assert len(snapshot["config_fingerprint"]) == 64
    datetime.fromisoformat(snapshot["generated_at"])


# --- Client activity on the token endpoints (Task #0020) ----------------------------


def test_status_counts_clients_per_token_endpoint(environment) -> None:
    client = environment.client
    seeded = _seed_configuration(client)
    api_key = seeded["key"]["api_key"]
    headers = {"Authorization": f"Bearer {api_key}"}

    def activity() -> dict:
        snapshot = client.get("/api/v1/status", headers=_operator()).json()
        return next(k for k in snapshot["keys"] if k["key_id"] == seeded["key"]["key_id"])

    # Client A: two model-list requests -> ONE distinct client, two requests.
    hdr_a = {**headers, "User-Agent": "client-a"}
    assert client.get("/v1/models", headers=hdr_a).status_code == 200
    assert client.get("/v1/models", headers=hdr_a).status_code == 200
    entry = activity()
    assert entry["clients_active"] == 1
    assert entry["requests_total"] == 2
    assert entry["last_seen"] is not None

    # Client B (different User-Agent) -> a second distinct client.
    hdr_b = {**headers, "User-Agent": "client-b"}
    assert client.get("/v1/models", headers=hdr_b).status_code == 200
    entry = activity()
    assert entry["clients_active"] == 2
    assert entry["requests_total"] == 3

    # The openconfig download counts too (same client A -> no new client).
    assert client.get(
        "/openconfig.json", headers={**headers, "User-Agent": "client-a"}
    ).status_code == 200
    entry = activity()
    assert entry["clients_active"] == 2
    assert entry["requests_total"] == 4

    # The management token never authenticates on the proxy surface and
    # is never counted as a client.
    assert client.get("/v1/models", headers=_operator()).status_code == 401
    snapshot = client.get("/api/v1/status", headers=_operator()).json()
    assert snapshot["clients"]["active_total"] == 2

    # Invalid keys are rejected and never counted.
    assert (
        client.get(
            "/v1/models",
            headers={"Authorization": "Bearer bogus", "User-Agent": "client-c"},
        ).status_code
        == 401
    )
    entry = activity()
    assert entry["clients_active"] == 2


# --- Models currently used by clients (Task #0069) ---------------------------------


def test_status_highlights_models_used_by_clients(environment) -> None:
    """A forwarded chat request marks its RESOLVED model as actively used."""
    client = environment.client
    seeded = _seed_configuration(client)
    api_key = seeded["key"]["api_key"]
    headers = {"Authorization": f"Bearer {api_key}"}

    def model_entry() -> dict:
        snapshot = client.get("/api/v1/status", headers=_operator()).json()
        return next(m for m in snapshot["models"] if m["ref"] == seeded["ref"])

    assert model_entry()["clients_active"] == 0
    assert model_entry()["last_seen"] is None

    # A bare model name resolves to the full reference before it is counted.
    assert client.post(
        "/v1/chat/completions",
        headers={**headers, "User-Agent": "model-client-a"},
        json={"model": "stub-model", "messages": []},
    ).status_code == 200
    entry = model_entry()
    assert entry["clients_active"] == 1
    assert entry["last_seen"] is not None

    # The same machine stays one client; a different machine adds one.
    assert client.post(
        "/v1/chat/completions",
        headers={**headers, "User-Agent": "model-client-a"},
        json={"model": seeded["ref"], "messages": []},
    ).status_code == 200
    assert client.post(
        "/v1/chat/completions",
        headers={**headers, "User-Agent": "model-client-b"},
        json={"model": seeded["ref"], "messages": []},
    ).status_code == 200
    assert model_entry()["clients_active"] == 2

    # Model usage never exposes the client identity or proxy key.
    body = client.get("/api/v1/status", headers=_operator()).text
    assert "model-client-a" not in body
    assert "model-client-b" not in body
    assert api_key not in body


def test_status_does_not_count_failed_model_resolution(environment) -> None:
    """An unknown model is rejected without creating a usage highlight."""
    client = environment.client
    seeded = _seed_configuration(client)
    response = client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {seeded['key']['api_key']}"},
        json={"model": "unknown-model", "messages": []},
    )
    assert response.status_code == 403
    snapshot = client.get("/api/v1/status", headers=_operator()).json()
    model = next(m for m in snapshot["models"] if m["ref"] == seeded["ref"])
    assert model["clients_active"] == 0
    assert model["last_seen"] is None


def test_activity_tracker_model_usage_prunes_clients() -> None:
    """Model activity uses the same recency window as token activity."""
    tracker = ClientActivityTracker(window_seconds=100.0)
    now = time.time()
    tracker.record_model(
        "k1", "provider/model", user_agent="ua-a", client_host="10.0.0.1", now=now
    )
    tracker.record_model(
        "k1", "provider/model", user_agent="ua-a", client_host="10.0.0.1", now=now + 1
    )
    tracker.record_model(
        "k1", "provider/model", user_agent="ua-b", client_host="10.0.0.2", now=now + 2
    )
    stats = tracker.model_stats("k1", now=now + 3)
    assert stats["provider/model"]["clients_active"] == 2
    assert stats["provider/model"]["last_seen"] is not None

    stale = tracker.model_stats("k1", now=now + 1000.0)
    assert stale["provider/model"]["clients_active"] == 0
    assert stale["provider/model"]["last_seen"] is not None
    assert tracker.model_stats("k-missing", now=now + 3) == {}


# --- Auto-update when the config changes (another process / CLI) -------------------


def test_status_refreshes_when_another_process_changed_the_config(
    environment,
) -> None:
    """The store reloads config.json on change: CLI edits appear at once."""
    client = environment.client
    seeded = _seed_configuration(client)
    before = client.get("/api/v1/status", headers=_operator()).json()
    assert len(before["providers"]) == 1

    # Another process (the CLI) appends a provider record to config.json.
    config_path = environment.directory / "config.json"
    raw = json.loads(config_path.read_text(encoding="utf-8"))
    raw["providers"].append(
        {
            "id": "external-provider",
            "type": "vllm",
            "name": "External Provider",
            "base_url": "http://external.example",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    config_path.write_text(json.dumps(raw, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    after = client.get("/api/v1/status", headers=_operator()).json()
    assert [p["id"] for p in after["providers"]] == [
        seeded["provider"]["id"],
        "external-provider",
    ]
    # The fingerprint changed -> the Web UI re-renders the diagram.
    assert after["config_fingerprint"] != before["config_fingerprint"]
    # The pre-existing records survived the reload.
    assert after["keys"][0]["key_id"] == seeded["key"]["key_id"]


def test_config_store_refresh_if_changed(tmp_path: Path) -> None:
    """Unit-level proof of the change detector (Task #0020)."""
    store = ConfigStore(directory=tmp_path)
    fingerprint_before = store.fingerprint()
    assert store.refresh_if_changed() is False  # nothing changed
    assert store.fingerprint() == fingerprint_before

    # A write by THIS store must not trigger a reload.
    account = store.add_account(Account(name="a"))
    store.add_proxy_key("k1", account_id=account.id)
    assert store.refresh_if_changed() is False

    # A foreign write (another process) is detected and reloaded.
    config_path = tmp_path / "config.json"
    raw = json.loads(config_path.read_text(encoding="utf-8"))
    raw["providers"].append(
        {
            "id": "foreign",
            "type": "ollama",
            "name": "Foreign",
            "base_url": "http://foreign.example",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    config_path.write_text(json.dumps(raw, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    assert store.refresh_if_changed() is True
    assert [p.id for p in store.list_providers()] == ["foreign"]
    assert store.fingerprint() != fingerprint_before
    # The reloaded state is stable now.
    assert store.refresh_if_changed() is False


# --- ClientActivityTracker unit tests ----------------------------------------------


def test_activity_tracker_counts_and_prunes() -> None:
    tracker = ClientActivityTracker(window_seconds=100.0)
    now = time.time()

    tracker.record("k1", user_agent="ua-a", client_host="10.0.0.1", now=now)
    tracker.record("k1", user_agent="ua-a", client_host="10.0.0.1", now=now + 1)
    tracker.record("k1", user_agent="ua-b", client_host="10.0.0.1", now=now + 2)
    tracker.record("k2", user_agent="ua-c", client_host="10.0.0.2", now=now + 3)

    stats = tracker.stats("k1", now=now + 4)
    assert stats["clients_active"] == 2  # ua-a and ua-b are distinct clients
    assert stats["requests_total"] == 3
    assert stats["last_seen"] is not None
    # Unknown keys report empty counters.
    assert tracker.stats("k-missing", now=now + 4) == {
        "clients_active": 0, "requests_total": 0, "last_seen": None,
    }
    assert tracker.active_total(now=now + 4) == 3  # k1: 2 clients + k2: 1

    # Outside the window the clients are pruned (counts drop, totals stay).
    stale = tracker.stats("k1", now=now + 1000.0)
    assert stale["clients_active"] == 0
    assert stale["requests_total"] == 3
    assert tracker.active_total(now=now + 1000.0) == 0


def test_activity_tracker_never_exposes_fingerprints() -> None:
    """Privacy: only COUNTS and anonymized machine ids leave the tracker."""
    tracker = ClientActivityTracker()
    tracker.record("k1", user_agent="ua-a", client_host="10.0.0.1", now=time.time())
    stats = tracker.stats("k1")
    assert set(stats) == {"clients_active", "requests_total", "last_seen"}


# --- Machines per token endpoint (Task #0038) --------------------------------------


def test_status_lists_the_machines_per_token_endpoint(environment) -> None:
    """Clicking a token shows which machines are connected (Task #0038).

    Each machine appears with an ANONYMIZED id (a truncated one-way
    hash) and its last seen time - never the User-Agent, the source
    address, or the full fingerprint.
    """
    client = environment.client
    seeded = _seed_configuration(client)
    headers = {"Authorization": f"Bearer {seeded['key']['api_key']}"}

    def token_entry() -> dict:
        snapshot = client.get("/api/v1/status", headers=_operator()).json()
        return next(k for k in snapshot["keys"] if k["key_id"] == seeded["key"]["key_id"])

    # No client yet -> empty machine list.
    assert token_entry()["machines"] == []

    # Two distinct machines connect (different User-Agent).
    assert client.get(
        "/v1/models", headers={**headers, "User-Agent": "machine-alpha"}
    ).status_code == 200
    assert client.get(
        "/v1/models", headers={**headers, "User-Agent": "machine-beta"}
    ).status_code == 200
    assert client.get(
        "/v1/models", headers={**headers, "User-Agent": "machine-alpha"}
    ).status_code == 200  # alpha again -> still ONE machine

    entry = token_entry()
    machines = entry["machines"]
    assert entry["clients_active"] == len(machines) == 2
    # Newest first: machine-alpha was seen last.
    assert machines[0]["last_seen"] >= machines[1]["last_seen"]
    for machine in machines:
        assert set(machine) == {"machine_id", "last_seen"}
        # Anonymized: 8 hex characters, a prefix of the fingerprint.
        assert len(machine["machine_id"]) == 8
        int(machine["machine_id"], 16)  # valid hex
    machine_ids = {m["machine_id"] for m in machines}
    assert len(machine_ids) == 2  # distinct machines, distinct ids
    # No raw identity leaks: no User-Agent strings, no full fingerprints.
    body = client.get("/api/v1/status", headers=_operator()).text
    for user_agent in ("machine-alpha", "machine-beta"):
        assert user_agent not in body
        raw = hashlib.sha256(f"{user_agent}|testclient".encode()).hexdigest()
        assert raw not in body  # the full fingerprint is never exposed
    assert seeded["key"]["api_key"] not in body


def test_activity_tracker_machines_prunes_and_orders() -> None:
    """machines(): newest first, pruned to the window (Task #0038)."""
    tracker = ClientActivityTracker(window_seconds=100.0)
    now = time.time()
    tracker.record("k1", user_agent="ua-a", client_host="10.0.0.1", now=now)
    tracker.record("k1", user_agent="ua-b", client_host="10.0.0.1", now=now + 50)

    machines = tracker.machines("k1", now=now + 60)
    assert len(machines) == 2
    assert machines[0]["last_seen"] >= machines[1]["last_seen"]
    assert len(machines[0]["machine_id"]) == 8
    # Unknown key -> empty list.
    assert tracker.machines("k-missing", now=now + 60) == []
    # Outside the window both machines are pruned.
    assert tracker.machines("k1", now=now + 1000.0) == []


# --- The Web UI shell carries the status page --------------------------------------


def test_webui_page_carries_the_status_page(environment) -> None:
    body = environment.client.get("/ui").text
    assert 'id="status-page"' in body
    assert "/api/v1/status" in body
    # The diagram is inline SVG built by the page itself (no external lib).
    assert 'id="graph"' in body
    assert "<script src=" not in body
    # Task #0038: clicking a token highlights its complete backward path
    # (token -> account -> providers -> reachable models) and the detail
    # panel lists the reachable models and the connected machines.
    assert "pathHighlight" in body
    assert "Reachable models" in body
    assert "Machines" in body
    assert "machines" in body


def test_webui_status_has_active_model_highlight(environment) -> None:
    """Task #0069: active models have a text table and a graph highlight."""
    body = environment.client.get("/ui").text
    assert 'id="active-model-table"' in body
    assert "renderActiveModels" in body
    assert "node.model.active" in body
    assert "Currently used by clients" in body


def test_webui_status_has_ux_accessibility_and_mobile_states(environment) -> None:
    """Task #0096: the status view has an operator summary and usable states."""
    body = environment.client.get("/ui").text
    assert 'id="status-summary"' in body
    assert 'id="status-error"' in body
    assert 'id="status-announcer"' in body
    assert 'id="graph-text-alternative"' in body
    assert 'id="graph-scroll-hint"' in body
    assert 'data-label="Active clients"' in body
    assert 'data-label="Clients connected"' in body
    assert 'role="button"' in body
    assert 'aria-pressed' in body
    assert 'addEventListener("keydown"' in body
