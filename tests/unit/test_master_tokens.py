"""Task #0099 account master-token registration regression tests."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from roxyllm import cli as roxyllm_cli
from roxyllm.accounts import AccountError, AccountService
from roxyllm.proxy.bridge_server import create_bridge_app
from roxyllm.proxy.server import create_app
from roxyllm.proxy.webserver import create_web_app
from roxyllm.storage.models import Account, ProxyKeyRecord
from roxyllm.storage.store import ConfigStore, SecretsStore, StorageError


def _bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def test_proxy_key_master_flag_is_backward_compatible() -> None:
    record = ProxyKeyRecord(key_hash="a" * 64, account_id="account-a")
    assert record.is_master is False
    assert ProxyKeyRecord(key_hash="a" * 64, account_id="account-a", is_master=True).is_master

    legacy = record.model_dump(mode="json")
    del legacy["is_master"]
    assert ProxyKeyRecord.model_validate(legacy).is_master is False


def test_store_enforces_one_master_per_account_and_preserves_hash_only_storage(
    tmp_path: Path,
) -> None:
    config = ConfigStore(directory=tmp_path)
    account_a = config.add_account(Account(name="a"))
    account_b = config.add_account(Account(name="b"))

    master = config.add_proxy_key("master-a-secret", account_a.id, is_master=True)
    assert master.is_master is True
    assert config.resolve_proxy_key("master-a-secret").is_master is True
    assert ConfigStore(directory=tmp_path).list_proxy_keys(account_a.id)[0].is_master is True

    with pytest.raises(StorageError, match="master"):
        config.add_proxy_key("second-master-a-secret", account_a.id, is_master=True)

    config.add_proxy_key("master-b-secret", account_b.id, is_master=True)
    ordinary = config.add_proxy_key("ordinary-a-secret", account_a.id)
    assert ordinary.is_master is False
    assert "master-a-secret" not in (tmp_path / "config.json").read_text(encoding="utf-8")


def test_service_master_rotation_preserves_metadata_and_registration_role(
    tmp_path: Path,
) -> None:
    config = ConfigStore(directory=tmp_path)
    service = AccountService(config)
    account = service.create_account("team-a")
    master = service.create_proxy_key(account.id, label="master", is_master=True)
    session = service.authenticate(master)
    assert session is not None
    assert session.key_record.is_master is True

    with pytest.raises(AccountError, match="master"):
        service.create_proxy_key(account.id, is_master=True)

    ordinary = service.create_proxy_key(account.id, label="ordinary")
    assert service.authenticate(ordinary).key_record.is_master is False

    rotated = service.rotate_key(session.key_record.key_id)
    rotated_session = service.authenticate(rotated)
    assert rotated_session is not None
    assert rotated_session.key_record.is_master is True
    assert rotated_session.key_record.key_id == session.key_record.key_id
    assert rotated_session.key_record.account_id == account.id
    assert rotated_session.key_record.label == "master"
    assert rotated_session.key_record.created_at == session.key_record.created_at


@pytest.fixture()
def environment(tmp_path: Path) -> SimpleNamespace:
    config = ConfigStore(directory=tmp_path)
    secrets = SecretsStore(directory=tmp_path)
    accounts = AccountService(config)
    account_a = accounts.create_account("a")
    account_b = accounts.create_account("b")
    master_a = accounts.create_proxy_key(account_a.id, label="master-a", is_master=True)
    master_b = accounts.create_proxy_key(account_b.id, label="master-b", is_master=True)
    ordinary_a = accounts.create_proxy_key(account_a.id, label="ordinary-a")
    app = create_app(config=config, secrets=secrets, management_token="operator-token")
    return SimpleNamespace(
        client=TestClient(app),
        config=config,
        secrets=secrets,
        accounts=accounts,
        account_a=account_a,
        account_b=account_b,
        master_a=master_a,
        master_b=master_b,
        ordinary_a=ordinary_a,
        tmp_path=tmp_path,
    )


def test_master_registers_an_ordinary_key_for_its_own_account(
    environment: SimpleNamespace,
) -> None:
    response = environment.client.post(
        "/v1/keys", headers=_bearer(environment.master_a), json={"label": "delegated"}
    )

    assert response.status_code == 201
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["account_id"] == environment.account_a.id
    assert body["label"] == "delegated"
    assert body["is_master"] is False
    assert body["api_key"]
    assert "key_hash" not in body

    new_key = body["api_key"]
    assert environment.client.get("/v1/models", headers=_bearer(new_key)).status_code == 200
    assert environment.client.post("/v1/keys", headers=_bearer(new_key), json={}).status_code == 403
    assert new_key not in (environment.tmp_path / "config.json").read_text(encoding="utf-8")
    assert len(environment.accounts.list_keys(environment.account_a.id)) == 3


def test_registration_rejects_account_and_privilege_overrides(
    environment: SimpleNamespace,
) -> None:
    before = len(environment.accounts.list_keys())
    for payload in (
        {"account_id": environment.account_b.id},
        {"is_master": True},
        {"key": "caller-supplied-key"},
    ):
        response = environment.client.post(
            "/v1/keys", headers=_bearer(environment.master_a), json=payload
        )
        assert response.status_code == 422
    assert len(environment.accounts.list_keys()) == before


def test_registration_authentication_and_management_boundary(
    environment: SimpleNamespace,
) -> None:
    for headers in ({}, _bearer("wrong-key"), _bearer("operator-token")):
        response = environment.client.post("/v1/keys", headers=headers, json={})
        assert response.status_code == 401
        assert response.headers["www-authenticate"] == "Bearer"

    for payload in ({}, {"account_id": environment.account_b.id}):
        response = environment.client.post(
            "/v1/keys", headers=_bearer(environment.ordinary_a), json=payload
        )
        assert response.status_code == 403

    management = environment.client.get(
        "/api/v1/keys", headers=_bearer(environment.master_a)
    )
    assert management.status_code == 401
    assert management.headers["www-authenticate"] == "Bearer"


def test_master_rotation_preserves_registration_capability(
    environment: SimpleNamespace,
) -> None:
    rotated = environment.client.post(
        "/v1/apikey/rotate", headers=_bearer(environment.master_a)
    )
    assert rotated.status_code == 200
    new_master = rotated.json()["api_key"]

    assert environment.client.post(
        "/v1/keys", headers=_bearer(environment.master_a), json={}
    ).status_code == 401
    response = environment.client.post("/v1/keys", headers=_bearer(new_master), json={})
    assert response.status_code == 201
    record = environment.accounts.list_keys(environment.account_a.id)[0]
    assert record.is_master is True


def test_master_does_not_gain_key_listing_or_revocation(environment: SimpleNamespace) -> None:
    assert environment.client.get(
        "/v1/keys", headers=_bearer(environment.master_a)
    ).status_code == 405
    master_record = environment.accounts.list_keys(environment.account_a.id)[0]
    assert environment.client.delete(
        f"/v1/keys/{master_record.key_id}", headers=_bearer(environment.master_a)
    ).status_code in {404, 405}


def test_operator_provisions_master_and_rejects_a_second_master(tmp_path: Path) -> None:
    config = ConfigStore(directory=tmp_path)
    secrets = SecretsStore(directory=tmp_path)
    accounts = AccountService(config)
    account_a = accounts.create_account("a")
    account_b = accounts.create_account("b")
    client = TestClient(
        create_app(config=config, secrets=secrets, management_token="operator-token")
    )
    operator = _bearer("operator-token")

    created = client.post(
        "/api/v1/keys",
        headers=operator,
        json={"account_id": account_a.id, "label": "master", "is_master": True},
    )
    assert created.status_code == 201
    assert created.json()["is_master"] is True
    master = created.json()["api_key"]

    duplicate = client.post(
        "/api/v1/keys",
        headers=operator,
        json={"account_id": account_a.id, "is_master": True},
    )
    assert duplicate.status_code == 409

    other = client.post(
        "/api/v1/keys",
        headers=operator,
        json={"account_id": account_b.id, "is_master": True},
    )
    assert other.status_code == 201

    listing = client.get("/api/v1/keys", headers=operator)
    assert listing.status_code == 200
    assert [entry["is_master"] for entry in listing.json()].count(True) == 2
    assert master not in listing.text
    assert "key_hash" not in listing.text
    assert client.get("/api/v1/providers", headers=_bearer(master)).status_code == 401


def test_cli_provisions_and_lists_master_without_key_material(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    data_dir = tmp_path / "data"
    monkeypatch.setenv("LLMPROXY_DATA_DIR", str(data_dir))
    config = ConfigStore(directory=data_dir)
    account = config.add_account(Account(name="team-a"))

    assert roxyllm_cli.main(["proxy", "key", "add", account.id, "--master"]) == 0
    output = capsys.readouterr().out
    plaintext = output.strip().splitlines()[-1]
    record = ConfigStore(directory=data_dir).list_proxy_keys(account.id)[0]
    assert record.is_master is True
    assert plaintext not in (data_dir / "config.json").read_text(encoding="utf-8")

    assert roxyllm_cli.main(["proxy", "key", "list", "--account", account.id]) == 0
    listing = capsys.readouterr().out
    assert "master=true" in listing
    assert plaintext not in listing
    assert record.key_hash not in listing
    assert json.loads((data_dir / "config.json").read_text(encoding="utf-8"))["proxy_keys"]


def test_credential_values_cannot_cross_management_and_proxy_surfaces(tmp_path: Path) -> None:
    config = ConfigStore(directory=tmp_path)
    secrets = SecretsStore(directory=tmp_path)
    accounts = AccountService(config)
    account = accounts.create_account("team-a")
    shared = accounts.create_proxy_key(
        account.id, plaintext="shared-credential", is_master=True
    )
    headers = _bearer(shared)
    proxy = TestClient(
        create_app(config=config, secrets=secrets, management_token=shared)
    )
    web = TestClient(
        create_web_app(config=config, secrets=secrets, management_token=shared)
    )

    assert proxy.get("/api/v1/providers", headers=headers).status_code == 401
    assert proxy.get("/v1/models", headers=headers).status_code == 401
    assert web.get("/api/v1/providers", headers=headers).status_code == 401
    assert web.get("/openconfig.json", headers=headers).status_code == 401


def test_registration_route_is_only_on_the_proxy_surface(tmp_path: Path) -> None:
    config = ConfigStore(directory=tmp_path)
    secrets = SecretsStore(directory=tmp_path)
    proxy = TestClient(
        create_app(config=config, secrets=secrets, management=False, webui=False, bridge=False)
    )
    web = TestClient(create_web_app(config=config, secrets=secrets))
    bridge = TestClient(create_bridge_app(config=config, secrets=secrets))

    assert proxy.post("/v1/keys", json={}).status_code == 401
    assert web.post("/v1/keys", json={}).status_code == 404
    assert bridge.post("/v1/keys", json={}).status_code == 404
