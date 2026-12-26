from __future__ import annotations

import pytest
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.testclient import TestClient
from starlette.responses import JSONResponse

from roxyllm.proxy.network import (
    NetworkAllowlist,
    NetworkAllowlistMiddleware,
    parse_allowed_hostnames,
    parse_allowed_ips,
)


def test_empty_allowlist_accepts_any_host_and_client_ip() -> None:
    policy = NetworkAllowlist()

    assert policy.allows("any.example:8000", "192.0.2.1") is True


def test_allowed_hostname_ignores_case_and_port() -> None:
    policy = NetworkAllowlist(allowed_hostnames=parse_allowed_hostnames(["Example.COM"]))

    assert policy.allows("example.com:8000", "192.0.2.1") is True


def test_disallowed_hostname_is_rejected() -> None:
    policy = NetworkAllowlist(allowed_hostnames=parse_allowed_hostnames(["example.com"]))

    assert policy.allows("other.example", "192.0.2.1") is False


def test_allowed_client_ip_is_accepted() -> None:
    policy = NetworkAllowlist(allowed_ips=parse_allowed_ips(["192.0.2.10"]))

    assert policy.allows("any.example", "192.0.2.10") is True


def test_disallowed_client_ip_is_rejected() -> None:
    policy = NetworkAllowlist(allowed_ips=parse_allowed_ips(["192.0.2.10"]))

    assert policy.allows("any.example", "192.0.2.11") is False


def test_invalid_client_ip_is_rejected_at_configuration_boundary() -> None:
    with pytest.raises(ValueError, match="192.0.2.999"):
        parse_allowed_ips(["192.0.2.999"])


def _app(*, allowed_hostnames: tuple[str, ...] = ()) -> FastAPI:
    app = FastAPI()

    @app.get("/health")
    def health() -> JSONResponse:
        return JSONResponse({"status": "ok"})

    @app.websocket("/bridge")
    async def bridge(websocket: WebSocket) -> None:
        await websocket.accept()
        await websocket.close()

    app.add_middleware(
        NetworkAllowlistMiddleware,
        allowed_hostnames=allowed_hostnames,
    )
    return app


def test_http_middleware_rejects_disallowed_hostname() -> None:
    client = TestClient(_app(allowed_hostnames=("example.com",)))

    response = client.get("/health", headers={"host": "other.example"})

    assert response.status_code == 403
    assert response.json() == {"detail": "Forbidden"}


def test_websocket_middleware_rejects_disallowed_hostname() -> None:
    client = TestClient(_app(allowed_hostnames=("example.com",)))

    with client.websocket_connect("/bridge", headers={"host": "other.example"}) as websocket:
        with pytest.raises(WebSocketDisconnect) as exc_info:
            websocket.receive_text()

    assert exc_info.value.code == 4403
