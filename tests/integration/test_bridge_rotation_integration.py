"""Real-socket verification of automatic bridge token rotation (Task #0089)."""

from __future__ import annotations

import asyncio
import json
import socket
import threading
import time
from pathlib import Path

import uvicorn

from roxyllm.bridge.cli import run_bridge
from roxyllm.bridge.service import BridgeService, bridge_provider_id
from roxyllm.proxy.server import create_app
from roxyllm.storage.store import ConfigStore, SecretsStore


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _wait_until(predicate, timeout: float, message: str) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.05)
    raise AssertionError(message)


def test_interval_rotation_updates_config_and_reconnects(tmp_path: Path) -> None:
    proxy_dir = tmp_path / "proxy-data"
    config = ConfigStore(directory=proxy_dir)
    secrets = SecretsStore(directory=proxy_dir)
    app = create_app(config=config, secrets=secrets, management_token="management-0089")
    service = BridgeService(config)
    record, old_token = service.create_token(label="rotation-test")
    provider_id = bridge_provider_id(record.token_id)
    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    )
    server_thread = threading.Thread(target=server.run, daemon=True)
    server_thread.start()
    _wait_until(lambda: server.started, 15, "the proxy server did not start")

    bridge_config = tmp_path / "bridge.json"
    bridge_config.write_text(
        json.dumps(
            {
                "proxy_url": f"http://127.0.0.1:{port}",
                "token": old_token,
                "provider_url": "http://127.0.0.1:9",
                "rotation_interval": 0.2,
            }
        ),
        encoding="utf-8",
    )
    stop = threading.Event()
    exit_codes: dict[str, int] = {}

    def _run_bridge() -> None:
        exit_codes["value"] = asyncio.run(
            run_bridge(
                proxy_url=f"http://127.0.0.1:{port}",
                token=old_token,
                provider_url="http://127.0.0.1:9",
                rotation_interval=0.2,
                config_path=str(bridge_config),
                should_stop=stop.is_set,
            )
        )

    bridge_thread = threading.Thread(target=_run_bridge, daemon=True)
    bridge_thread.start()
    try:
        _wait_until(
            lambda: config.get_provider(provider_id) is not None,
            15,
            "the bridge did not connect",
        )

        def rotated() -> bool:
            document = json.loads(bridge_config.read_text(encoding="utf-8"))
            token = document.get("token")
            return (
                isinstance(token, str)
                and token != old_token
                and service.authenticate(token) is not None
            )

        _wait_until(rotated, 15, "the interval did not rotate the bridge token")
        document = json.loads(bridge_config.read_text(encoding="utf-8"))
        rotated_token = document["token"]
        assert service.authenticate(old_token) is None
        assert service.authenticate(rotated_token).token_id == record.token_id  # type: ignore[union-attr]
        assert config.get_provider(provider_id) is not None

        first_connection = app.state.bridge_registry.get_for_token(record.token_id)
        assert first_connection is not None
        app.state.bridge_registry.disconnect(record.token_id)
        _wait_until(
            lambda: app.state.bridge_registry.get_for_token(record.token_id) is not None
            and app.state.bridge_registry.get_for_token(record.token_id) is not first_connection,
            15,
            "the bridge did not reconnect with the rotated token",
        )
        assert json.loads(bridge_config.read_text(encoding="utf-8"))["token"] == rotated_token
        assert service.authenticate(rotated_token).token_id == record.token_id  # type: ignore[union-attr]
    finally:
        stop.set()
        app.state.bridge_registry.disconnect(record.token_id)
        bridge_thread.join(timeout=10)
        server.should_exit = True
        server_thread.join(timeout=10)
    assert not bridge_thread.is_alive()
    assert not server_thread.is_alive()
