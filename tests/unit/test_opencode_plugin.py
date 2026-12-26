"""Tests for the packaged RoxyLLM OpenCode plugin installer (Task #0073)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from roxyllm import __version__, opencode_plugin
from roxyllm import cli as roxyllm_cli


def _allow_opencode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(opencode_plugin.shutil, "which", lambda _: "/usr/local/bin/opencode")


def _plugin_source() -> Path:
    return Path(opencode_plugin.__file__).resolve().parent / "opencode" / "plugin"


def test_install_plugin_copies_the_packaged_plugin_without_editing_opencode_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _allow_opencode(monkeypatch)
    config_file = tmp_path / "opencode.json"
    config_file.write_text('{"model":"unchanged"}\n', encoding="utf-8")

    installed = opencode_plugin.install_opencode_plugin(config_dir=tmp_path)

    target = tmp_path / "plugins" / "roxyllm"
    assert (target / "package.json").is_file()
    assert (target / "index.js").is_file()
    assert (target / "rpc.js").is_file()
    assert (target / "tui.js").is_file()
    assert (target / "core.js").is_file()
    assert (target / "credentials.js").is_file()
    assert (target / "proxy.js").is_file()
    assert (target / "server.js").is_file()
    assert installed
    assert config_file.read_text(encoding="utf-8") == '{"model":"unchanged"}\n'
    assert (target / "package.json").read_bytes() == (
        _plugin_source() / "package.json"
    ).read_bytes()


def test_install_plugin_is_idempotent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _allow_opencode(monkeypatch)

    first = opencode_plugin.install_opencode_plugin(config_dir=tmp_path)
    second = opencode_plugin.install_opencode_plugin(config_dir=tmp_path)

    assert second == first


def test_install_plugin_skips_when_opencode_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(opencode_plugin.shutil, "which", lambda _: None)

    assert opencode_plugin.install_opencode_plugin(config_dir=tmp_path) == []
    assert not (tmp_path / "plugins").exists()


def test_install_plugin_refuses_to_overwrite_a_differing_plugin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _allow_opencode(monkeypatch)
    existing = tmp_path / "plugins" / "roxyllm" / "index.js"
    existing.parent.mkdir(parents=True)
    existing.write_text("custom plugin\n", encoding="utf-8")

    with pytest.raises(opencode_plugin.OpenCodePluginError):
        opencode_plugin.install_opencode_plugin(config_dir=tmp_path)

    assert existing.read_text(encoding="utf-8") == "custom plugin\n"
    assert not (tmp_path / "plugins" / "roxyllm" / "rpc.js").exists()


def test_first_use_repairs_an_empty_plugin_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _allow_opencode(monkeypatch)
    target = tmp_path / "plugins" / "roxyllm"
    target.mkdir(parents=True)

    installed = opencode_plugin.ensure_opencode_plugin(config_dir=tmp_path)

    assert installed
    assert (target / "index.js").is_file()
    assert (target / "tui.js").is_file()


def test_interrupted_new_install_leaves_no_partial_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _allow_opencode(monkeypatch)
    original_copy = opencode_plugin._copy_file
    calls = 0

    def fail_second_copy(source: Path, target: Path) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("simulated interrupted copy")
        original_copy(source, target)

    monkeypatch.setattr(opencode_plugin, "_copy_file", fail_second_copy)

    with pytest.raises(OSError, match="simulated interrupted copy"):
        opencode_plugin.install_opencode_plugin(config_dir=tmp_path)

    assert not (tmp_path / "plugins" / "roxyllm").exists()
    assert not list((tmp_path / "plugins").glob(".roxyllm-*"))


@pytest.mark.skipif(os.name == "nt", reason="POSIX symlink semantics")
def test_install_plugin_rejects_a_symlinked_parent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _allow_opencode(monkeypatch)
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (config_dir / "plugins").symlink_to(outside, target_is_directory=True)

    with pytest.raises(opencode_plugin.OpenCodePluginError, match="symbolic link"):
        opencode_plugin.install_opencode_plugin(config_dir=config_dir)

    assert list(outside.iterdir()) == []


def test_config_dir_honors_explicit_opencode_variables(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path / "explicit"))
    monkeypatch.setenv("OPENCODE_CONFIG", str(tmp_path / "file.json"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))

    assert opencode_plugin.opencode_config_dir() == tmp_path / "explicit"

    monkeypatch.delenv("OPENCODE_CONFIG_DIR")
    # OPENCODE_CONFIG is an overlay file and must not select the plugin root.
    assert opencode_plugin.opencode_config_dir() == tmp_path / "xdg" / "opencode"

    monkeypatch.delenv("OPENCODE_CONFIG")
    assert opencode_plugin.opencode_config_dir() == tmp_path / "xdg" / "opencode"


def test_cli_installs_plugin_under_xdg_config_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    _allow_opencode(monkeypatch)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("OPENCODE_CONFIG_DIR", raising=False)
    monkeypatch.delenv("OPENCODE_CONFIG", raising=False)

    result = roxyllm_cli.main(["opencode", "install-plugin"])

    assert result == 0
    assert (tmp_path / "opencode" / "plugins" / "roxyllm" / "index.js").is_file()
    assert "installed OpenCode plugin" in capsys.readouterr().out


def test_first_roxyllm_command_installs_plugin_when_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLMPROXY_DATA_DIR", str(tmp_path / "data"))
    calls: list[Path] = []

    def fake_ensure(config_dir: Path | None = None) -> list[Path]:
        calls.append(config_dir or Path("default"))
        return []

    monkeypatch.setattr(opencode_plugin, "ensure_opencode_plugin", fake_ensure)
    monkeypatch.setattr("sys.argv", ["roxyllm", "proxy", "provider", "list"])

    assert roxyllm_cli.main() == 0
    assert len(calls) == 1


def test_explicit_plugin_install_does_not_recurse_through_first_use(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _allow_opencode(monkeypatch)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("OPENCODE_CONFIG_DIR", raising=False)
    monkeypatch.delenv("OPENCODE_CONFIG", raising=False)
    monkeypatch.setattr(
        opencode_plugin,
        "ensure_opencode_plugin",
        lambda config_dir=None: pytest.fail("first-use fallback must not recurse"),
    )

    assert roxyllm_cli.main(["opencode", "install-plugin"]) == 0


def test_plugin_version_matches_roxyllm_version() -> None:
    import json

    package = json.loads((_plugin_source() / "package.json").read_text(encoding="utf-8"))

    assert package["version"] == __version__


def test_packaged_plugin_declares_server_tui_and_rpc_entries() -> None:
    import json

    package = json.loads((_plugin_source() / "package.json").read_text(encoding="utf-8"))

    assert package["type"] == "module"
    assert package["exports"]["."] == "./index.js"
    assert package["exports"]["./tui"] == "./tui.js"
    assert package["exports"]["./rpc"] == "./rpc.js"
    assert package["dependencies"]["@opencode/plugin"] == "2.3.0"
    assert "@opencode/ai" not in package["dependencies"]
    for entrypoint in package["exports"].values():
        assert (_plugin_source() / entrypoint).is_file()


def test_install_script_invokes_the_plugin_installer() -> None:
    script = (Path(opencode_plugin.__file__).resolve().parents[2] / "install.sh").read_text(
        encoding="utf-8"
    )

    assert '"$VENV_PY" -m roxyllm.cli opencode install-plugin' in script
