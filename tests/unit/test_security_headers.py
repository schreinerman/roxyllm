"""Security response headers tests (Task #0039, BeST security.md §8).

Proves:

- EVERY response of both app factories (``create_app`` full/proxy
  surface and ``create_web_app`` web interface) carries the security
  headers: Content-Security-Policy, X-Content-Type-Options,
  X-Frame-Options, Referrer-Policy, Permissions-Policy and
  Strict-Transport-Security;
- the headers are present on unauthenticated responses (``/health``,
  the Web UI shell) AND on authenticated 401 challenges - no surface
  misses them;
- the CSP blocks framing (``frame-ancestors 'none'``) and allows only
  same-origin connections (``connect-src 'self'``) plus the inline
  script/style of the self-contained UI page.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from roxyllm.proxy.bridge_server import create_bridge_app
from roxyllm.proxy.security_headers import SECURITY_HEADERS
from roxyllm.proxy.server import create_app
from roxyllm.proxy.webserver import create_web_app
from roxyllm.storage.store import ConfigStore, SecretsStore


@pytest.fixture()
def environment(tmp_path: Path) -> SimpleNamespace:
    config = ConfigStore(directory=tmp_path)
    secrets = SecretsStore(directory=tmp_path)
    full = create_app(config=config, secrets=secrets, management_token="t" * 32)
    web = create_web_app(config=config, secrets=secrets, management_token="t" * 32)
    return SimpleNamespace(
        full=TestClient(full),
        web=TestClient(web),
    )


EXPECTED_HEADERS = {
    "content-security-policy",
    "x-content-type-options",
    "x-frame-options",
    "referrer-policy",
    "permissions-policy",
    "strict-transport-security",
}


def _assert_security_headers(response: httpx.Response) -> None:
    lower = {key.lower(): value for key, value in response.headers.items()}
    missing = EXPECTED_HEADERS - lower.keys()
    assert not missing, f"missing security headers: {sorted(missing)}"
    for name, value in SECURITY_HEADERS.items():
        assert lower[name.lower()] == value


@pytest.mark.parametrize(
    ("client_name", "path"),
    [
        ("full", "/health"),
        ("full", "/webui"),
        ("full", "/"),  # 307 forward in shared-port mode
        ("full", "/v1/models"),  # 401 challenge
        ("full", "/api/v1/providers"),  # 401 management challenge
        ("web", "/health"),
        ("web", "/"),
        ("web", "/ui"),
        ("web", "/api/v1/providers"),
        ("web", "/openconfig.json"),
    ],
)
def test_security_headers_on_every_surface(environment, client_name: str, path: str):
    client: TestClient = getattr(environment, client_name)
    response = client.get(path, follow_redirects=False)
    _assert_security_headers(response)


def test_csp_values(environment):
    response = environment.full.get("/health")
    csp = response.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in csp
    assert "connect-src 'self'" in csp
    assert "default-src 'none'" in csp


def test_headers_on_proxy_401_with_www_authenticate(environment):
    response = environment.full.get("/v1/models")
    assert response.status_code == 401
    assert response.headers.get("www-authenticate") == "Bearer"
    _assert_security_headers(response)


@pytest.mark.parametrize("factory", [create_app, create_web_app, create_bridge_app])
def test_security_headers_on_allowlist_rejection(tmp_path: Path, factory) -> None:
    app = factory(
        config=ConfigStore(directory=tmp_path),
        secrets=SecretsStore(directory=tmp_path),
        allowed_hostnames=("allowed.example",),
    )

    response = TestClient(app).get("/health", headers={"host": "other.example"})

    assert response.status_code == 403
    _assert_security_headers(response)
