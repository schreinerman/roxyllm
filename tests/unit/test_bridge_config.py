"""Unit tests for the bridge config file and daemon mode (Task #0034).

Proves that:

- ``roxyllm bridge -c <config.json>`` runs the bridge from a JSON config
  file (all parameters); command-line options override the file's values;
- ``roxyllm bridge -w <config.json>`` writes the effective config (all
  parameters) in the correct format - env-based credentials as env var
  NAMES, value-based ones as plaintext with a stderr warning that never
  echoes the credential (HARD-003) - with file mode 0600 on POSIX;
- the written file round-trips: ``-c`` on the written file reproduces the
  same effective settings;
- config validation rejects unknown keys, wrong types, and the mutually
  exclusive token/provider-key pairs with clear errors that never contain
  credential values;
- ``-d`` daemonizes: the parent exits 0 reporting the daemon PID while
  the bridge keeps running in the background (POSIX double fork; the
  Windows re-exec path is code-reviewed, its test skipped on Windows).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

import roxyllm.bridge.cli as cli_module
from roxyllm.bridge.cli import (
    build_parser,
    load_bridge_config,
    main,
    resolve_settings,
)

PROXY_URL = "https://proxy.example.com"
PROVIDER_URL = "http://127.0.0.1:8000/"
TOKEN = "bridge-token-value-0034"
PROVIDER_KEY = "local-provider-key-0034"


def _base_argv() -> list[str]:
    return ["-u", PROXY_URL, "-t", TOKEN, "-p", PROVIDER_URL]


def _write_config_file(tmp_path: Path, document: dict) -> Path:
    path = tmp_path / "bridge.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


# --- Parser ------------------------------------------------------------------------------------


def test_parser_no_longer_requires_url_token_and_provider_url() -> None:
    # Conditionally required: they may come from a config file (Task #0034).
    args = build_parser().parse_args([])
    assert args.url is None
    assert args.token is None
    assert args.token_env is None
    assert args.provider_url is None


def test_parser_accepts_config_write_and_daemon_flags() -> None:
    args = build_parser().parse_args(
        _base_argv() + ["-c", "cfg.json", "-w", "out.json", "-d", "--daemon-log", "b.log"]
    )
    assert args.config == "cfg.json"
    assert args.write_config == "out.json"
    assert args.daemon is True
    assert args.daemon_log == "b.log"
    assert args.daemon_child is False
    # The internal Windows re-exec flag stays hidden but parseable.
    assert build_parser().parse_args(["--daemon-child"]).daemon_child is True
    assert "--daemon-child" not in build_parser().format_help()


# --- Config file loading ------------------------------------------------------------------------


def test_load_bridge_config_valid(tmp_path: Path) -> None:
    path = _write_config_file(
        tmp_path,
        {
            "proxy_url": PROXY_URL,
            "token_env": "ROXYLLM_BRIDGE_TOKEN",
            "provider_url": PROVIDER_URL,
            "name": "laptop",
            "provider_insecure": True,
            "provider_key_env": "ROXYLLM_LOCAL_PROVIDER_KEY",
            "timeout": 60,
        },
    )
    data = load_bridge_config(path)
    assert data["proxy_url"] == PROXY_URL
    assert data["timeout"] == 60


def test_load_bridge_config_rejects_unknown_keys(tmp_path: Path) -> None:
    path = _write_config_file(tmp_path, {"proxy_url": PROXY_URL, "bogus": 1})
    with pytest.raises(cli_module.BridgeTokenError, match="unknown key"):
        load_bridge_config(path)


def test_load_bridge_config_rejects_wrong_types(tmp_path: Path) -> None:
    path = _write_config_file(tmp_path, {"proxy_url": 42})
    with pytest.raises(cli_module.BridgeTokenError, match="must be a string"):
        load_bridge_config(path)
    path = _write_config_file(tmp_path, {"provider_insecure": "yes"})
    with pytest.raises(cli_module.BridgeTokenError, match="must be a boolean"):
        load_bridge_config(path)
    path = _write_config_file(tmp_path, {"timeout": 0})
    with pytest.raises(cli_module.BridgeTokenError, match="greater than 0"):
        load_bridge_config(path)


def test_load_bridge_config_rejects_credential_pairs(tmp_path: Path) -> None:
    path = _write_config_file(tmp_path, {"token": "t", "token_env": "V"})
    with pytest.raises(cli_module.BridgeTokenError, match="both 'token' and 'token_env'"):
        load_bridge_config(path)
    path = _write_config_file(tmp_path, {"provider_key": "k", "provider_key_env": "V"})
    with pytest.raises(cli_module.BridgeTokenError, match="both 'provider_key'"):
        load_bridge_config(path)


def test_load_bridge_config_missing_file() -> None:
    with pytest.raises(cli_module.BridgeTokenError, match="cannot read"):
        load_bridge_config("/nonexistent/bridge-0034.json")


def test_load_bridge_config_invalid_json(tmp_path: Path) -> None:
    path = tmp_path / "bridge.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(cli_module.BridgeTokenError, match="not valid JSON"):
        load_bridge_config(path)
    path.write_text("[1, 2]", encoding="utf-8")
    with pytest.raises(cli_module.BridgeTokenError, match="JSON object"):
        load_bridge_config(path)


# --- Merge / resolution --------------------------------------------------------------------------


def test_resolve_settings_from_config_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CFG_TOKEN", TOKEN)
    monkeypatch.setenv("CFG_PROVIDER_KEY", PROVIDER_KEY)
    settings = resolve_settings(
        build_parser().parse_args([]),
        {
            "proxy_url": PROXY_URL,
            "token_env": "CFG_TOKEN",
            "provider_url": PROVIDER_URL,
            "name": "laptop",
            "provider_insecure": True,
            "provider_key_env": "CFG_PROVIDER_KEY",
            "timeout": 60,
        },
    )
    assert settings.proxy_url == PROXY_URL
    assert settings.provider_url == PROVIDER_URL
    assert settings.token == TOKEN
    assert settings.token_env == "CFG_TOKEN"
    assert settings.name == "laptop"
    assert settings.provider_insecure is True
    assert settings.provider_key == PROVIDER_KEY
    assert settings.provider_key_env == "CFG_PROVIDER_KEY"
    assert settings.timeout == 60.0


def test_resolve_settings_cli_overrides_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CFG_TOKEN", "config-token")
    config = {
        "proxy_url": "http://config-proxy.example",
        "token_env": "CFG_TOKEN",
        "provider_url": "http://config-provider.example",
        "name": "config-name",
        "timeout": 30,
    }
    settings = resolve_settings(build_parser().parse_args(_base_argv()), config)
    assert settings.proxy_url == PROXY_URL  # CLI wins
    assert settings.provider_url == PROVIDER_URL  # CLI wins
    assert settings.token == TOKEN  # CLI -t wins over config token_env
    assert settings.token_env is None
    # Unset CLI options fall back to the config file values.
    assert settings.name == "config-name"
    assert settings.timeout == 30.0


def test_resolve_settings_missing_required_values() -> None:
    with pytest.raises(cli_module.BridgeTokenError, match="missing proxy URL"):
        resolve_settings(build_parser().parse_args([]), {})
    with pytest.raises(cli_module.BridgeTokenError, match="missing provider URL"):
        resolve_settings(build_parser().parse_args(["-u", PROXY_URL, "-t", TOKEN]), {})
    with pytest.raises(cli_module.BridgeTokenError, match="missing bridge token"):
        resolve_settings(build_parser().parse_args(["-u", PROXY_URL, "-p", PROVIDER_URL]), {})


def test_resolve_settings_rejects_empty_config_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _write_config_file(tmp_path, {"token": "  ", "provider_url": PROVIDER_URL,
                                        "proxy_url": PROXY_URL})
    with pytest.raises(cli_module.BridgeTokenError, match="in the config file is empty"):
        resolve_settings(build_parser().parse_args([]), load_bridge_config(path))


# --- Writing the config file (-w) ----------------------------------------------------------------


def test_write_config_writes_all_parameters_and_mode_0600(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # -w records env-based credentials as NAMES without requiring the env
    # vars to be set (the config can be written from any shell).
    monkeypatch.delenv("ROXYLLM_BRIDGE_TOKEN", raising=False)
    monkeypatch.delenv("ROXYLLM_LOCAL_PROVIDER_KEY", raising=False)
    out = tmp_path / "bridge.json"
    exit_code = main(
        [
            "-u", PROXY_URL,
            "--token-env", "ROXYLLM_BRIDGE_TOKEN",
            "-p", PROVIDER_URL,
            "--name", "laptop",
            "--provider-key-env", "ROXYLLM_LOCAL_PROVIDER_KEY",
            "--timeout", "60",
            "-w", str(out),
        ]
    )
    assert exit_code == 0
    document = json.loads(out.read_text(encoding="utf-8"))
    assert document["proxy_url"] == PROXY_URL
    assert document["token_env"] == "ROXYLLM_BRIDGE_TOKEN"  # env NAME, not the value
    assert document["provider_url"] == PROVIDER_URL
    assert document["name"] == "laptop"
    assert document["provider_key_env"] == "ROXYLLM_LOCAL_PROVIDER_KEY"
    assert document["timeout"] == 60.0
    assert TOKEN not in out.read_text(encoding="utf-8")
    if sys.platform != "win32":
        assert out.stat().st_mode & 0o777 == 0o600


def test_write_config_plaintext_credentials_warn_without_echoing(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    out = tmp_path / "bridge.json"
    exit_code = main(
        _base_argv() + ["--provider-key", PROVIDER_KEY, "-w", str(out)]
    )
    assert exit_code == 0
    document = json.loads(out.read_text(encoding="utf-8"))
    assert document["token"] == TOKEN  # value-sourced credentials are written
    assert document["provider_key"] == PROVIDER_KEY
    captured = capsys.readouterr()
    assert "plaintext" in captured.err
    assert "bridge token" in captured.err and "local provider key" in captured.err
    # The warning NEVER echoes the credential values (HARD-003).
    assert TOKEN not in captured.err
    assert PROVIDER_KEY not in captured.err


def test_write_config_round_trip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ROXYLLM_BRIDGE_TOKEN", TOKEN)
    out = tmp_path / "bridge.json"
    assert (
        main(
            [
                "-u", PROXY_URL,
                "--token-env", "ROXYLLM_BRIDGE_TOKEN",
                "-p", PROVIDER_URL,
                "-w", str(out),
            ]
        )
        == 0
    )
    captured: dict = {}

    async def fake_run_bridge(**kwargs):  # noqa: ANN202 - test double
        captured.update(kwargs)
        return 0

    monkeypatch.setattr(cli_module, "run_bridge", fake_run_bridge)
    assert main(["-c", str(out)]) == 0
    assert captured["proxy_url"] == PROXY_URL
    assert captured["token"] == TOKEN
    assert captured["provider_url"] == PROVIDER_URL
    assert captured["timeout"] == 120.0


def test_write_config_wins_over_daemon(tmp_path: Path) -> None:
    # -w exits before daemonizing (no fork in the test process).
    out = tmp_path / "bridge.json"
    assert main(_base_argv() + ["-w", str(out), "-d"]) == 0
    assert out.exists()


def test_write_config_unwritable_path(tmp_path: Path) -> None:
    exit_code = main(_base_argv() + ["-w", str(tmp_path / "no" / "such" / "dir.json")])
    assert exit_code == 1


# --- main() with a config file --------------------------------------------------------------------


def test_main_runs_from_config_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CFG_TOKEN", TOKEN)
    path = _write_config_file(
        tmp_path,
        {
            "proxy_url": PROXY_URL,
            "token_env": "CFG_TOKEN",
            "provider_url": PROVIDER_URL,
            "name": "laptop",
            "timeout": 60,
        },
    )
    captured: dict = {}

    async def fake_run_bridge(**kwargs):  # noqa: ANN202 - test double
        captured.update(kwargs)
        return 0

    monkeypatch.setattr(cli_module, "run_bridge", fake_run_bridge)
    assert main(["-c", str(path)]) == 0
    assert captured["proxy_url"] == PROXY_URL
    assert captured["token"] == TOKEN
    assert captured["provider_url"] == PROVIDER_URL
    assert captured["name"] == "laptop"
    assert captured["timeout"] == 60.0


def test_main_config_errors_exit_1(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    path = _write_config_file(tmp_path, {"proxy_url": PROXY_URL, "bogus": 1})
    assert main(["-c", str(path)]) == 1
    assert "unknown key" in capsys.readouterr().err
    assert main(["-c", str(tmp_path / "missing.json")]) == 1
    assert "cannot read" in capsys.readouterr().err
    # Missing required values with no config: clear error, exit 1.
    assert main([]) == 1
    assert "missing proxy URL" in capsys.readouterr().err


def test_main_plaintext_token_never_logged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    path = _write_config_file(
        tmp_path,
        {"proxy_url": PROXY_URL, "token": TOKEN, "provider_url": PROVIDER_URL},
    )

    async def fake_run_bridge(**kwargs):  # noqa: ANN202 - test double
        return 0

    monkeypatch.setattr(cli_module, "run_bridge", fake_run_bridge)
    with caplog.at_level("DEBUG", logger="roxyllm.bridge"):
        assert main(["-c", str(path)]) == 0
    assert TOKEN not in caplog.text


# --- Daemon mode (-d) ----------------------------------------------------------------------------

#: Runs the real bridge CLI in a separate process with a stubbed
#: ``run_bridge`` that writes a marker file - the marker proves the
#: daemonized child ran after the parent exited.
_DAEMON_CHILD_SCRIPT = """
import os
import sys

