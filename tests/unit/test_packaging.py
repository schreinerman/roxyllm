"""Packaging regression tests (Task #0025, Task #0026, Task #0027).

Pins the console script that ``pip install .`` provides: since Task
#0026 the package installs the ONE ``roxyllm`` CLI (``roxyllm proxy ...``
and ``roxyllm bridge ...``); the previous ``llm-proxy`` / ``llmproxy`` /
``llm-proxy-bridge`` scripts are gone. The module entries
``python -m roxyllm`` and ``python -m roxyllm.bridge`` remain as
entry points (Dockerfile CMD, run.sh, web preview, CI).
Task #0027 additionally pins that the wheel version (pyproject.toml)
and the runtime version (``roxyllm.__version__``) never drift apart.
"""

from __future__ import annotations

import importlib
import tomllib
from pathlib import Path

import roxyllm

PYPROJECT_PATH = Path(__file__).resolve().parents[2] / "pyproject.toml"


def _pyproject() -> dict:
    with PYPROJECT_PATH.open("rb") as fh:
        return tomllib.load(fh)


def _console_scripts() -> dict[str, str]:
    return _pyproject()["project"]["scripts"]


def test_console_scripts_install_the_single_roxyllm_cli() -> None:
    scripts = _console_scripts()
    # Task #0026: exactly ONE console script - the old llm-proxy,
    # llmproxy and llm-proxy-bridge commands are replaced by it.
    assert scripts == {"roxyllm": "roxyllm.cli:main"}


def test_console_script_targets_are_importable() -> None:
    for target in ("roxyllm.cli:main", "roxyllm.__main__:main", "roxyllm.bridge.cli:main"):
        module_name, attribute = target.split(":")
        module = importlib.import_module(module_name)
        assert callable(getattr(module, attribute)), target


def test_wheel_version_matches_runtime_version() -> None:
    # Task #0027: the wheel filename / `roxyllm proxy --version` and the
    # runtime must never drift apart.
    assert _pyproject()["project"]["version"] == roxyllm.__version__


def test_pep639_metadata_supports_a_future_pypi_release() -> None:
    # Task #0056: modern license metadata and the build requirement must stay
    # compatible with setuptools' PEP 639 implementation.
    project = _pyproject()
    assert project["project"]["license"] == "Apache-2.0"
    assert project["project"]["license-files"] == ["LICENSE"]
    assert project["project"]["authors"] == [
        {"name": "Manuel Schreiner", "email": "info@io-expert.com"}
    ]
    assert project["project"]["urls"]["Repository"].startswith("https://")
    assert any(
        requirement.startswith("setuptools>=77")
        for requirement in project["build-system"]["requires"]
    )


def test_opencode_skills_are_included_in_distributions() -> None:
    # Task #0072: pip and wheel installs must carry the skill sources too.
    package_data = _pyproject()["tool"]["setuptools"]["package-data"]["roxyllm"]
    assert "opencode/skills/*/SKILL.md" in package_data
    manifest = (PYPROJECT_PATH.parent / "MANIFEST.in").read_text(encoding="utf-8")
    assert "recursive-include src/roxyllm/opencode/skills *.md" in manifest


def test_opencode_plugin_is_included_in_distributions() -> None:
    # Task #0073: pip and wheel installs must carry the complete plugin package.
    package_data = _pyproject()["tool"]["setuptools"]["package-data"]["roxyllm"]
    assert "opencode/plugin/*.js" in package_data
    assert "opencode/plugin/package.json" in package_data
    manifest = (PYPROJECT_PATH.parent / "MANIFEST.in").read_text(encoding="utf-8")
    assert "recursive-include src/roxyllm/opencode/plugin *.js *.json" in manifest


def test_source_distribution_manifest_includes_required_files() -> None:
    # Task #0056: the sdist must carry the readme, license and Web UI asset.
    manifest = (PYPROJECT_PATH.parent / "MANIFEST.in").read_text(encoding="utf-8")
    assert "include README.md" in manifest
    assert "include LICENSE" in manifest
    assert "recursive-include src/roxyllm/proxy/webui *.html" in manifest


def test_webui_logo_is_included_in_distributions() -> None:
    # Task #0094: the served data-URI logo must survive wheel/sdist installs.
    package_data = _pyproject()["tool"]["setuptools"]["package-data"]["roxyllm"]
    assert "proxy/webui/*.svg" in package_data
    manifest = (PYPROJECT_PATH.parent / "MANIFEST.in").read_text(encoding="utf-8")
    assert "recursive-include src/roxyllm/proxy/webui *.html *.svg" in manifest
