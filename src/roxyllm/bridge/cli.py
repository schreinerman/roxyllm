"""roxyllm bridge CLI (Task #0026; formerly ``llm-proxy-bridge``, Task #0015).

Bridges a LOCAL LLM provider into the RoxyLLM proxy: the CLI runs next to
the local provider (laptop, home server, ...), connects OUTBOUND to the
proxy over a WebSocket (``wss://`` when the proxy URL is https - the
channel is encrypted in transit), authenticates with the one-time bridge
token and relays the proxy's provider requests (model list, chat
completions) to the local provider.

Usage (the ``bridge`` subcommand of the single ``roxyllm`` CLI)::

    roxyllm bridge -u <proxy-url> -t <token> -p <local-provider-url>

Example::

    roxyllm bridge -u https://proxy.example.com -t <bridge-token> -p https://127.0.0.1:8000/

Config file and daemon mode (Task #0034)::

    # write a config file from all parameters, then run it as a daemon
    roxyllm bridge -w bridge.json -u https://proxy.example.com \
        --token-env ROXYLLM_BRIDGE_TOKEN -p http://127.0.0.1:8000/
    roxyllm bridge -c bridge.json -d

``-c/--config PATH`` reads a bridge config JSON file (all parameters);
command-line options override the file's values. ``-w/--write-config PATH``
writes the effective config (all parameters) to a JSON file and exits -
environment-based credentials are written as env var NAMES (the values are
NOT read, so the file can be written from any shell), value-based ones as
plaintext (file mode 0600, warning on stderr). ``-d/--daemon``
daemonizes the bridge (background); the log goes to ``--daemon-log PATH``
(default ``./roxyllm-bridge.log``).

If the local provider requires an API key (Task #0033), add
``--provider-key-env LOCAL_PROVIDER_KEY`` (preferred) or
``--provider-key <key>``.

If the LOCAL provider requires an API key (Task #0033), pass it with
``--provider-key-env VAR`` (preferred) or ``--provider-key KEY``; the
bridge then sends ``Authorization: Bearer <key>`` on every relayed
request. The key stays on the bridge machine - it never crosses the
WebSocket tunnel, is never stored by the proxy, and is never logged.

Security notes (HARD-003):

- ``-t <token>`` puts the token in the process listing and shell history.
  Prefer ``--token-env VAR`` (the token never appears in argv). The token
  is never logged by this CLI in any mode.
- ``--provider-key KEY`` puts the provider key in argv the same way -
  prefer ``--provider-key-env VAR``. The provider key is never logged.
- The CLI never prints request or response bodies; error log lines carry
  exception type names only.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import logging
import math
import os
import select
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx
from websockets.asyncio.client import connect as ws_connect
from websockets.exceptions import ConnectionClosed

from roxyllm.bridge.registry import RELAY_TIMEOUT
from roxyllm.bridge.service import generate_bridge_token

logger = logging.getLogger("roxyllm.bridge")

#: Seconds to wait for the proxy's hello_ok after connecting.
HELLO_ACK_TIMEOUT = 10.0

#: Seconds to wait for a token rotation acknowledgement.
ROTATION_ACK_TIMEOUT = 10.0

#: Reconnect backoff bounds (a bridge is a long-running service).
RECONNECT_MIN_DELAY = 1.0
RECONNECT_MAX_DELAY = 30.0

#: Upper bound for relayed frames (base64 chat bodies can be large; the
#: websockets default of 1 MiB would break image attachments).
MAX_FRAME_SIZE = 64 * 1024 * 1024

#: Default daemon log file name, relative to the current working directory
#: (Task #0034; override with ``--daemon-log PATH``).
DAEMON_LOG_NAME = "roxyllm-bridge.log"

#: Keys allowed in a bridge config JSON file (Task #0034). Unknown keys
#: are rejected so typos cannot silently disable a setting.
CONFIG_KEYS = (
    "proxy_url",
    "token",
    "token_env",
    "provider_url",
    "name",
    "provider_insecure",
    "provider_key",
    "provider_key_env",
    "timeout",
    "rotation_interval",
)

#: Config keys that must hold a string value.
CONFIG_STRING_KEYS = (
    "proxy_url",
    "token",
    "token_env",
    "provider_url",
    "name",
    "provider_key",
    "provider_key_env",
)


class BridgeTokenError(Exception):
    """Bridge CLI configuration error (never contains the token)."""


def bridge_websocket_url(proxy_url: str) -> str:
    """Derive the bridge WebSocket URL from the proxy URL.

    ``http`` -> ``ws``, ``https`` -> ``wss`` (the encrypted channel); any
    path prefix of the proxy URL is preserved (the proxy can run behind a
    reverse proxy or a preview path prefix).
    """
    parts = urlsplit(proxy_url.strip())
    if parts.scheme == "https":
        scheme = "wss"
    elif parts.scheme == "http":
        scheme = "ws"
    else:
        raise BridgeTokenError("the proxy URL must start with http:// or https://")
    if not parts.netloc:
        raise BridgeTokenError("the proxy URL must contain a host")
    path = (parts.path or "").rstrip("/") + "/bridge"
    return urlunsplit((scheme, parts.netloc, path, "", ""))


class BridgeClient:
    """One bridge session: connect, authenticate, relay until closed.

    ``run_once`` returns the session outcome: ``"ok"`` (the proxy closed
    the connection), ``"unauthorized"`` (the token was rejected - retrying
    is pointless) or ``"error"`` (transport failure - the caller may
    reconnect).
    """

    def __init__(
        self,
        *,
        proxy_url: str,
        token: str,
        provider_url: str,
        name: str = "",
        provider_insecure: bool = False,
        provider_key: str = "",
        timeout: float = RELAY_TIMEOUT,
        rotation_interval: float = 0.0,
        config_path: str | Path | None = None,
        token_env: str | None = None,
    ) -> None:
        self.proxy_url = proxy_url
        self._token = token
        self.provider_url = provider_url.rstrip("/")
        self.name = name
        self._timeout = timeout
        self._provider_insecure = provider_insecure
        # Operator-supplied key for the LOCAL provider (Task #0033). It is
        # used ONLY as the Authorization header of relayed requests - never
        # sent to the proxy, never stored, never logged (HARD-003).
        self._provider_key = provider_key
        self.rotation_interval = rotation_interval
        self.config_path = Path(config_path) if config_path is not None else None
        self._token_env = token_env
        self._rotation_response: asyncio.Future[dict] | None = None
        self._previous_token: str | None = None
        self._previous_token_env: str | None = None
        self._tasks: set[asyncio.Task] = set()
        self._send_lock = asyncio.Lock()
        self._http = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout),
            verify=not provider_insecure,
            follow_redirects=False,
        )

    @property
    def rotation_enabled(self) -> bool:
        """Whether this client has a config-backed rotation schedule."""
        return self.config_path is not None and self.rotation_interval > 0

    async def run_once(self) -> str:
        """Run one connection session; see the class docstring."""
        ws_url = bridge_websocket_url(self.proxy_url)
        async with ws_connect(ws_url, max_size=MAX_FRAME_SIZE) as ws:
            await ws.send(
                json.dumps(
                    {
                        "type": "hello",
                        "token": self._token,
                        "provider_url": self.provider_url,
                        "name": self.name,
                    }
                )
            )
            try:
                ack = json.loads(await asyncio.wait_for(ws.recv(), timeout=HELLO_ACK_TIMEOUT))
            except TimeoutError:
                return "error"
            except ConnectionClosed as exc:
                # The proxy closed during the hello (bad token / bad hello).
                return "unauthorized" if _close_code(exc) == 4401 else "error"
            if not isinstance(ack, dict) or ack.get("type") != "hello_ok":
                return "error"
            # The current token was accepted. Any earlier fallback is no
            # longer needed, including after an unconfirmed rotation.
            self._previous_token = None
            self._previous_token_env = None
            logger.info("connected to %s; serving %s", self.proxy_url, self.provider_url)
            rotation_task = None
            if self.rotation_enabled:
                rotation_task = self._spawn(self._rotation_loop(ws))
            try:
                async for raw in ws:
                    try:
                        message = json.loads(raw)
                    except ValueError:
                        continue  # ignore malformed frames; never log content
                    if not isinstance(message, dict):
                        continue
                    if message.get("type") in ("token_rotated", "rotation_error"):
                        response = self._rotation_response
                        if response is not None and not response.done():
                            response.set_result(message)
                        continue
                    if message.get("type") == "request":
                        self._spawn(self._handle_request(ws, message))
            finally:
                if rotation_task is not None:
                    rotation_task.cancel()
                    await asyncio.gather(rotation_task, return_exceptions=True)
        return "ok"

    async def close(self) -> None:
        """Release the local provider HTTP client."""
        await self._http.aclose()

    # --- Internals ---------------------------------------------------------------

    def _spawn(self, coro: Any) -> asyncio.Task:
        """Run a coroutine as a task and keep a reference (tasks can be
        garbage-collected otherwise)."""
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def _rotation_loop(self, ws: Any) -> None:
        """Rotate at the configured interval until the connection ends."""
        while True:
            await asyncio.sleep(self.rotation_interval)
            await self._rotate_once(ws)

    async def _rotate_once(self, ws: Any) -> None:
        """Update the config first, then rotate on the authenticated socket."""
        if not self.rotation_enabled or self.config_path is None:
            return
        if self._previous_token is not None:
            # A config write already happened, but the server has not
            # confirmed this rotation. Wait for reconnect/fallback instead
            # of overwriting the only known previous credential.
            return
        old_token = self._token
        old_env = self._token_env
        new_token = generate_bridge_token()
        try:
            update_bridge_config_token(self.config_path, new_token)
        except BridgeTokenError:
            # The server is still unchanged when the local write fails.
            logger.error("bridge token rotation skipped: config update failed")
            return

        self._previous_token = old_token
        self._previous_token_env = old_env
        response = asyncio.get_running_loop().create_future()
        self._rotation_response = response
        try:
            await ws.send(json.dumps({"type": "rotate_token", "token": new_token}))
            message = await asyncio.wait_for(response, timeout=ROTATION_ACK_TIMEOUT)
        except asyncio.CancelledError:
            # The config already contains the new token. Use it on reconnect;
            # the previous token remains available as a one-time fallback.
            self._token = new_token
            self._token_env = None
            raise
        except Exception as exc:
            self._token = new_token
            self._token_env = None
            logger.warning(
                "bridge token rotation was not confirmed: %s", type(exc).__name__
            )
            return
        finally:
            if self._rotation_response is response:
                self._rotation_response = None

        if message.get("type") == "token_rotated":
            self._token = new_token
            self._token_env = None
            self._previous_token = None
            self._previous_token_env = None
            logger.info("bridge token rotated")
            return

        # An explicit rotation_error means the server kept the old hash.
        # Restore the original credential form (including token_env).
        try:
            update_bridge_config_token(
                self.config_path,
                None if old_env is not None else old_token,
                token_env=old_env,
            )
        except BridgeTokenError:
            self._token = new_token
            self._token_env = None
            self._previous_token = old_token
            self._previous_token_env = old_env
            logger.error("bridge token rotation rollback failed")
            return
        self._token = old_token
        self._token_env = old_env
        self._previous_token = None
        self._previous_token_env = None
        logger.error("bridge token rotation rejected")

    def consume_rotation_fallback(self) -> bool:
        """Use the previous token once after an unconfirmed rotation."""
        previous = self._previous_token
        if previous is None or previous == self._token:
            return False
        previous_env = self._previous_token_env
        self._token = previous
        self._token_env = previous_env
        self._previous_token = None
        self._previous_token_env = None
        if self.config_path is not None:
            try:
                update_bridge_config_token(
                    self.config_path,
                    None if previous_env is not None else previous,
                    token_env=previous_env,
                )
            except BridgeTokenError:
                logger.error("cannot restore the previous bridge config token")
        return True

    async def _handle_request(self, ws: Any, message: dict) -> None:
        """Forward one relayed request to the local provider and answer."""
        request_id = str(message.get("request_id", ""))
        method = str(message.get("method", "POST"))
        path = str(message.get("path", "/"))
        # Plain concatenation (like the proxy forwarder): a provider URL
        # with a path prefix keeps it (httpx base_url merging would drop).
        url = f"{self.provider_url}{path}"
        raw_body = message.get("body")
        body = base64.b64decode(raw_body) if isinstance(raw_body, str) and raw_body else None
        try:
            headers = {"content-type": "application/json"} if body else {}
            if self._provider_key:
                # The LOCAL provider's own key (Task #0033) - the only
                # credential the bridge ever adds to a relayed request.
                headers["authorization"] = f"Bearer {self._provider_key}"
            response = await self._http.request(method, url, content=body, headers=headers)
            frame = {
                "type": "response",
                "request_id": request_id,
                "status": response.status_code,
                "content_type": response.headers.get("content-type", "application/json"),
                "body": base64.b64encode(response.content).decode("ascii"),
            }
        except Exception as exc:
            # Exception TYPE only - never response bodies or frame content
            # (HARD-003). The proxy maps the error frame to 502.
            logger.warning("local provider request failed: %s", type(exc).__name__)
            frame = {"type": "error", "request_id": request_id, "detail": type(exc).__name__}
        async with self._send_lock:
            await ws.send(json.dumps(frame))


def _close_code(exc: BaseException) -> int | None:
    """The close code of a ``ConnectionClosed`` (works across websockets versions).

    The received close frame lives in ``rcvd`` (websockets >= 14 asyncio
    implementation); older/legacy releases used ``rcvd_close`` (sometimes a
    ``(code, reason)`` tuple). Never assume one API shape.
    """
    close = getattr(exc, "rcvd", None)
    if close is None:
        close = getattr(exc, "rcvd_close", None)
    code = getattr(close, "code", None)
    if isinstance(code, int):
        return code
    if isinstance(close, (tuple, list)) and close and isinstance(close[0], int):
        return close[0]
    return None


async def run_bridge(
    *,
    proxy_url: str,
    token: str,
    provider_url: str,
    name: str = "",
    provider_insecure: bool = False,
    provider_key: str = "",
    timeout: float = RELAY_TIMEOUT,
    rotation_interval: float = 0.0,
    config_path: str | Path | None = None,
    token_env: str | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> int:
    """Run the bridge until stopped, reconnecting with exponential backoff.

    Returns the process exit code: 0 when the bridge stops cleanly (or is
    told to stop), 1 when the proxy rejected the token (retrying with the
    same token cannot help).
    """
    client = BridgeClient(
        proxy_url=proxy_url,
        token=token,
        provider_url=provider_url,
        name=name,
        provider_insecure=provider_insecure,
        provider_key=provider_key,
        timeout=timeout,
        rotation_interval=rotation_interval,
        config_path=config_path,
        token_env=token_env,
    )
    delay = RECONNECT_MIN_DELAY
    try:
        while True:
            if should_stop is not None and should_stop():
                return 0
            try:
                outcome = await client.run_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                # Type name only - the token never travels in URLs or logs.
                logger.warning("bridge connection failed: %s", type(exc).__name__)
                outcome = "error"
            if outcome == "unauthorized":
                if client.consume_rotation_fallback():
                    logger.info("retrying with the previous bridge token")
                    delay = RECONNECT_MIN_DELAY
                    continue
                logger.error("the proxy rejected the bridge token - not retrying")
                return 1
            if outcome == "ok":
                logger.info("the proxy closed the bridge connection")
            if should_stop is not None and should_stop():
                return 0
            logger.info("reconnecting in %.0fs", delay)
            await asyncio.sleep(delay)
            delay = min(delay * 2, RECONNECT_MAX_DELAY)
    finally:
        await client.close()


def build_parser() -> argparse.ArgumentParser:
    """Build the roxyllm bridge CLI parser."""
    parser = argparse.ArgumentParser(
        prog="roxyllm bridge",
        description=(
            "Bridge a local LLM provider into the RoxyLLM proxy: connect to "
            "the proxy with a bridge token and forward its provider "
            "requests to the local provider."
        ),
    )
    parser.add_argument(
        "-u", "--url", metavar="URL",
        help="proxy URL (http:// or https://; https gives the encrypted wss:// channel)",
    )
    # -u / the token / -p are conditionally required: they may also come
    # from a config file (-c/--config), so resolve_settings validates them
    # after merging CLI flags and file values (Task #0034).
    token_group = parser.add_mutually_exclusive_group()
    token_group.add_argument(
        "-t", "--token", metavar="TOKEN",
        help=(
            "the bridge token (visible in the process listing and shell "
            "history - prefer --token-env)"
        ),
    )
    token_group.add_argument(
        "--token-env", metavar="VAR",
        help="read the bridge token from environment variable VAR (recommended)",
    )
    parser.add_argument(
        "-p", "--provider-url", metavar="URL",
        help="the LOCAL provider URL the bridge serves (http:// or https://)",
    )
    parser.add_argument(
        "--name", default="", metavar="NAME",
        help="display name of the bridged provider (default: the token label)",
    )
    parser.add_argument(
        "--provider-insecure", action="store_true",
        help="do not verify the TLS certificate of the LOCAL provider "
             "(self-signed certificates only; the proxy connection stays verified)",
    )
    provider_key_group = parser.add_mutually_exclusive_group()
    provider_key_group.add_argument(
        "--provider-key", metavar="KEY",
        help=(
            "API key for the LOCAL provider (sent as 'Authorization: Bearer'; "
            "visible in the process listing and shell history - prefer "
            "--provider-key-env)"
        ),
    )
    provider_key_group.add_argument(
        "--provider-key-env", metavar="VAR",
        help="read the LOCAL provider API key from environment variable VAR (recommended)",
    )
    parser.add_argument(
        "--timeout", type=float, default=None, metavar="SECONDS",
        help=f"per-request timeout in seconds (default: {RELAY_TIMEOUT:g})",
    )
    parser.add_argument(
        "--rotation-interval", type=float, default=None, metavar="SECONDS",
        help="automatic bridge token rotation interval in seconds; 0 disables it "
             "(config-file rotation only)",
    )
    parser.add_argument(
        "-c", "--config", metavar="PATH",
        help="bridge config JSON file; command-line options override its values "
             "(Task #0034)",
    )
    parser.add_argument(
        "-w", "--write-config", metavar="PATH",
        help="write the effective config (all parameters) to the JSON file PATH "
             "and exit (Task #0034; env-based credentials are written as env var "
             "names, file mode 0600)",
    )
    parser.add_argument(
        "-d", "--daemon", action="store_true",
        help="daemonize: run the bridge in the background (Task #0034)",
    )
    parser.add_argument(
        "--daemon-log", metavar="PATH",
        help=f"log file of the daemonized bridge (default: ./{DAEMON_LOG_NAME})",
    )
    parser.add_argument(
        "--daemon-child", action="store_true", help=argparse.SUPPRESS,
    )
    return parser


def _resolve_credential(
    *,
    value: str | None,
    env_name: str | None,
    config_value: str | None,
    config_env: str | None,
    what: str,
    allow_absent: bool = False,
    resolve_env: bool = True,
) -> tuple[str, str | None]:
    """Resolve one credential from CLI flags and config file values.

    Precedence: CLI value, CLI env var name, config value, config env var
    name. Returns ``(resolved value, env var name when the value came from
    the environment, else None)``. Raises ``BridgeTokenError`` with
    messages that NEVER contain the credential itself (HARD-003).
    ``allow_absent=True`` returns ``("", None)`` when no source is given
    (optional credentials such as the local provider key).
    ``resolve_env=False`` records the env var NAME without reading it -
    used by ``-w/--write-config`` so a config file can be written from any
    shell (the daemon resolves the value when it starts).
    """
    if value is not None:
        resolved = value.strip()
        if not resolved:
            raise BridgeTokenError(f"the {what} is empty")
        return resolved, None
    if env_name:
        if not resolve_env:
            return "", env_name
        resolved = os.environ.get(env_name, "").strip()
        if not resolved:
            raise BridgeTokenError(
                f"the {what} environment variable {env_name} is unset or empty"
            )
        return resolved, env_name
    if config_value is not None:
        resolved = config_value.strip()
        if not resolved:
            raise BridgeTokenError(f"the {what} in the config file is empty")
        return resolved, None
    if config_env:
        if not resolve_env:
            return "", config_env
        resolved = os.environ.get(config_env, "").strip()
        if not resolved:
            raise BridgeTokenError(
                f"the {what} environment variable {config_env} is unset or empty"
            )
        return resolved, config_env
    if allow_absent:
        return "", None
    raise BridgeTokenError(f"missing {what}: pass the flag or set it in the config file")


def resolve_provider_key(provider_key: str | None, provider_key_env: str | None) -> str:
    """Resolve the LOCAL provider key from the CLI flags (Task #0033).

    Returns the key (possibly empty when neither flag was given). Raises
    ``BridgeTokenError`` with a message that NEVER contains the key when
    the flag value or the environment variable is empty.
    """
    key, _ = _resolve_credential(
        value=provider_key,
        env_name=provider_key_env,
        config_value=None,
        config_env=None,
        what="provider key",
        allow_absent=True,
    )
    return key


@dataclass(frozen=True)
class BridgeSettings:
    """The effective bridge configuration: CLI flags merged with the
    config file values (Task #0034)."""

    proxy_url: str
    provider_url: str
    token: str
    token_env: str | None = None  # env var name when the token came from the environment
    name: str = ""
    provider_insecure: bool = False
    provider_key: str = ""
    provider_key_env: str | None = None  # env var name when the key came from the environment
    timeout: float = RELAY_TIMEOUT
    rotation_interval: float = 0.0


def _rotation_interval(value: object) -> float:
    """Validate a rotation interval in seconds without accepting booleans."""
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value < 0
    ):
        raise BridgeTokenError(
            "the bridge config key 'rotation_interval' must be a finite number "
            "greater than or equal to 0"
        )
    return float(value)


def load_bridge_config(path: str | Path) -> dict[str, Any]:
    """Load and validate a bridge config JSON file (Task #0034).

    Rejects unknown keys (typos cannot silently disable a setting), wrong
    value types, and the mutually exclusive ``token``/``token_env`` and
    ``provider_key``/``provider_key_env`` pairs. Error messages never
    contain credential values (HARD-003).
    """
    path = Path(path)
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise BridgeTokenError(
            f"cannot read the bridge config file {path}: {exc.strerror or exc}"
        ) from exc
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise BridgeTokenError(
            f"the bridge config file {path} is not valid JSON: {exc}"
        ) from exc
    if not isinstance(data, dict):
        raise BridgeTokenError(f"the bridge config file {path} must contain a JSON object")
    unknown = sorted(set(data) - set(CONFIG_KEYS))
    if unknown:
        raise BridgeTokenError(
            f"unknown key(s) in the bridge config file {path}: {', '.join(unknown)} "
            f"(allowed: {', '.join(CONFIG_KEYS)})"
        )
    for key in CONFIG_STRING_KEYS:
        if key in data and not isinstance(data[key], str):
            raise BridgeTokenError(f"the bridge config key '{key}' must be a string")
    if "provider_insecure" in data and not isinstance(data["provider_insecure"], bool):
        raise BridgeTokenError("the bridge config key 'provider_insecure' must be a boolean")
    if "timeout" in data:
        timeout = data["timeout"]
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
            raise BridgeTokenError(
                "the bridge config key 'timeout' must be a number greater than 0"
            )
    if "rotation_interval" in data:
        _rotation_interval(data["rotation_interval"])
    if "token" in data and "token_env" in data:
        raise BridgeTokenError(
            "the bridge config must not contain both 'token' and 'token_env'"
        )
    if "provider_key" in data and "provider_key_env" in data:
        raise BridgeTokenError(
            "the bridge config must not contain both 'provider_key' and 'provider_key_env'"
        )
    return data


def resolve_settings(
    args: argparse.Namespace, config: dict[str, Any], *, resolve_env: bool = True
) -> BridgeSettings:
    """Merge CLI arguments and config file values into the effective
    bridge settings (Task #0034).

    Command-line values win over config file values. Missing required
    values raise ``BridgeTokenError`` with messages that never contain
    credentials (HARD-003). ``resolve_env=False`` records env-based
    credentials as names without reading them (``-w/--write-config``).
    """
    proxy_url = (args.url or config.get("proxy_url") or "").strip()
    if not proxy_url:
        raise BridgeTokenError(
            "missing proxy URL: pass -u URL or set 'proxy_url' in the config file"
        )
    bridge_websocket_url(proxy_url)  # validates the scheme/host (raises BridgeTokenError)

    provider_url = (args.provider_url or config.get("provider_url") or "").strip()
    if not provider_url:
        raise BridgeTokenError(
            "missing provider URL: pass -p URL or set 'provider_url' in the config file"
        )
    parts = urlsplit(provider_url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise BridgeTokenError("the provider URL must start with http:// or https://")

    token, token_env = _resolve_credential(
        value=args.token,
        env_name=args.token_env,
        config_value=config.get("token"),
        config_env=config.get("token_env"),
        what="bridge token",
        resolve_env=resolve_env,
    )
    provider_key, provider_key_env = _resolve_credential(
        value=args.provider_key,
        env_name=args.provider_key_env,
        config_value=config.get("provider_key"),
        config_env=config.get("provider_key_env"),
        what="provider key",
        allow_absent=True,
        resolve_env=resolve_env,
    )

    timeout = args.timeout
    if timeout is None:
        timeout = float(config.get("timeout", RELAY_TIMEOUT))
        if timeout <= 0:
            raise BridgeTokenError("the timeout must be greater than 0")

    cli_rotation_interval = getattr(args, "rotation_interval", None)
    rotation_interval = _rotation_interval(
        cli_rotation_interval
        if cli_rotation_interval is not None
        else config.get("rotation_interval", 0.0)
    )

    return BridgeSettings(
        proxy_url=proxy_url,
        provider_url=provider_url,
        token=token,
        token_env=token_env,
        name=(args.name or config.get("name") or "").strip(),
        provider_insecure=bool(args.provider_insecure or config.get("provider_insecure", False)),
        timeout=float(timeout),
        rotation_interval=rotation_interval,
        provider_key=provider_key,
        provider_key_env=provider_key_env,
    )


def write_bridge_config(path: str | Path, settings: BridgeSettings) -> None:
    """Write the effective bridge settings as a JSON config file (Task #0034).

    The file is created/truncated with mode ``0600`` (owner only, like the
    SecretsStore). Environment-sourced credentials are written as env var
    NAMES; value-sourced ones as plaintext - the latter triggers a warning
    on stderr that never echoes the credential itself (HARD-003).
    """
    path = Path(path)
    document: dict[str, Any] = {"proxy_url": settings.proxy_url}
    if settings.token_env is not None:
        document["token_env"] = settings.token_env
    else:
        document["token"] = settings.token
    document["provider_url"] = settings.provider_url
    if settings.name:
        document["name"] = settings.name
    if settings.provider_insecure:
        document["provider_insecure"] = True
    if settings.provider_key or settings.provider_key_env:
        if settings.provider_key_env is not None:
            document["provider_key_env"] = settings.provider_key_env
        else:
            document["provider_key"] = settings.provider_key
    document["timeout"] = settings.timeout
    document["rotation_interval"] = settings.rotation_interval
    text = json.dumps(document, indent=2) + "\n"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.chmod(path, 0o600)  # in case the file already existed with a broader mode
    plaintext = []
    if settings.token_env is None:
        plaintext.append("the bridge token")
    if settings.provider_key and settings.provider_key_env is None:
        plaintext.append("the local provider key")
    if plaintext:
        print(
            "warning: the config file contains "
            + " and ".join(plaintext)
            + " in plaintext (file mode 0600); prefer --token-env / --provider-key-env",
            file=sys.stderr,
        )


def _atomic_write_bridge_config(path: Path, document: dict[str, Any]) -> None:
    """Write a config document atomically with owner-only permissions."""
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(document, handle, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        if os.name == "posix":
            os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def update_bridge_config_token(
    path: str | Path, token: str | None, *, token_env: str | None = None
) -> None:
    """Atomically replace the bridge credential in an existing config file.

    Exactly one of ``token`` and ``token_env`` must be supplied. Rotation from
    an environment-based config writes the new plaintext token with mode 0600
    and removes ``token_env``; passing the old environment name restores that
    form during rollback. Other settings are preserved. Errors never contain
    credential material (HARD-003).
    """
    path = Path(path)
    if token_env is None:
        if not isinstance(token, str) or not token.strip():
            raise BridgeTokenError("a non-empty bridge token is required")
        new_token = token
        new_env = None
    else:
        if token is not None or not token_env.strip():
            raise BridgeTokenError("exactly one bridge token source is required")
        new_token = None
        new_env = token_env.strip()
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise BridgeTokenError("cannot read a valid bridge config file") from None
    if not isinstance(document, dict):
        raise BridgeTokenError("the bridge config file must contain a JSON object")
    if new_env is None:
        document.pop("token_env", None)
        document["token"] = new_token
    else:
        document.pop("token", None)
        document["token_env"] = new_env
    try:
        _atomic_write_bridge_config(path, document)
    except (OSError, TypeError, ValueError):
        raise BridgeTokenError("cannot update the bridge config file") from None


def _posix_detach(log_path: Path) -> None:
    """Detach into the background with the classic double fork (POSIX).

    The calling process never returns: the parent reports the daemon PID
    and exits 0; the daemon child (its own session, stdio redirected to
    ``log_path``, umask 0o077) falls through and runs the bridge.
    """
    log_fd = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    pipe_r, pipe_w = os.pipe()
    try:
        pid = os.fork()
    except OSError:
        os.close(pipe_r)
        os.close(pipe_w)
        os.close(log_fd)
        raise
    if pid > 0:
        # Parent: collect the daemon PID, reap the intermediate child, report.
        os.close(pipe_w)
        daemon_pid = 0
        try:
            if select.select([pipe_r], [], [], 5.0)[0]:
                data = os.read(pipe_r, 16)
                if data.isdigit():
                    daemon_pid = int(data)
        finally:
            os.close(pipe_r)
        os.waitpid(pid, 0)
        print(
            f"bridge daemon started (pid {daemon_pid or 'unknown'}); log: {log_path}",
            file=sys.stderr,
        )
        os._exit(0)
    # First child.
    os.close(pipe_r)
    try:
        os.setsid()
        pid = os.fork()
    except OSError:
        try:
            os.write(pipe_w, b"0")
        except OSError:
            pass
        os.close(pipe_w)
        os._exit(1)
    if pid > 0:
        # Intermediate child: report the daemon PID, exit.
        os.write(pipe_w, str(pid).encode("ascii"))
        os.close(pipe_w)
        os._exit(0)
    # Daemon child: fully detached, stdio to the log file.
    os.close(pipe_w)
    os.chdir(os.sep)
    os.umask(0o077)
    for fd in (0, 1, 2):
        if fd != log_fd:
            os.dup2(log_fd, fd)
    if log_fd > 2:
        os.close(log_fd)


def _windows_detach(argv: list[str], log_path: Path) -> None:
    """Spawn a detached background process (Windows; ``os.fork`` is
    unavailable there): re-exec this CLI with ``--daemon-child`` and
    stdio redirected to ``log_path``. The parent never returns.
    """
    creationflags = 0
    for flag in ("DETACHED_PROCESS", "CREATE_NEW_PROCESS_GROUP"):
        creationflags |= getattr(subprocess, flag, 0)
    with open(log_path, "ab", buffering=0) as log:
        subprocess.Popen(
            [sys.executable, "-m", "roxyllm.bridge", *argv, "--daemon-child"],
            creationflags=creationflags,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            close_fds=True,
        )
    print(f"bridge daemon started; log: {log_path}", file=sys.stderr)
    os._exit(0)


def main(argv: list[str] | None = None) -> int:
    """Run the bridge CLI. Returns the process exit code."""
    argv = list(sys.argv[1:] if argv is None else argv)
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        config = load_bridge_config(args.config) if args.config else {}
        # -w/--write-config records env-based credentials as NAMES without
        # reading them (the config file can be written from any shell).
        settings = resolve_settings(args, config, resolve_env=not args.write_config)
    except BridgeTokenError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args.write_config:
        try:
            write_bridge_config(args.write_config, settings)
        except OSError as exc:
            print(f"error: cannot write the config file: {exc.strerror or exc}", file=sys.stderr)
            return 1
        print(f"bridge config written to {args.write_config}")
        return 0
    if args.daemon and not args.daemon_child:
        log_path = Path(args.daemon_log) if args.daemon_log else Path.cwd() / DAEMON_LOG_NAME
        try:
            if sys.platform == "win32":
                _windows_detach(argv, log_path)  # the parent never returns
            else:
                _posix_detach(log_path)  # the daemon child falls through
        except OSError as exc:
            print(
                f"error: cannot start the bridge daemon: {exc.strerror or exc}",
                file=sys.stderr,
            )
            return 1
    config_rotation = (
        args.config if args.token is None and args.token_env is None else None
    )
    try:
        return asyncio.run(
            run_bridge(
                proxy_url=settings.proxy_url,
                token=settings.token,
                provider_url=settings.provider_url,
                name=settings.name,
                provider_insecure=settings.provider_insecure,
                provider_key=settings.provider_key,
                timeout=settings.timeout,
                rotation_interval=settings.rotation_interval,
                config_path=config_rotation,
                token_env=settings.token_env if config_rotation else None,
            )
        )
    except KeyboardInterrupt:
        logger.info("bridge stopped")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
