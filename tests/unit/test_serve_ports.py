"""Serve port resolution tests (Task #0035).

Proves the environment-file port assignment of ``roxyllm proxy serve``:

- ``LLMPROXY_PORT`` / ``LLMPROXY_WEB_PORT`` are read as the bind-port
  defaults (an environment file - docker ``--env-file``, compose
  ``environment:`` or a shell export - can assign different ports for
  webui and proxy without touching the command line);
- CLI flags (``--port`` / ``--web-port``) override the environment;
- empty/unset variables fall back to the built-in defaults (8000 / 80);
- invalid values are rejected with a clear error naming the variable
  (and never swallow the failure silently - STD-001).
"""

from __future__ import annotations

import argparse

import pytest

from roxyllm.__main__ import _env_port, _resolve_serve_ports


def _args(port=None, web_port=None) -> argparse.Namespace:
    return argparse.Namespace(
        host="127.0.0.1", port=port, web_host="0.0.0.0", web_port=web_port
    )


# --- _env_port ------------------------------------------------------------------


def test_env_port_unset_or_empty_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLMPROXY_PORT", raising=False)
    assert _env_port("LLMPROXY_PORT") is None
    monkeypatch.setenv("LLMPROXY_PORT", "  ")
    assert _env_port("LLMPROXY_PORT") is None


def test_env_port_reads_and_strips(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLMPROXY_WEB_PORT", " 8080 ")
    assert _env_port("LLMPROXY_WEB_PORT") == 8080


@pytest.mark.parametrize("raw", ["abc", "0", "-1", "65536", "80x"])
def test_env_port_rejects_invalid(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    monkeypatch.setenv("LLMPROXY_PORT", raw)
    with pytest.raises(ValueError, match="LLMPROXY_PORT"):
        _env_port("LLMPROXY_PORT")


# --- _resolve_serve_ports: precedence CLI > environment > default ----------------


def test_defaults_without_cli_and_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLMPROXY_PORT", raising=False)
    monkeypatch.delenv("LLMPROXY_WEB_PORT", raising=False)
    host, port, web_host, web_port = _resolve_serve_ports(_args())
    assert (host, port, web_host, web_port) == ("127.0.0.1", 8000, "0.0.0.0", 80)


def test_environment_assigns_ports(monkeypatch: pytest.MonkeyPatch) -> None:
    """The Task #0035 answer: different ports for webui and proxy come
    from the environment file alone."""
    monkeypatch.setenv("LLMPROXY_PORT", "9000")
    monkeypatch.setenv("LLMPROXY_WEB_PORT", "9001")
    host, port, web_host, web_port = _resolve_serve_ports(_args())
    assert (host, port, web_host, web_port) == ("127.0.0.1", 9000, "0.0.0.0", 9001)


def test_cli_flags_override_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLMPROXY_PORT", "9000")
    monkeypatch.setenv("LLMPROXY_WEB_PORT", "9001")
    _host, port, _web_host, web_port = _resolve_serve_ports(_args(port=7000, web_port=7001))
    assert (port, web_port) == (7000, 7001)


def test_equal_environment_ports_stay_shared(monkeypatch: pytest.MonkeyPatch) -> None:
    """Equal resolved ports are the shared-port mode signal - the
    resolution must not distort them."""
    monkeypatch.setenv("LLMPROXY_PORT", "8000")
    monkeypatch.setenv("LLMPROXY_WEB_PORT", "8000")
    _host, port, _web_host, web_port = _resolve_serve_ports(_args())
    assert port == web_port == 8000


def test_invalid_environment_fails_the_command(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLMPROXY_WEB_PORT", "not-a-port")
    with pytest.raises(ValueError, match="LLMPROXY_WEB_PORT"):
        _resolve_serve_ports(_args())
