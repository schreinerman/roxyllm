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
