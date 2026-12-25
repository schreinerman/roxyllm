"""Download an opencode configuration through the RoxyLLM CLI (Task #0070).

The HTTP export already exists at ``GET /openconfig.json``. This module adds
the client-side command::

    roxyllm download opencode-config --url http://127.0.0.1:8000 \
        --key-env ROXYLLM_PROXY_KEY

The proxy key is read from an environment variable, stdin, or the
``ROXYLLM_PROXY_KEY`` environment variable; it is never accepted as an argv
value and is never printed. An existing target is copied to a dated backup
before the downloaded JSON replaces it atomically. The default target is the
OpenCode global configuration, ``$XDG_CONFIG_HOME/opencode/opencode.json`` or
``~/.config/opencode/opencode.json``. ``-f/--file`` selects another target.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import httpx

DEFAULT_PROXY_URL = "http://127.0.0.1:8000"
DEFAULT_KEY_ENV = "ROXYLLM_PROXY_KEY"


class DownloadError(Exception):
    """A download or config-file error that never contains key material."""


def default_openconfig_path() -> Path:
    """Return OpenCode's user-global opencode.json location."""
    config_home = os.environ.get("XDG_CONFIG_HOME", "").strip()
    base = Path(config_home).expanduser() if config_home else Path.home() / ".config"
    return base / "opencode" / "opencode.json"


def _proxy_endpoint(base_url: str) -> str:
    """Validate a proxy base URL and append the export path."""
    parts = urlsplit(base_url.strip())
    if (
        parts.scheme not in ("http", "https")
        or not parts.netloc
        or parts.username is not None
        or parts.password is not None
        or parts.query
        or parts.fragment
    ):
        raise DownloadError(
            "proxy URL must be an http(s) URL without credentials, query, or fragment"
        )
    path = parts.path.rstrip("/")
    if not path.endswith("/openconfig.json"):
        path += "/openconfig.json"
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def fetch_openconfig(
    base_url: str, api_key: str, *, client: httpx.Client | None = None
) -> dict:
    """Fetch and validate the JSON object from the authenticated export.

    ``client`` is an optional httpx client for tests or callers that manage
    their own connection pool. HTTP error bodies are deliberately ignored:
    they can contain credentials or other sensitive data (HARD-003).
    """
    if not api_key:
        raise DownloadError("proxy key must not be empty")
    endpoint = _proxy_endpoint(base_url)
    owns_client = client is None
    http_client = client or httpx.Client(timeout=30.0, follow_redirects=False)
    try:
        try:
            response = http_client.get(
                endpoint, headers={"Authorization": f"Bearer {api_key}"}
            )
        except httpx.HTTPError as exc:
            raise DownloadError(f"download failed ({type(exc).__name__})") from None
        if response.status_code != 200:
            raise DownloadError(f"download failed with HTTP {response.status_code}")
        try:
            document = response.json()
        except ValueError:
            raise DownloadError("download returned invalid JSON") from None
        if not isinstance(document, dict):
            raise DownloadError("download returned a JSON value, not an object")
        return document
    finally:
        if owns_client:
            http_client.close()


def _backup_path(target: Path, now: datetime | None) -> Path:
    """Return a unique dated backup path next to the target."""
    stamp = (now or datetime.now()).strftime("%Y-%m-%d-%H-%M-%S-%f")
    candidate = target.with_name(f"{target.name}-roxyllm-backup-{stamp}")
    counter = 1
    while candidate.exists():
        candidate = target.with_name(
            f"{target.name}-roxyllm-backup-{stamp}-{counter}"
        )
        counter += 1
    return candidate


def _atomic_write(target: Path, payload: str) -> None:
    """Write JSON atomically with owner-only permissions on POSIX."""
    temporary_name = ""
    try:
        descriptor, temporary_name = tempfile.mkstemp(
            dir=str(target.parent), prefix=f".{target.name}.", suffix=".tmp"
        )
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        if os.name == "posix":
            os.chmod(temporary_name, 0o600)
        os.replace(temporary_name, target)
    except OSError:
        if temporary_name:
            try:
                os.unlink(temporary_name)
            except OSError:
                pass
        raise DownloadError("cannot write the opencode config") from None


def write_openconfig(
    target: Path, document: dict, *, now: datetime | None = None
) -> tuple[Path | None, Path]:
    """Back up an existing target and atomically install ``document``.

    Returns ``(backup_path, target_path)``. ``backup_path`` is ``None`` when
    no target existed. Serialization happens before the backup so invalid
    input cannot cause a partial update.
    """
    try:
        payload = json.dumps(document, indent=2, sort_keys=True) + "\n"
    except (TypeError, ValueError):
        raise DownloadError("invalid opencode config document") from None

    target = Path(target).expanduser()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        raise DownloadError("cannot create the opencode config directory") from None

    backup: Path | None = None
    if target.exists():
        if not target.is_file():
            raise DownloadError("the opencode config target is not a file")
        backup = _backup_path(target, now)
        try:
            shutil.copy2(target, backup)
            if os.name == "posix":
                backup.chmod(0o600)
        except OSError:
            raise DownloadError("cannot back up the opencode config") from None

    _atomic_write(target, payload)
    return backup, target


def _read_api_key(args: argparse.Namespace) -> str:
    """Read the proxy key without putting it in argv or an error message."""
    if args.key_stdin:
        value = sys.stdin.readline().strip()
    elif args.key_env:
        value = os.environ.get(args.key_env, "").strip()
    else:
        value = os.environ.get(DEFAULT_KEY_ENV, "").strip()
    if not value:
        raise DownloadError(
            "provide the proxy key with --key-env VAR or --key-stdin "
            f"(or set {DEFAULT_KEY_ENV})"
        )
    return value


def _cmd_opencode_config(args: argparse.Namespace) -> int:
    document = fetch_openconfig(args.url, _read_api_key(args))
    target = Path(args.file).expanduser() if args.file else default_openconfig_path()
    backup, written = write_openconfig(target, document)
    print(f"downloaded opencode config to {written}")
    if backup is not None:
        print(f"backup: {backup}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Build the ``roxyllm download`` parser."""
    parser = argparse.ArgumentParser(
        prog="roxyllm download", description="Download RoxyLLM client configurations."
    )
    subcommands = parser.add_subparsers(dest="command", required=True)
    config = subcommands.add_parser(
        "opencode-config", help="download and install an OpenCode configuration"
    )
    config.add_argument(
        "-u",
        "--url",
        "--proxy-url",
        dest="url",
        default=os.environ.get("ROXYLLM_PROXY_URL", DEFAULT_PROXY_URL),
        help=f"proxy base URL (default: {DEFAULT_PROXY_URL})",
    )
    key_source = config.add_mutually_exclusive_group()
    key_source.add_argument(
        "--key-env",
        "--api-key-env",
        dest="key_env",
        metavar="VAR",
        help="read the proxy key from environment variable VAR",
    )
    key_source.add_argument(
        "--key-stdin",
        "--api-key-stdin",
        dest="key_stdin",
        action="store_true",
        help="read the proxy key from stdin (one line)",
    )
    config.add_argument(
        "-f",
        "--file",
        dest="file",
        help="target opencode.json path (default: OpenCode global config)",
    )
    config.set_defaults(func=_cmd_opencode_config)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the download CLI and return a process exit code."""
    args = list(sys.argv[1:] if argv is None else argv)
    namespace = build_parser().parse_args(args)
    try:
        return int(namespace.func(namespace))
    except (DownloadError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
