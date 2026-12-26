"""Install RoxyLLM's packaged OpenCode plugin globally (Task #0073).

OpenCode discovers immediate plugin package directories below its global
configuration directory's ``plugins/`` folder. The installer copies package
assets only; it never edits ``opencode.json`` and never handles API keys.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

PLUGIN_ID = "roxyllm"
REQUIRED_PLUGIN_FILES = (
    "package.json",
    "index.js",
    "rpc.js",
    "tui.js",
    "core.js",
    "credentials.js",
    "proxy.js",
    "server.js",
)


class OpenCodePluginError(Exception):
    """An OpenCode plugin installation error without credential material."""


def opencode_config_dir() -> Path:
    """Return OpenCode's global configuration directory.

    Explicit OpenCode environment variables take precedence over XDG and the
    platform default. This also covers pipx and virtualenv installations where
    the caller's environment differs from the installer process.
    """
    explicit_dir = os.environ.get("OPENCODE_CONFIG_DIR", "").strip()
    if explicit_dir:
        return Path(explicit_dir).expanduser()
    # OPENCODE_CONFIG is a file overlay, not the global plugin root. Only
    # OPENCODE_CONFIG_DIR selects an explicit global configuration directory.
    config_home = os.environ.get("XDG_CONFIG_HOME", "").strip()
    if config_home:
        return Path(config_home).expanduser() / "opencode"
    return Path.home() / ".config" / "opencode"


def _plugin_source() -> Path:
    source = Path(__file__).resolve().parent / "opencode" / "plugin"
    missing = [name for name in REQUIRED_PLUGIN_FILES if not (source / name).is_file()]
    if missing:
        raise OpenCodePluginError(
            "packaged OpenCode plugin is incomplete: " + ", ".join(missing)
        )
    return source


def _plugin_target(config_dir: Path) -> Path:
    return config_dir / "plugins" / PLUGIN_ID


def check_no_symlink_parents(config_dir: Path, target: Path) -> None:
    """Reject symlinks below the global config root before writing."""
    try:
        relative = target.relative_to(config_dir)
    except ValueError as exc:
        raise OpenCodePluginError("OpenCode target escapes the config directory") from exc
    current = config_dir
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise OpenCodePluginError(f"refusing to write through a symbolic link: {current}")


def _check_target(source: Path, target: Path) -> None:
    if target.is_symlink():
        raise OpenCodePluginError(f"refusing to replace a symbolic link: {target}")
    if target.exists() and not target.is_dir():
        raise OpenCodePluginError(f"OpenCode plugin target is not a directory: {target}")
    if not target.exists():
        return
    for source_file in sorted(path for path in source.rglob("*") if path.is_file()):
        relative = source_file.relative_to(source)
        target_file = target / relative
        if target_file.is_symlink():
            raise OpenCodePluginError(f"refusing to replace a symbolic link: {target_file}")
        if target_file.exists() and not target_file.is_file():
            raise OpenCodePluginError(f"OpenCode plugin target is not a file: {target_file}")
        if target_file.exists() and target_file.read_bytes() != source_file.read_bytes():
            raise OpenCodePluginError(
                f"refusing to overwrite a differing existing plugin file: {target_file}"
            )


def _copy_file(source: Path, target: Path) -> None:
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


def install_opencode_plugin(config_dir: Path | None = None) -> list[Path]:
    """Copy the packaged plugin into OpenCode's global plugin directory.

    ``config_dir`` is the OpenCode configuration directory, not its ``plugins``
    subdirectory. An empty result means OpenCode was not found and no files
    were written. Existing differing plugin files are never overwritten.
    New installations are staged and renamed as one directory so an I/O
    failure cannot leave a partially installed target.
    """
    if shutil.which("opencode") is None:
        return []
    base = Path(config_dir).expanduser() if config_dir is not None else opencode_config_dir()
    source = _plugin_source()
    target = _plugin_target(base)
    source_files = sorted(path for path in source.rglob("*") if path.is_file())
    pairs = [(path, target / path.relative_to(source)) for path in source_files]
    # Preflight every target before writing any file, avoiding a partial
    # installation when an operator has a conflicting custom plugin.
    check_no_symlink_parents(base, target)
    _check_target(source, target)
    for _, target_file in pairs:
        check_no_symlink_parents(base, target_file)

    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(dir=str(target.parent), prefix=".roxyllm-", suffix=".tmp"))
        try:
            for source_file, target_file in pairs:
                relative = target_file.relative_to(target)
                _copy_file(source_file, staging / relative)
            os.replace(staging, target)
        except Exception:
            shutil.rmtree(staging, ignore_errors=True)
            raise
    else:
        # An existing directory may be the result of an interrupted older
        # installation. Complete only missing/identical files; never overwrite
        # a differing custom file.
        for source_file, target_file in pairs:
            _copy_file(source_file, target_file)
    return [target_file for _, target_file in pairs]


def _target_is_complete(source: Path, target: Path) -> bool:
    if not target.is_dir() or target.is_symlink():
        return False
    for name in REQUIRED_PLUGIN_FILES:
        target_file = target / name
        if target_file.is_symlink() or not target_file.is_file():
            return False
        if target_file.read_bytes() != (source / name).read_bytes():
            return False
    return True


def ensure_opencode_plugin(config_dir: Path | None = None) -> list[Path]:
    """Install on first use only when the packaged plugin is absent or partial.

    This is the approved pip/pipx fallback: pip and pipx have no supported
    package-defined post-install hook, so the first RoxyLLM CLI invocation
    performs an idempotent best-effort installation when OpenCode is present.
    """
    if shutil.which("opencode") is None:
        return []
    base = Path(config_dir).expanduser() if config_dir is not None else opencode_config_dir()
    source = _plugin_source()
    target = _plugin_target(base)
    if _target_is_complete(source, target):
        return []
    return install_opencode_plugin(config_dir=base)
