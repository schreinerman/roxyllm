"""Install RoxyLLM's OpenCode skills when OpenCode is available (Task #0072).

The skill files are package data, so the same installer works from a source
checkout, an editable install, and a wheel. OpenCode discovers skills below
its global configuration directory; this module never edits opencode.json and
never handles proxy keys, provider credentials, or bridge tokens.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
from pathlib import Path

from roxyllm.opencode_plugin import (
    OpenCodePluginError,
    check_no_symlink_parents,
    install_opencode_plugin,
    opencode_config_dir,
)

SKILL_IDS = ("roxyllm", "roxyllm-cli")


class OpenCodeSkillError(Exception):
    """An OpenCode skill installation error without credential material."""


def _skill_source(skill_id: str) -> Path:
    source = Path(__file__).resolve().parent / "opencode" / "skills" / skill_id / "SKILL.md"
    if not source.is_file():
        raise OpenCodeSkillError(f"packaged OpenCode skill is missing: {skill_id}")
    return source


def _check_target(source: Path, target: Path) -> None:
    if target.is_symlink():
        raise OpenCodeSkillError(f"refusing to replace a symbolic link: {target}")
    if not target.exists():
        return
    if not target.is_file():
        raise OpenCodeSkillError(f"OpenCode skill target is not a file: {target}")
    if target.read_bytes() != source.read_bytes():
        raise OpenCodeSkillError(f"refusing to overwrite a differing existing skill: {target}")


def _copy_skill(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        dir=str(target.parent), prefix=f".{target.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(source.read_bytes())
            handle.flush()
            os.fsync(handle.fileno())
        if os.name == "posix":
            os.chmod(temporary_name, 0o644)
        os.replace(temporary_name, target)
    except OSError:
        try:
            os.unlink(temporary_name)
        except OSError:
            pass
        raise


def install_opencode_skills(config_dir: Path | None = None) -> list[Path]:
    """Install both packaged skills and return their target paths.

    ``config_dir`` is the OpenCode configuration directory, not the skills
    directory. When omitted, XDG_CONFIG_HOME and the user home directory are
    resolved by the existing OpenCode config path helper. An empty result
    means OpenCode was not found and no files were written.
    """
    if shutil.which("opencode") is None:
        return []
    base = Path(config_dir).expanduser() if config_dir is not None else opencode_config_dir()
    skills_dir = base / "skills"
    pairs = [
        (_skill_source(skill_id), skills_dir / skill_id / "SKILL.md")
        for skill_id in SKILL_IDS
    ]
    # Preflight every target before writing any file, avoiding a partial
    # installation when an operator has a conflicting custom skill.
    for source, target in pairs:
        check_no_symlink_parents(base, target)
        _check_target(source, target)
    for source, target in pairs:
        check_no_symlink_parents(base, target)
        _copy_skill(source, target)
    return [target for _, target in pairs]


def build_parser() -> argparse.ArgumentParser:
    """Build the ``roxyllm opencode`` parser."""
    parser = argparse.ArgumentParser(
        prog="roxyllm opencode", description="Install RoxyLLM OpenCode integration skills."
    )
    subcommands = parser.add_subparsers(dest="command", required=True)
    subcommands.add_parser(
        "install-skills", help="install the RoxyLLM skills in OpenCode's global config"
    )
    subcommands.add_parser(
        "install-plugin", help="install the RoxyLLM plugin in OpenCode's global config"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the OpenCode skill or plugin installer and return an exit code."""
    args = list(sys.argv[1:] if argv is None else argv)
    namespace = build_parser().parse_args(args)
    try:
        if namespace.command == "install-plugin":
            installed = install_opencode_plugin()
            if not installed:
                print("OpenCode not found; skipping RoxyLLM OpenCode plugin installation.")
                return 0
            for target in installed:
                print(f"installed OpenCode plugin: {target}")
            return 0
        installed = install_opencode_skills()
        if not installed:
            print("OpenCode not found; skipping RoxyLLM OpenCode skill installation.")
            return 0
        for target in installed:
            print(f"installed OpenCode skill: {target}")
        return 0
    except (OpenCodeSkillError, OpenCodePluginError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
