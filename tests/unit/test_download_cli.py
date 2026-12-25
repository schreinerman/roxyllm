"""Tests for downloading and installing an opencode config (Task #0070)."""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

import httpx
import pytest

from roxyllm import cli as roxyllm_cli
from roxyllm.download_cli import (
    DownloadError,
    default_openconfig_path,
    fetch_openconfig,
    write_openconfig,
)

PROXY_KEY = "proxy-key-that-must-not-leak-0070"
DOCUMENT = {
    "$schema": "https://opencode.ai/config.json",
    "provider": {},
    "providers": {},
}


def test_fetch_openconfig_uses_bearer_authentication() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=DOCUMENT)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        document = fetch_openconfig("http://proxy.example/", PROXY_KEY, client=client)

    assert document == DOCUMENT
    assert len(requests) == 1
    assert str(requests[0].url) == "http://proxy.example/openconfig.json"
    assert requests[0].headers["authorization"] == f"Bearer {PROXY_KEY}"


def test_fetch_openconfig_http_error_does_not_leak_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text=f"bad key: {PROXY_KEY}")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(DownloadError) as exc_info:
            fetch_openconfig("http://proxy.example", PROXY_KEY, client=client)

    assert "401" in str(exc_info.value)
    assert PROXY_KEY not in str(exc_info.value)


def test_default_openconfig_path_honours_xdg_config_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    assert default_openconfig_path() == tmp_path / "config" / "opencode" / "opencode.json"


def test_write_openconfig_backs_up_and_replaces_existing_file(tmp_path: Path) -> None:
    target = tmp_path / "opencode.json"
    target.write_text('{"old": true}\n', encoding="utf-8")

    backup, written = write_openconfig(
        target, DOCUMENT, now=datetime(2026, 12, 25, 12, 0, 0)
    )

    assert written == target
    assert backup is not None
    assert backup.name.startswith("opencode.json-roxyllm-backup-2026-12-25")
    assert backup.read_text(encoding="utf-8") == '{"old": true}\n'
    assert json.loads(target.read_text(encoding="utf-8")) == DOCUMENT
    if os.name == "posix":
        assert target.stat().st_mode & 0o777 == 0o600
        assert backup.stat().st_mode & 0o777 == 0o600


def test_write_openconfig_without_existing_file_has_no_backup(tmp_path: Path) -> None:
    target = tmp_path / "nested" / "opencode.json"
    backup, written = write_openconfig(target, DOCUMENT)
    assert backup is None
    assert written == target
    assert json.loads(target.read_text(encoding="utf-8")) == DOCUMENT


def test_cli_downloads_to_requested_file_with_env_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    from roxyllm import download_cli

    monkeypatch.setenv("ROXYLLM_TEST_PROXY_KEY", PROXY_KEY)
    target = tmp_path / "client" / "opencode.json"
    target.parent.mkdir()
    target.write_text('{"old": true}\n', encoding="utf-8")
    seen: list[tuple[str, str]] = []

    def fake_fetch(base_url: str, api_key: str) -> dict:
        seen.append((base_url, api_key))
        return DOCUMENT

    monkeypatch.setattr(download_cli, "fetch_openconfig", fake_fetch)
    result = roxyllm_cli.main(
        [
            "download",
            "opencode-config",
            "--url",
            "http://proxy.example",
            "--key-env",
            "ROXYLLM_TEST_PROXY_KEY",
            "-f",
            str(target),
        ]
    )

    assert result == 0
    assert seen == [("http://proxy.example", PROXY_KEY)]
    assert json.loads(target.read_text(encoding="utf-8")) == DOCUMENT
    assert list(target.parent.glob("opencode.json-roxyllm-backup-*"))
    output = capsys.readouterr()
    assert PROXY_KEY not in output.out
    assert PROXY_KEY not in output.err


def test_cli_uses_the_default_opencode_location(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from roxyllm import download_cli

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("ROXYLLM_PROXY_KEY", PROXY_KEY)
    monkeypatch.setattr(download_cli, "fetch_openconfig", lambda *_: DOCUMENT)

    assert roxyllm_cli.main(["download", "opencode-config"]) == 0

    target = tmp_path / "xdg" / "opencode" / "opencode.json"
    assert json.loads(target.read_text(encoding="utf-8")) == DOCUMENT


def test_cli_requires_a_secure_key_source(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    monkeypatch.delenv("ROXYLLM_PROXY_KEY", raising=False)
    result = roxyllm_cli.main(["download", "opencode-config"])
    assert result == 1
    assert "--key-env" in capsys.readouterr().err


def test_top_level_usage_includes_download(capsys: pytest.CaptureFixture) -> None:
    assert roxyllm_cli.main([]) == 0
    assert "download" in capsys.readouterr().out
