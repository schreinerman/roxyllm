"""Dual-server serve tests (Task #0016, Task #0035) - real process, real ports.

Proves the CLI end to end:

- SPLIT-PORT mode (``--port`` != ``--web-port``): the PROXY surface runs
  on the proxy port (client endpoints, no Web UI routes) and the WEB
  INTERFACE on the web port (Web UI at / and /ui, /webui forwards to /,
  management API, no client endpoints); stopping the process frees both
  ports;
- SHARED-PORT mode (``--web-port`` == ``--port``): ONE server serves the
  full surface; the Web UI is served at /webui while / and /ui forward
  there (Task #0035);
- the ports come from the ENVIRONMENT (LLMPROXY_PORT / LLMPROXY_WEB_PORT
  - Task #0035, the environment-file port assignment);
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


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse to follow redirects so 3xx answers stay visible (Task #0035)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: N802
        return None


_NO_REDIRECT_OPENER = urllib.request.build_opener(_NoRedirect)


def _nofollow(url: str) -> tuple[int, str | None]:
    """(status, Location) of url WITHOUT following redirects; (-1, None)
    when nothing answers."""
    try:
        with _NO_REDIRECT_OPENER.open(url, timeout=3) as resp:
            return resp.status, None
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers.get("Location")
    except OSError:
        return -1, None


def _wait_health(port: int, timeout: float = 60.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if _status(f"http://127.0.0.1:{port}/health") == 200:
            return True
        time.sleep(0.2)
    return False


def _serve_env(tmp_path: Path, **overrides: str) -> dict[str, str]:
    env = dict(os.environ)
    # Isolated data dir (STD-001): the test never touches real config.
    env["LLMPROXY_DATA_DIR"] = str(tmp_path / "roxyllm-data")
    # No management token: the web interface must stay locked (401s).
    env.pop("LLMPROXY_MANAGEMENT_TOKEN", None)
    # Task #0035: the port variables must not leak in from the host shell -
    # CLI-flag tests set their own ports, environment tests set these.
    env.pop("LLMPROXY_PORT", None)
    env.pop("LLMPROXY_WEB_PORT", None)
    env.update(overrides)
    return env


def _run_serve(args: list[str], tmp_path: Path) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-m", "roxyllm", "serve", *args],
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
        # Task #0035: the UI is served at / and /ui on the web interface.
        for path in ("/", "/ui"):
            with urllib.request.urlopen(
                f"http://127.0.0.1:{web_port}{path}", timeout=5
            ) as resp:
                assert resp.status == 200
                assert b"<!doctype html" in resp.read().lower()
        # Task #0035: /webui forwards back to the root.
        code, location = _nofollow(f"http://127.0.0.1:{web_port}/webui")
        assert code == 307
        assert location == "/"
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
    """--web-port == --port: ONE server, full surface; the Web UI is
    served at /webui and / + /ui forward there (Task #0035)."""
    port = _free_port()
    proc = _run_serve(
        ["--host", "127.0.0.1", "--port", str(port), "--web-port", str(port)],
        tmp_path,
    )
    try:
        assert _wait_health(port), "server did not come up"
        assert _status(f"http://127.0.0.1:{port}/health") == 200
        # Task #0035: / and /ui forward to /webui (RELATIVE Location -
        # the forward survives a path-prefixing preview proxy).
        for path in ("/", "/ui"):
            code, location = _nofollow(f"http://127.0.0.1:{port}{path}")
            assert code == 307, path
            assert location == "webui", path
        # The dedicated location serves the page; following / lands there.
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/webui", timeout=5) as resp:
            assert resp.status == 200
            assert b"<!doctype html" in resp.read().lower()
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as resp:
            assert resp.status == 200
            assert b"<!doctype html" in resp.read().lower()
        # The full surface is intact on the single port.
        assert _status(f"http://127.0.0.1:{port}/v1/models") == 401
        assert _status(f"http://127.0.0.1:{port}/api/v1/providers") == 401
    finally:
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=30)


def test_serve_ports_from_environment(tmp_path: Path) -> None:
    """Task #0035: the bind ports come from the ENVIRONMENT (the
    environment-file assignment) - no CLI port flags. Different
    LLMPROXY_PORT / LLMPROXY_WEB_PORT -> split-port mode on those ports;
    equal ports -> shared-port mode with the Web UI at /webui."""
    proxy_port = _free_port()
    web_port = _free_port()
    # No CLI port flags: the ports come from the environment only.
    proc = subprocess.Popen(
        [sys.executable, "-m", "roxyllm", "serve", "--host", "127.0.0.1"],
        cwd=PROJECT_ROOT,
        env=_serve_env(
            tmp_path,
            LLMPROXY_PORT=str(proxy_port),
            LLMPROXY_WEB_PORT=str(web_port),
        ),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        assert _wait_health(proxy_port), "proxy port (from env) did not come up"
        assert _wait_health(web_port), "web port (from env) did not come up"
        # Split-port routing on the environment-assigned ports.
        assert _status(f"http://127.0.0.1:{proxy_port}/v1/models") == 401
        assert _status(f"http://127.0.0.1:{proxy_port}/webui") == 404
        with urllib.request.urlopen(f"http://127.0.0.1:{web_port}/", timeout=5) as resp:
            assert resp.status == 200
            assert b"<!doctype html" in resp.read().lower()
        code, location = _nofollow(f"http://127.0.0.1:{web_port}/webui")
        assert code == 307 and location == "/"
    finally:
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=30)

    # Equal environment ports -> ONE server in shared-port mode.
    shared_port = _free_port()
    proc = subprocess.Popen(
        [sys.executable, "-m", "roxyllm", "serve", "--host", "127.0.0.1"],
        cwd=PROJECT_ROOT,
        env=_serve_env(
            tmp_path,
            LLMPROXY_PORT=str(shared_port),
            LLMPROXY_WEB_PORT=str(shared_port),
        ),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        assert _wait_health(shared_port), "shared-port server did not come up"
        code, location = _nofollow(f"http://127.0.0.1:{shared_port}/")
        assert code == 307 and location == "webui"
        with urllib.request.urlopen(
            f"http://127.0.0.1:{shared_port}/webui", timeout=5
        ) as resp:
            assert resp.status == 200
            assert b"<!doctype html" in resp.read().lower()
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
        [sys.executable, "-m", "roxyllm", "serve", "--help"],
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
