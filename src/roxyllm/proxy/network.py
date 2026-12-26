"""Optional HTTP Host and client-IP allowlists for all server surfaces."""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Iterable

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

_HOST_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_PORT = re.compile(r"^\d{1,5}$")


def _items(values: Iterable[str] | str | None) -> list[str]:
    if values is None:
        return []
    raw_values = values.split(",") if isinstance(values, str) else values
    return [item.strip() for value in raw_values for item in value.split(",") if item.strip()]


def normalize_host(value: str | None) -> str:
    """Return a lowercase host without a port, or raise ValueError."""
    if value is None:
        raise ValueError("missing host")
    host = value.strip().lower()
    if not host:
        raise ValueError("empty host")

    if host.startswith("["):
        closing = host.find("]")
        if closing < 0:
            raise ValueError(f"invalid host: {value}")
        address = host[1:closing]
        remainder = host[closing + 1 :]
        if remainder:
            if not remainder.startswith(":") or not _PORT.fullmatch(remainder[1:]):
                raise ValueError(f"invalid host: {value}")
            if not 1 <= int(remainder[1:]) <= 65535:
                raise ValueError(f"invalid host: {value}")
        try:
            return str(ipaddress.ip_address(address))
        except ValueError as exc:
            raise ValueError(f"invalid host: {value}") from exc

    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        pass

    if host.count(":") == 1:
        name, port = host.rsplit(":", 1)
        if _PORT.fullmatch(port):
            if not 1 <= int(port) <= 65535:
                raise ValueError(f"invalid host: {value}")
            host = name

    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        pass

    host = host.rstrip(".")
    if not host or len(host) > 253 or any(
        not _HOST_LABEL.fullmatch(label) for label in host.split(".")
    ):
        raise ValueError(f"invalid host: {value}")
    return host


def parse_allowed_hostnames(values: Iterable[str] | str | None) -> tuple[str, ...]:
    """Validate and normalize a comma-separated or iterable hostname list."""
    normalized = []
    for value in _items(values):
        try:
            normalized.append(normalize_host(value))
        except ValueError as exc:
            raise ValueError(f"invalid allowed hostname: {value}") from exc
    return tuple(dict.fromkeys(normalized))


def parse_allowed_ips(values: Iterable[str] | str | None) -> tuple[str, ...]:
    """Validate and normalize a comma-separated or iterable client-IP list."""
    normalized = []
    for value in _items(values):
        try:
            normalized.append(str(ipaddress.ip_address(value)))
        except ValueError as exc:
            raise ValueError(f"invalid allowed IP address: {value}") from exc
    return tuple(dict.fromkeys(normalized))


class NetworkAllowlist:
    """Exact allowlist policy; empty lists preserve allow-all behavior."""

    def __init__(
        self,
        *,
        allowed_hostnames: Iterable[str] | str | None = None,
        allowed_ips: Iterable[str] | str | None = None,
    ) -> None:
        self.allowed_hostnames = frozenset(parse_allowed_hostnames(allowed_hostnames))
        self.allowed_ips = frozenset(parse_allowed_ips(allowed_ips))

    def allows(self, host: str | None, client_ip: str | None) -> bool:
        """Return whether a request host and client IP satisfy both lists."""
        if self.allowed_hostnames:
            try:
                if normalize_host(host) not in self.allowed_hostnames:
                    return False
            except ValueError:
                return False
        if self.allowed_ips:
            try:
                if str(ipaddress.ip_address(client_ip or "")) not in self.allowed_ips:
                    return False
            except ValueError:
                return False
        return True


class NetworkAllowlistMiddleware:
    """Reject disallowed HTTP and WebSocket requests before route handling."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        allowed_hostnames: Iterable[str] | str | None = None,
        allowed_ips: Iterable[str] | str | None = None,
    ) -> None:
        self.app = app
        self.policy = NetworkAllowlist(
            allowed_hostnames=allowed_hostnames,
            allowed_ips=allowed_ips,
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in {"http", "websocket"}:
            await self.app(scope, receive, send)
            return

        headers = {
            key.decode("latin-1").lower(): value.decode("latin-1")
            for key, value in scope.get("headers", [])
        }
        client = scope.get("client")
        allowed = self.policy.allows(
            headers.get("host") or headers.get(":authority"),
            client[0] if client else None,
        )
        if allowed:
            await self.app(scope, receive, send)
            return

        if scope["type"] == "http":
            response = JSONResponse({"detail": "Forbidden"}, status_code=403)
            await response(scope, receive, send)
        else:
            # Uvicorn turns a pre-accept websocket.close into an HTTP 403
            # handshake response. Accept first so clients receive the
            # application close code instead; no route or bridge token is
            # invoked for a rejected connection.
            await send({"type": "websocket.accept"})
            await send({"type": "websocket.close", "code": 4403, "reason": "Forbidden"})
