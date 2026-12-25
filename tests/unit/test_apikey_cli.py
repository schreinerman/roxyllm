"""Client CLI and opencode updates for API key rotation (Task #0071)."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from roxyllm import cli as roxyllm_cli
from roxyllm.apikey_cli import (
    ApiKeyError,
    invalidate_api_key,
    replace_opencode_api_key,
    rotate_api_key,
)

OLD_KEY = "old-proxy-key-0071"
NEW_KEY = "new-proxy-key-0071"


def test_rotate_api_key_uses_current_bearer_key() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"api_key": NEW_KEY})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = rotate_api_key("http://proxy.example/", OLD_KEY, client=client)

    assert result == NEW_KEY
    assert len(requests) == 1
    assert requests[0].method == "POST"
    assert str(requests[0].url) == "http://proxy.example/v1/apikey/rotate"
    assert requests[0].headers["authorization"] == f"Bearer {OLD_KEY}"


def test_rotate_api_key_http_error_does_not_leak_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text=f"bad key: {OLD_KEY}")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ApiKeyError) as exc_info:
            rotate_api_key("http://proxy.example", OLD_KEY, client=client)

    assert "401" in str(exc_info.value)
    assert OLD_KEY not in str(exc_info.value)


def test_invalidate_api_key_uses_delete() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(204)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        invalidate_api_key("http://proxy.example", OLD_KEY, client=client)

    assert len(requests) == 1
    assert requests[0].method == "DELETE"
    assert str(requests[0].url) == "http://proxy.example/v1/apikey"
    assert requests[0].headers["authorization"] == f"Bearer {OLD_KEY}"


def test_replace_opencode_api_key_changes_only_api_key_values() -> None:
    document = {
        "$schema": "https://opencode.ai/config.json",
        "provider": {"one": {"apiKey": OLD_KEY, "baseURL": "http://one"}},
        "providers": {
            "two": {
                "apiKey": OLD_KEY,
                "models": {"model": {"apiKey": OLD_KEY, "modelID": "p/m"}},
            }
        },
        "unrelated": {"apiKey": "another-key", "value": OLD_KEY},
    }

    count = replace_opencode_api_key(document, OLD_KEY, NEW_KEY)

    assert count == 3
    assert document["provider"]["one"]["apiKey"] == NEW_KEY
    assert document["providers"]["two"]["apiKey"] == NEW_KEY
    assert document["providers"]["two"]["models"]["model"]["apiKey"] == NEW_KEY
    assert document["unrelated"] == {"apiKey": "another-key", "value": OLD_KEY}
    assert document["provider"]["one"]["baseURL"] == "http://one"


def test_cli_rotate_updates_requested_opencode_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    from roxyllm import apikey_cli

    target = tmp_path / "client" / "opencode.json"
    target.parent.mkdir()
    original = {
        "provider": {"one": {"apiKey": OLD_KEY, "baseURL": "http://one"}},
        "providers": {},
        "theme": "dark",
    }
    target.write_text(json.dumps(original), encoding="utf-8")
    monkeypatch.setenv("ROXYLLM_TEST_PROXY_KEY", OLD_KEY)
    seen: list[tuple[str, str]] = []

    def fake_rotate(base_url: str, api_key: str) -> str:
        seen.append((base_url, api_key))
        return NEW_KEY

    monkeypatch.setattr(apikey_cli, "rotate_api_key", fake_rotate)

    result = roxyllm_cli.main(
        [
            "apikey",
            "rotate",
            "--url",
            "http://proxy.example",
            "--key-env",
            "ROXYLLM_TEST_PROXY_KEY",
            "--update-opencode",
            "-f",
            str(target),
        ]
    )

    assert result == 0
    assert seen == [("http://proxy.example", OLD_KEY)]
    updated = json.loads(target.read_text(encoding="utf-8"))
    assert updated["provider"]["one"]["apiKey"] == NEW_KEY
    assert updated["provider"]["one"]["baseURL"] == "http://one"
    assert updated["theme"] == "dark"
    assert list(target.parent.glob("opencode.json-roxyllm-backup-*"))
    output = capsys.readouterr()
    assert NEW_KEY in output.out
    assert OLD_KEY not in output.out
    assert OLD_KEY not in output.err


def test_cli_rotate_without_opencode_update_prints_new_key(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    from roxyllm import apikey_cli

    monkeypatch.setenv("ROXYLLM_PROXY_KEY", OLD_KEY)
    monkeypatch.setattr(apikey_cli, "rotate_api_key", lambda *_: NEW_KEY)

    assert roxyllm_cli.main(["apikey", "rotate"]) == 0
    output = capsys.readouterr()
    assert output.out.strip() == NEW_KEY


def test_cli_invalidate_uses_secure_key_source(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    from roxyllm import apikey_cli

    monkeypatch.setenv("ROXYLLM_TEST_PROXY_KEY", OLD_KEY)
    seen: list[tuple[str, str]] = []

    def fake_invalidate(base_url: str, api_key: str) -> None:
        seen.append((base_url, api_key))

    monkeypatch.setattr(apikey_cli, "invalidate_api_key", fake_invalidate)

    result = roxyllm_cli.main(
        [
            "apikey",
            "invalidate",
            "--key-env",
            "ROXYLLM_TEST_PROXY_KEY",
        ]
    )

    assert result == 0
    assert seen == [("http://127.0.0.1:8000", OLD_KEY)]
    assert OLD_KEY not in capsys.readouterr().out


def test_cli_requires_a_secure_key_source(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    monkeypatch.delenv("ROXYLLM_PROXY_KEY", raising=False)

    assert roxyllm_cli.main(["apikey", "rotate"]) == 1
    assert "--key-env" in capsys.readouterr().err


def test_top_level_usage_includes_apikey(capsys: pytest.CaptureFixture) -> None:
    assert roxyllm_cli.main([]) == 0
    assert "apikey" in capsys.readouterr().out
