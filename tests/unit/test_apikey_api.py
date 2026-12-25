"""Self-service API key rotation and invalidation (Task #0071)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from roxyllm.accounts import AccountService
from roxyllm.proxy.server import create_app
from roxyllm.storage.store import ConfigStore, SecretsStore


@pytest.fixture()
def environment(tmp_path: Path) -> SimpleNamespace:
    config = ConfigStore(directory=tmp_path)
    secrets = SecretsStore(directory=tmp_path)
    accounts = AccountService(config)
    account = accounts.create_account("client")
    current_key = accounts.create_proxy_key(account.id, label="current")
    other_key = accounts.create_proxy_key(account.id, label="other")
    app = create_app(config=config, secrets=secrets, management_token="operator-token")
    return SimpleNamespace(
        client=TestClient(app),
        config=config,
        accounts=accounts,
        account=account,
        current_key=current_key,
        other_key=other_key,
        tmp_path=tmp_path,
    )


def _bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def test_rotate_returns_one_time_key_and_invalidates_only_current_key(
    environment: SimpleNamespace,
) -> None:
    response = environment.client.post(
        "/v1/apikey/rotate", headers=_bearer(environment.current_key)
    )

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    new_key = response.json()["api_key"]
    assert new_key != environment.current_key
    assert environment.client.get(
        "/v1/models", headers=_bearer(environment.current_key)
    ).status_code == 401
    assert environment.client.get(
        "/v1/models", headers=_bearer(new_key)
    ).status_code == 200
    assert environment.client.get(
        "/v1/models", headers=_bearer(environment.other_key)
    ).status_code == 200
    assert len(environment.accounts.list_keys(environment.account.id)) == 2
    assert new_key not in (environment.tmp_path / "config.json").read_text(
        encoding="utf-8"
    )


def test_rotate_rejects_missing_or_wrong_key(environment: SimpleNamespace) -> None:
    for headers in ({}, _bearer("wrong-key"), _bearer("operator-token")):
        response = environment.client.post("/v1/apikey/rotate", headers=headers)
        assert response.status_code == 401
        assert response.headers["www-authenticate"] == "Bearer"
    assert environment.client.get(
        "/v1/models", headers=_bearer(environment.current_key)
    ).status_code == 200


def test_invalidate_removes_only_current_key(environment: SimpleNamespace) -> None:
    response = environment.client.delete(
        "/v1/apikey", headers=_bearer(environment.current_key)
    )

    assert response.status_code == 204
    assert response.content == b""
    assert environment.client.get(
        "/v1/models", headers=_bearer(environment.current_key)
    ).status_code == 401
    assert environment.client.get(
        "/v1/models", headers=_bearer(environment.other_key)
    ).status_code == 200
    assert len(environment.accounts.list_keys(environment.account.id)) == 1


def test_invalidate_rejects_missing_or_wrong_key(environment: SimpleNamespace) -> None:
    for headers in ({}, _bearer("wrong-key"), _bearer("operator-token")):
        response = environment.client.delete("/v1/apikey", headers=headers)
        assert response.status_code == 401
        assert response.headers["www-authenticate"] == "Bearer"
    assert environment.client.get(
        "/v1/models", headers=_bearer(environment.current_key)
    ).status_code == 200
