"""Rotate or invalidate the current proxy key through the RoxyLLM CLI.

The current key is read from an environment variable or stdin, never from
argv. Rotation returns the new key once. With ``--update-opencode``, the CLI
also replaces only matching ``apiKey`` values in an existing opencode.json;
all other settings are preserved. ``-f/--file`` selects that JSON file.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import httpx

from roxyllm.download_cli import (
    DEFAULT_KEY_ENV,
    DEFAULT_PROXY_URL,
    DownloadError,
    default_openconfig_path,
    write_openconfig,
)


class ApiKeyError(Exception):
    """An API key operation or opencode update error without key material."""


def _endpoint(base_url: str, operation: str) -> str:
    """Build a versioned proxy endpoint from a validated base URL."""
    parts = urlsplit(base_url.strip())
    if (
        parts.scheme not in ("http", "https")
        or not parts.netloc
        or parts.username is not None
        or parts.password is not None
        or parts.query
        or parts.fragment
    ):
        raise ApiKeyError(
            "proxy URL must be an http(s) URL without credentials, query, or fragment"
        )
    path = parts.path.rstrip("/")
    if path.endswith("/v1"):
        path += operation
    else:
        path += "/v1" + operation
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def _send(
    method: str,
    base_url: str,
    api_key: str,
    operation: str,
    expected_status: int,
    *,
    client: httpx.Client | None,
) -> httpx.Response:
    """Send one authenticated request without exposing response bodies."""
    if not api_key:
        raise ApiKeyError("proxy key must not be empty")
    owns_client = client is None
    http_client = client or httpx.Client(timeout=30.0, follow_redirects=False)
    try:
        try:
            response = http_client.request(
                method,
                _endpoint(base_url, operation),
                headers={"Authorization": f"Bearer {api_key}"},
            )
        except httpx.HTTPError as exc:
            raise ApiKeyError(f"request failed ({type(exc).__name__})") from None
        if response.status_code != expected_status:
            raise ApiKeyError(f"request failed with HTTP {response.status_code}")
        return response
    finally:
        if owns_client:
            http_client.close()


def rotate_api_key(
    base_url: str, api_key: str, *, client: httpx.Client | None = None
) -> str:
    """Rotate the current key and return the new plaintext key once."""
    response = _send(
        "POST",
        base_url,
        api_key,
        "/apikey/rotate",
        200,
        client=client,
    )
    try:
        document = response.json()
    except ValueError:
        raise ApiKeyError("rotation returned invalid JSON") from None
    if not isinstance(document, dict) or not isinstance(document.get("api_key"), str):
        raise ApiKeyError("rotation returned an invalid response")
    new_key = document["api_key"]
    if not new_key:
        raise ApiKeyError("rotation returned an empty key")
    return new_key


def invalidate_api_key(
    base_url: str, api_key: str, *, client: httpx.Client | None = None
) -> None:
    """Invalidate the current key through the authenticated HTTP API."""
    _send(
        "DELETE",
        base_url,
        api_key,
        "/apikey",
        204,
        client=client,
    )


def _replace_api_key_values(value: object, old_key: str, new_key: str | None) -> int:
    """Replace matching apiKey values recursively and return the match count."""
    count = 0
    if isinstance(value, dict):
        for key, child in value.items():
            if key == "apiKey" and isinstance(child, str) and child == old_key:
                if new_key is not None:
                    value[key] = new_key
                count += 1
            else:
                count += _replace_api_key_values(child, old_key, new_key)
    elif isinstance(value, list):
        for child in value:
            count += _replace_api_key_values(child, old_key, new_key)
    return count


def replace_opencode_api_key(document: dict, old_key: str, new_key: str) -> int:
    """Replace only old-key ``apiKey`` values, preserving every other value."""
    if not old_key or not new_key:
        raise ApiKeyError("old and new proxy keys must not be empty")
    return _replace_api_key_values(document, old_key, new_key)


def _load_opencode_for_update(target: Path, old_key: str) -> dict:
    """Read and preflight an opencode file before rotating the server key."""
    try:
        with target.open("r", encoding="utf-8") as handle:
            document = json.load(handle)
    except FileNotFoundError:
        raise ApiKeyError("opencode config file does not exist") from None
    except (OSError, json.JSONDecodeError):
        raise ApiKeyError("cannot read a valid opencode config file") from None
    if not isinstance(document, dict):
        raise ApiKeyError("opencode config must contain a JSON object")
    if _replace_api_key_values(document, old_key, None) == 0:
        raise ApiKeyError("old API key not found in opencode config")
    return document


def _read_api_key(args: argparse.Namespace) -> str:
    """Read the current key without putting it in argv or an error message."""
    if args.key_stdin:
        value = sys.stdin.readline().strip()
    elif args.key_env:
        value = os.environ.get(args.key_env, "").strip()
    else:
        value = os.environ.get(DEFAULT_KEY_ENV, "").strip()
    if not value:
        raise ApiKeyError(
            "provide the proxy key with --key-env VAR or --key-stdin "
            f"(or set {DEFAULT_KEY_ENV})"
        )
    return value


def _cmd_rotate(args: argparse.Namespace) -> int:
    old_key = _read_api_key(args)
    target = Path(args.file).expanduser() if args.file else default_openconfig_path()
    document = _load_opencode_for_update(target, old_key) if args.update_opencode else None

    new_key = rotate_api_key(args.url, old_key)
    # Deliver the key even if the subsequent local file update fails.
    print(new_key)
    if document is not None:
        replace_opencode_api_key(document, old_key, new_key)
        backup, written = write_openconfig(target, document)
        print(f"updated opencode config to {written}", file=sys.stderr)
        if backup is not None:
            print(f"backup: {backup}", file=sys.stderr)
    return 0


def _cmd_invalidate(args: argparse.Namespace) -> int:
    invalidate_api_key(args.url, _read_api_key(args))
    print("API key invalidated")
    return 0


def _add_connection_options(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "-u",
        "--url",
        "--proxy-url",
        dest="url",
        default=os.environ.get("ROXYLLM_PROXY_URL", DEFAULT_PROXY_URL),
        help=f"proxy base URL (default: {DEFAULT_PROXY_URL})",
    )
    key_source = command.add_mutually_exclusive_group()
    key_source.add_argument(
        "--key-env",
        "--api-key-env",
        dest="key_env",
        metavar="VAR",
        help="read the current proxy key from environment variable VAR",
    )
    key_source.add_argument(
        "--key-stdin",
        "--api-key-stdin",
        dest="key_stdin",
        action="store_true",
        help="read the current proxy key from stdin (one line)",
    )


def build_parser() -> argparse.ArgumentParser:
    """Build the ``roxyllm apikey`` parser."""
    parser = argparse.ArgumentParser(
        prog="roxyllm apikey", description="Rotate or invalidate the current proxy key."
    )
    subcommands = parser.add_subparsers(dest="command", required=True)

    rotate = subcommands.add_parser("rotate", help="rotate the current proxy key")
    _add_connection_options(rotate)
    rotate.add_argument(
        "--update-opencode",
        action="store_true",
        help="replace the old key in opencode.json after rotation",
    )
    rotate.add_argument(
        "-f",
        "--file",
        dest="file",
        help="opencode.json path used with --update-opencode",
    )
    rotate.set_defaults(func=_cmd_rotate)

    invalidate = subcommands.add_parser(
        "invalidate", help="invalidate the current proxy key"
    )
    _add_connection_options(invalidate)
    invalidate.set_defaults(func=_cmd_invalidate)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the API key CLI and return a process exit code."""
    args = list(sys.argv[1:] if argv is None else argv)
    namespace = build_parser().parse_args(args)
    try:
        return int(namespace.func(namespace))
    except (ApiKeyError, DownloadError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
