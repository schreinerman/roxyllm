"""Dual-server serve tests (Task #0016) - real process, real ports.

Proves the CLI end to end:

- SPLIT-PORT mode (``--port`` != ``--web-port``): the PROXY surface runs
  on the proxy port (client endpoints, no Web UI routes) and the WEB
  INTERFACE on the web port (Web UI at /, /ui, /webui + management API,
  no client endpoints); stopping the process frees both ports;
- SHARED-PORT mode (``--web-port`` == ``--port``): ONE server serves the
  full surface with the Web UI additionally at /webui;
- a busy web port fails the command cleanly (no half-running proxy).
"""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest


# Layout-independent project root (Task #0022): MAInu workspace
# (<repo>/project/tests/integration/) or standalone GitLab repo
# (<repo>/tests/integration/) - walk up to pyproject.toml.
def _find_project_root() -> Path:
    here = Path(__file__).resolve()
    for candidate in here.parents:
        if (candidate / "pyproject.toml").is_file():
            return candidate
    raise AssertionError("project root (pyproject.toml) not found above the test file")


PROJECT_ROOT = _find_project_root()


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _status(url: str) -> int:
    """HTTP status of url, or -1 when nothing answers (connection error)."""
    try:
        with urllib.request.urlopen(url, timeout=3) as resp:
            return resp.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except OSError:
        return -1


def _wait_health(port: int, timeout: float = 60.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if _status(f"http://127.0.0.1:{port}/health") == 200:
            return True
        time.sleep(0.2)
    return False


def _serve_env(tmp_path: Path) -> dict[str, str]:
    env = dict(os.environ)
    # Isolated data dir (STD-001): the test never touches real config.
    env["LLMPROXY_DATA_DIR"] = str(tmp_path / "llmproxy-data")
    # No management token: the web interface must stay locked (401s).
    env.pop("LLMPROXY_MANAGEMENT_TOKEN", None)
    return env


def _run_serve(args: list[str], tmp_path: Path) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-m", "llmproxy", "serve", *args],
        cwd=PROJECT_ROOT,
        env=_serve_env(tmp_path),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def test_split_port_serve(tmp_path: Path) -> None:
    proxy_port = _free_port()
    web_port = _free_port()
    proc = _run_serve(
        [
            "--host", "127.0.0.1",
            "--port", str(proxy_port),
            "--web-host", "127.0.0.1",
            "--web-port", str(web_port),
        ],
        tmp_path,
    )
    try:
        assert _wait_health(proxy_port), "proxy port did not come up"
        assert _wait_health(web_port), "web port did not come up"

        # PROXY port: client surface, protected; NO web interface routes.
        assert _status(f"http://127.0.0.1:{proxy_port}/health") == 200
        assert _status(f"http://127.0.0.1:{proxy_port}/v1/models") == 401
        assert _status(f"http://127.0.0.1:{proxy_port}/openconfig.json") == 401
        assert _status(f"http://127.0.0.1:{proxy_port}/") == 404
        assert _status(f"http://127.0.0.1:{proxy_port}/ui") == 404
        assert _status(f"http://127.0.0.1:{proxy_port}/webui") == 404
        assert _status(f"http://127.0.0.1:{proxy_port}/api/v1/providers") == 404

        # WEB port: operator surface; NO client endpoints.
        assert _status(f"http://127.0.0.1:{web_port}/health") == 200
        for path in ("/", "/ui", "/webui"):
            with urllib.request.urlopen(
                f"http://127.0.0.1:{web_port}{path}", timeout=5
            ) as resp:
                assert resp.status == 200
                assert b"<!doctype html" in resp.read().lower()
        assert _status(f"http://127.0.0.1:{web_port}/api/v1/providers") == 401
        assert _status(f"http://127.0.0.1:{web_port}/v1/models") == 404
        assert _status(f"http://127.0.0.1:{web_port}/openconfig.json") == 401
    finally:
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=30)

    # Both ports are free again (no orphan listener).
    deadline = time.time() + 15
    while time.time() < deadline:
        busy = False
        for port in (proxy_port, web_port):
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=1):
                    busy = True
            except OSError:
                pass
        if not busy:
            break
        time.sleep(0.2)
    else:
        pytest.fail("a serve port is still listening after SIGTERM")


def test_shared_port_serve(tmp_path: Path) -> None:
    """--web-port == --port: ONE server, full surface, Web UI at /webui."""
    port = _free_port()
    proc = _run_serve(
        ["--host", "127.0.0.1", "--port", str(port), "--web-port", str(port)],
        tmp_path,
    )
    try:
        assert _wait_health(port), "server did not come up"
        assert _status(f"http://127.0.0.1:{port}/health") == 200
        for path in ("/", "/ui", "/webui"):
            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}{path}", timeout=5
            ) as resp:
                assert resp.status == 200
                assert b"<!doctype html" in resp.read().lower()
        # The full surface is intact on the single port.
        assert _status(f"http://127.0.0.1:{port}/v1/models") == 401
        assert _status(f"http://127.0.0.1:{port}/api/v1/providers") == 401
    finally:
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=30)


def test_busy_web_port_fails_cleanly(tmp_path: Path) -> None:
    """No silent half-start (STD-001): a taken web port fails the command
    BEFORE the proxy starts - neither port answers afterwards."""
    proxy_port = _free_port()
    busy = socket.socket()
    busy.bind(("127.0.0.1", 0))
    busy.listen(1)
    web_port = busy.getsockname()[1]
    try:
        proc = _run_serve(
            ["--host", "127.0.0.1", "--port", str(proxy_port),
             "--web-port", str(web_port)],
            tmp_path,
        )
        # The command must exit quickly with an error (pre-bind check).
        deadline = time.time() + 30
        while time.time() < deadline and proc.poll() is None:
            time.sleep(0.2)
        assert proc.poll() is not None, "serve kept running despite the busy web port"
        assert proc.returncode == 1
        # The proxy must NOT be running alone.
        assert _status(f"http://127.0.0.1:{proxy_port}/health") == -1
    finally:
        busy.close()


def test_default_ports_documented() -> None:
    """The task defaults: proxy 8000, web 80 (help text of serve)."""
    result = subprocess.run(
        [sys.executable, "-m", "llmproxy", "serve", "--help"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0
    # argparse may wrap the help text; compare on normalized whitespace.
    help_text = " ".join(result.stdout.split())
    assert "--web-port" in help_text
    assert "default: 80" in help_text
    assert "default: 8000" in help_text
