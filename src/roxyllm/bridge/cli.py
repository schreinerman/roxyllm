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

Security notes (HARD-003):

- ``-t <token>`` puts the token in the process listing and shell history.
  Prefer ``--token-env VAR`` (the token never appears in argv). The token
  is never logged by this CLI in any mode.
- The CLI never prints request or response bodies; error log lines carry
  exception type names only.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import logging
import os
import sys
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx
from websockets.asyncio.client import connect as ws_connect
from websockets.exceptions import ConnectionClosed

from roxyllm.bridge.registry import RELAY_TIMEOUT

logger = logging.getLogger("roxyllm.bridge")

#: Seconds to wait for the proxy's hello_ok after connecting.
HELLO_ACK_TIMEOUT = 10.0

#: Reconnect backoff bounds (a bridge is a long-running service).
RECONNECT_MIN_DELAY = 1.0
RECONNECT_MAX_DELAY = 30.0

#: Upper bound for relayed frames (base64 chat bodies can be large; the
#: websockets default of 1 MiB would break image attachments).
MAX_FRAME_SIZE = 64 * 1024 * 1024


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
        timeout: float = RELAY_TIMEOUT,
    ) -> None:
        self.proxy_url = proxy_url
        self._token = token
        self.provider_url = provider_url.rstrip("/")
        self.name = name
        self._timeout = timeout
        self._provider_insecure = provider_insecure
        self._tasks: set[asyncio.Task] = set()
        self._send_lock = asyncio.Lock()
        self._http = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout),
            verify=not provider_insecure,
            follow_redirects=False,
        )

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
            logger.info("connected to %s; serving %s", self.proxy_url, self.provider_url)
            async for raw in ws:
                try:
                    message = json.loads(raw)
                except ValueError:
                    continue  # ignore malformed frames; never log content
                if isinstance(message, dict) and message.get("type") == "request":
                    self._spawn(self._handle_request(ws, message))
        return "ok"

    async def close(self) -> None:
        """Release the local provider HTTP client."""
        await self._http.aclose()

    # --- Internals ---------------------------------------------------------------

    def _spawn(self, coro: Any) -> None:
        """Run a coroutine as a task and keep a reference (tasks can be
        garbage-collected otherwise)."""
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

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
    timeout: float = RELAY_TIMEOUT,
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
        timeout=timeout,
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
        "-u", "--url", required=True, metavar="URL",
        help="proxy URL (http:// or https://; https gives the encrypted wss:// channel)",
    )
    token_group = parser.add_mutually_exclusive_group(required=True)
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
        "-p", "--provider-url", required=True, metavar="URL",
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
    parser.add_argument(
        "--timeout", type=float, default=RELAY_TIMEOUT,
        help=f"per-request timeout in seconds (default: {RELAY_TIMEOUT:g})",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the bridge CLI. Returns the process exit code."""
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    if args.token is not None:
        token = args.token.strip()
    else:
        value = os.environ.get(args.token_env or "", "")
        token = value.strip()
    if not token:
        print("error: the bridge token is empty", file=sys.stderr)
        return 1
    try:
        bridge_websocket_url(args.url)  # validate early (no token in the message)
        parts = urlsplit(args.provider_url.strip())
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise BridgeTokenError("the provider URL must start with http:// or https://")
    except BridgeTokenError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    try:
        return asyncio.run(
            run_bridge(
                proxy_url=args.url,
                token=token,
                provider_url=args.provider_url,
                name=args.name,
                provider_insecure=args.provider_insecure,
                timeout=args.timeout,
            )
        )
    except KeyboardInterrupt:
        logger.info("bridge stopped")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
