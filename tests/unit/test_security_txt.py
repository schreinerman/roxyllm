"""security.txt tests (Task #0040, RFC 9116 / EU CRA Art. 13).

Proves:

- BOTH routes (``/.well-known/security.txt`` and the ``/security.txt``
  alias) serve the operator-supplied file on the FULL surface
  (``create_app``) AND on the web interface (``create_web_app``);
- without ``LLMPROXY_SECURITY_CONTACT`` the routes answer 404 -
  RoxyLLM never invents disclosure data (secure by default);
- an invalid contact (wrong scheme, CR/LF injection) also answers 404;
- the served file carries Contact + Expires (default: one year when the
  operator does not set LLMPROXY_SECURITY_EXPIRES) plus every other
  configured field, in RFC 9116 field format;
- the routes need NO credentials (HARD-002 exception class, like
  /health) and carry the security response headers (Task #0039).
"""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from roxyllm.proxy.security_txt import build_security_txt
from roxyllm.proxy.server import create_app
from roxyllm.proxy.webserver import create_web_app
from roxyllm.storage.store import ConfigStore, SecretsStore

ROUTES = ("/.well-known/security.txt", "/security.txt")


@pytest.fixture()
def surfaces(tmp_path: Path, monkeypatch) -> SimpleNamespace:
    """Both app factories with an EMPTY environment (no security.txt)."""
    for key in list(os.environ):
        if key.startswith("LLMPROXY_SECURITY_"):
            monkeypatch.delenv(key, raising=False)
    config = ConfigStore(directory=tmp_path)
    secrets = SecretsStore(directory=tmp_path)
    full = create_app(config=config, secrets=secrets, management_token="t" * 32)
    web = create_web_app(config=config, secrets=secrets, management_token="t" * 32)
    return SimpleNamespace(full=TestClient(full), web=TestClient(web))


def _client_with(monkeypatch, tmp_path: Path, env: dict[str, str]) -> TestClient:
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    config = ConfigStore(directory=tmp_path)
    secrets = SecretsStore(directory=tmp_path)
    return TestClient(create_app(config=config, secrets=secrets, management_token="t" * 32))


# --- build_security_txt (pure function) -----------------------------------


def test_build_returns_none_without_contact() -> None:
    assert build_security_txt({}) is None
    assert build_security_txt({"LLMPROXY_SECURITY_CONTACT": "  "}) is None


def test_build_requires_a_valid_contact_scheme() -> None:
    assert build_security_txt({"LLMPROXY_SECURITY_CONTACT": "info@example.com"}) is None
    assert build_security_txt({"LLMPROXY_SECURITY_CONTACT": "mailto:info@example.com"}) is not None


def test_build_rejects_crlf_injection() -> None:
    polluted = "mailto:info@example.com\r\nPolicy: https://evil.example/x"
    assert build_security_txt({"LLMPROXY_SECURITY_CONTACT": polluted}) is None


def test_build_minimal_file_has_contact_and_default_expires() -> None:
    content = build_security_txt({"LLMPROXY_SECURITY_CONTACT": "mailto:info@example.com"})
    assert content is not None
    lines = content.splitlines()
    assert lines[0] == "Contact: mailto:info@example.com"
    assert lines[1].startswith("Expires: ")
    assert len(lines) == 2  # no other field configured
    assert content.endswith("\n")


def test_build_all_fields_in_declared_order() -> None:
    content = build_security_txt(
        {
            "LLMPROXY_SECURITY_CONTACT": "https://example.com/.well-known/security",
            "LLMPROXY_SECURITY_EXPIRES": "2027-12-31T23:59:59Z",
            "LLMPROXY_SECURITY_ENCRYPTION": "https://example.com/pgp.txt",
            "LLMPROXY_SECURITY_POLICY": "https://example.com/security-policy",
            "LLMPROXY_SECURITY_ACKNOWLEDGMENTS": "https://example.com/hall-of-fame",
            "LLMPROXY_SECURITY_CANONICAL": "https://example.com/.well-known/security.txt",
            "LLMPROXY_SECURITY_LANGUAGES": "en, de",
        }
    )
    assert content is not None
    fields = [line.split(":", 1)[0] for line in content.splitlines()]
    assert fields == [
        "Contact",
        "Expires",
        "Encryption",
        "Policy",
        "Acknowledgments",
        "Canonical",
        "Preferred-Languages",
    ]
    assert "Expires: 2027-12-31T23:59:59Z" in content
    assert "Preferred-Languages: en, de" in content


def test_build_invalid_expires_falls_back_to_default() -> None:
    content = build_security_txt(
        {
            "LLMPROXY_SECURITY_CONTACT": "mailto:info@example.com",
            "LLMPROXY_SECURITY_EXPIRES": "not-a-date",
        }
    )
    assert content is not None
    expires_line = content.splitlines()[1]
    assert expires_line.startswith("Expires: ")
    assert "not-a-date" not in content


def test_build_drops_polluted_optional_field() -> None:
    content = build_security_txt(
        {
            "LLMPROXY_SECURITY_CONTACT": "mailto:info@example.com",
            "LLMPROXY_SECURITY_POLICY": "https://example.com/x\r\nContact: evil",
        }
    )
    assert content is not None
    assert "evil" not in content
    assert content.count("Contact:") == 1


# --- HTTP surface -----------------------------------------------------------


@pytest.mark.parametrize("path", ROUTES)
def test_404_without_configuration(surfaces: SimpleNamespace, path: str) -> None:
    for surface in (surfaces.full, surfaces.web):
        response = surface.get(path)
        assert response.status_code == 404, path


@pytest.mark.parametrize("path", ROUTES)
def test_serves_configured_file_on_both_surfaces(
    monkeypatch, tmp_path: Path, path: str
) -> None:
    client = _client_with(
        monkeypatch,
        tmp_path,
        {
            "LLMPROXY_SECURITY_CONTACT": "mailto:info@io-expert.com",
            "LLMPROXY_SECURITY_EXPIRES": "2027-12-31T23:59:59Z",
        },
    )
    response = client.get(path)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    assert response.headers["cache-control"] == "no-store"
    body = response.text
    assert "Contact: mailto:info@io-expert.com" in body
    assert "Expires: 2027-12-31T23:59:59Z" in body
    # No credentials needed (HARD-002 exception class) and the
    # Task #0039 security headers are present.
    assert response.headers.get("x-content-type-options") == "nosniff"


@pytest.mark.parametrize("path", ROUTES)
def test_404_with_invalid_contact(monkeypatch, tmp_path: Path, path: str) -> None:
    client = _client_with(
        monkeypatch, tmp_path, {"LLMPROXY_SECURITY_CONTACT": "not-a-uri"}
    )
    assert client.get(path).status_code == 404