sys.path.insert(0, os.environ["ROXYLLM_TEST_SRC"])
import roxyllm.bridge.cli as cli


async def fake_run_bridge(**kwargs):
    with open(os.environ["ROXYLLM_TEST_MARKER"], "w", encoding="utf-8") as handle:
        handle.write("daemon-ran")
    return 0


cli.run_bridge = fake_run_bridge
raise SystemExit(cli.main(sys.argv[1:]))
"""


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX double-fork daemonization")
def test_daemon_runs_in_background(tmp_path: Path) -> None:
    src = str(Path(__file__).resolve().parents[2] / "src")
    marker = tmp_path / "marker"
    log = tmp_path / "bridge.log"
    env = {
        **os.environ,
        "ROXYLLM_TEST_SRC": src,
        "ROXYLLM_TEST_MARKER": str(marker),
    }
    proc = subprocess.run(
        [
            sys.executable, "-c", _DAEMON_CHILD_SCRIPT,
            *_base_argv(), "-d", "--daemon-log", str(log),
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    # The parent exits 0 immediately and reports the daemon PID.
    assert proc.returncode == 0
    assert "daemon started" in proc.stderr
    pid_text = proc.stderr.split("(pid ")[1].split(")")[0]
    assert pid_text.isdigit() and int(pid_text) > 0
    # The daemon child runs in the background: the marker appears shortly.
    deadline = time.monotonic() + 10.0
    while not marker.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert marker.read_text(encoding="utf-8") == "daemon-ran"
    if sys.platform != "win32":
        assert log.stat().st_mode & 0o777 == 0o600
