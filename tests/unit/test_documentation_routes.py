"""Regression tests for disabling FastAPI's documentation surface (Task #0066)."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from roxyllm.proxy.server import create_app
from roxyllm.proxy.webserver import create_web_app
from roxyllm.storage.store import ConfigStore, SecretsStore

DOCUMENTATION_PATHS = ("/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc")


@pytest.mark.parametrize("factory", [create_app, create_web_app])
@pytest.mark.parametrize("path", DOCUMENTATION_PATHS)
def test_documentation_routes_are_disabled(factory, path: str, tmp_path: Path) -> None:
    """Both app factories must return 404 for every automatic docs route."""
    config = ConfigStore(directory=tmp_path)
    secrets = SecretsStore(directory=tmp_path)
    client = TestClient(factory(config=config, secrets=secrets))

    response = client.get(path, follow_redirects=False)

    assert response.status_code == 404
