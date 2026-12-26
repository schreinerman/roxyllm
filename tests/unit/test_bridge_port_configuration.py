from __future__ import annotations

import argparse

import pytest

import roxyllm.__main__ as serve_main


def _args(**overrides: object) -> argparse.Namespace:
    values: dict[str, object] = {
        "host": "127.0.0.1",
        "port": None,
        "web_host": "127.0.0.1",
        "web_port": None,
        "bridge_host": "127.0.0.1",
        "bridge_port": None,
        "allowed_hostnames": None,
        "allowed_ips": None,
    }
    values.update(overrides)
    return argparse.Namespace(**values)


def test_bridge_port_defaults_to_proxy_port() -> None:
    assert serve_main._resolve_bridge_port(_args(), 9000) == 9000


def test_bridge_port_comes_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLMPROXY_BRIDGE_PORT", "9002")

    assert serve_main._resolve_bridge_port(_args(port=9000), 9000) == 9002


def test_cli_bridge_port_overrides_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLMPROXY_BRIDGE_PORT", "9002")

    assert serve_main._resolve_bridge_port(_args(bridge_port=9003), 9000) == 9003


def test_invalid_bridge_port_environment_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLMPROXY_BRIDGE_PORT", "not-a-port")

    with pytest.raises(ValueError, match="LLMPROXY_BRIDGE_PORT"):
        serve_main._resolve_bridge_port(_args(), 9000)


def test_serve_defaults_bind_all_interfaces() -> None:
    args = serve_main.build_parser().parse_args(["serve"])

    assert args.host == "0.0.0.0"
    assert args.web_host == "0.0.0.0"
    assert args.bridge_host == "0.0.0.0"


def test_allowlists_default_to_allow_all(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLMPROXY_ALLOWED_HOSTNAMES", raising=False)
    monkeypatch.delenv("LLMPROXY_ALLOWED_IPS", raising=False)

    assert serve_main._resolve_network_allowlists(_args()) == ((), ())


def test_allowlists_come_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLMPROXY_ALLOWED_HOSTNAMES", "Example.COM, other.example")
    monkeypatch.setenv("LLMPROXY_ALLOWED_IPS", "192.0.2.10, 2001:db8::1")

    assert serve_main._resolve_network_allowlists(_args()) == (
        ("example.com", "other.example"),
        ("192.0.2.10", "2001:db8::1"),
    )


def test_cli_allowlists_override_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLMPROXY_ALLOWED_HOSTNAMES", "env.example")
    monkeypatch.setenv("LLMPROXY_ALLOWED_IPS", "192.0.2.10")
    args = _args(allowed_hostnames=["cli.example"], allowed_ips=["192.0.2.11"])

    assert serve_main._resolve_network_allowlists(args) == (
        ("cli.example",),
        ("192.0.2.11",),
    )


def test_invalid_allowlist_environment_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLMPROXY_ALLOWED_IPS", "192.0.2.999")

    with pytest.raises(ValueError, match="LLMPROXY_ALLOWED_IPS"):
        serve_main._resolve_network_allowlists(_args())


def test_equal_port_on_different_hosts_gets_distinct_listeners() -> None:
    groups = serve_main._group_listeners(
        (
            ("proxy", "127.0.0.1", 9000),
            ("web", "127.0.0.2", 9000),
            ("bridge", "127.0.0.1", 9001),
        )
    )

    assert [(host, port) for host, port, _flags in groups] == [
        ("127.0.0.1", 9000),
        ("127.0.0.2", 9000),
        ("127.0.0.1", 9001),
    ]
    assert groups[0][2] == {"proxy": True, "web": False, "bridge": False}
    assert groups[1][2] == {"proxy": False, "web": True, "bridge": False}
    assert groups[2][2] == {"proxy": False, "web": False, "bridge": True}
