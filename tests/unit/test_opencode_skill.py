"""Tests for installing RoxyLLM's OpenCode skills (Task #0072)."""

from __future__ import annotations

from pathlib import Path

import pytest

from roxyllm import cli as roxyllm_cli
from roxyllm import opencode_skill

SKILL_IDS = ("roxyllm", "roxyllm-cli")


def _allow_opencode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(opencode_skill.shutil, "which", lambda _: "/usr/local/bin/opencode")


def _skill_source(skill_id: str) -> Path:
    return (
        Path(opencode_skill.__file__).resolve().parent
        / "opencode"
        / "skills"
        / skill_id
        / "SKILL.md"
    )


def test_install_skills_copies_both_skills_to_the_global_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _allow_opencode(monkeypatch)

    installed = opencode_skill.install_opencode_skills(config_dir=tmp_path)

    assert installed == [
        tmp_path / "skills" / skill_id / "SKILL.md" for skill_id in SKILL_IDS
    ]
    for skill_id in SKILL_IDS:
        target = tmp_path / "skills" / skill_id / "SKILL.md"
        assert target.read_text(encoding="utf-8") == _skill_source(skill_id).read_text(
            encoding="utf-8"
        )


def test_install_skills_is_idempotent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _allow_opencode(monkeypatch)
    first = opencode_skill.install_opencode_skills(config_dir=tmp_path)

    second = opencode_skill.install_opencode_skills(config_dir=tmp_path)

    assert second == first


def test_install_skills_skips_when_opencode_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(opencode_skill.shutil, "which", lambda _: None)

    assert opencode_skill.install_opencode_skills(config_dir=tmp_path) == []
    assert not (tmp_path / "skills").exists()


def test_install_skills_refuses_to_overwrite_a_differing_existing_skill(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _allow_opencode(monkeypatch)
    existing = tmp_path / "skills" / "roxyllm" / "SKILL.md"
    existing.parent.mkdir(parents=True)
    existing.write_text("custom skill\n", encoding="utf-8")

    with pytest.raises(opencode_skill.OpenCodeSkillError):
        opencode_skill.install_opencode_skills(config_dir=tmp_path)

    assert existing.read_text(encoding="utf-8") == "custom skill\n"
    assert not (tmp_path / "skills" / "roxyllm-cli" / "SKILL.md").exists()


def test_cli_installs_skills_under_xdg_config_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    _allow_opencode(monkeypatch)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))

    result = roxyllm_cli.main(["opencode", "install-skills"])

    assert result == 0
    for skill_id in SKILL_IDS:
        assert (tmp_path / "opencode" / "skills" / skill_id / "SKILL.md").is_file()
    assert "installed OpenCode skill" in capsys.readouterr().out


def test_cli_uses_the_shared_explicit_config_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _allow_opencode(monkeypatch)
    monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("OPENCODE_CONFIG", str(tmp_path / "overlay.json"))

    assert roxyllm_cli.main(["opencode", "install-skills"]) == 0

    for skill_id in SKILL_IDS:
        assert (tmp_path / "skills" / skill_id / "SKILL.md").is_file()


def test_cli_reports_when_opencode_is_missing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    monkeypatch.setattr(opencode_skill.shutil, "which", lambda _: None)

    result = roxyllm_cli.main(["opencode", "install-skills"])

    assert result == 0
    assert "OpenCode not found" in capsys.readouterr().out


def test_skill_sources_have_frontmatter_and_credential_safety_guidance() -> None:
    for skill_id in SKILL_IDS:
        text = _skill_source(skill_id).read_text(encoding="utf-8")
        assert text.startswith("---\n")
        assert "description:" in text
        assert "ROXYLLM_PROXY_KEY" in text
        assert "argv" in text
