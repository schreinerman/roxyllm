"""Preview start/stop tests (REQ-007, Task #0013).

Proves:

- ``project/scripts/run-web-preview.py`` registers the ``roxyllm``
  module: it runs ``python -m roxyllm serve`` with the project data dir
  (``LLMPROXY_DATA_DIR`` under ``project/var/``, git-ignored) and waits
  for the Web UI at ``/webui`` (Task #0035; the root ``/`` - which the
  board opens - forwards there);
- starting the preview in the server context (``PREVIEW_PORT`` set)
  brings the proxy up: the health endpoint answers and the Web UI loads;
- stopping the script terminates the proxy process: the marker is
  removed and nothing listens on the port any more (no orphan).
"""

from __future__ import annotations

import importlib.util
import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest


# Layout-independent discovery (Task #0022): the suite runs both in the
# MAInu workspace (<repo>/project/tests/integration/) and in the standalone
# GitLab repo (<repo>/tests/integration/), so walk up to the ancestor that
# holds scripts/run-web-preview.py instead of hardcoding a depth.
def _find_script() -> Path:
    here = Path(__file__).resolve()
    for candidate in here.parents:
        script = candidate / "scripts" / "run-web-preview.py"
        if script.is_file():
            return script
    raise AssertionError("scripts/run-web-preview.py not found above the test file")


SCRIPT = _find_script()
PROJECT_ROOT = SCRIPT.parents[1]


def _load_preview_script():
    """Import run-web-preview.py (hyphenated name -> import by path)."""
    spec = importlib.util.spec_from_file_location("run_web_preview", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_roxyllm_module_registered():
    module = _load_preview_script()
    entry = module.MODULES["roxyllm"]
    # Task #0022: "dir" is layout-dependent ("project" in the MAInu
    # workspace, "." in the standalone repo) but must always resolve to
    # the project root that holds pyproject.toml.
    assert (module.ROOT / entry["dir"]).resolve() == PROJECT_ROOT
    command = entry["command"]
    assert "{python}" in command
    assert command[command.index("{python}") + 1: command.index("{python}") + 4] == [
        "-m",
        "roxyllm",
        "serve",
    ]
    assert "{host}" in command and "{port}" in command
    # Task #0016: the preview exposes ONE port, so the proxy runs in
    # shared-port mode (--web-port == --port). Task #0035: the Web UI is
    # served at /webui; / and /ui forward there.
    assert "--web-port" in command
    assert command[command.index("--web-port") + 1] == "{port}"
    # Readiness probe targets the served Web UI location (Task #0035;
    # the root / forwards to /webui - the board opens the base URL).
    assert entry["path"] == "/webui"
    # Isolated project data dir, git-ignored (var/ under the project root).
    data_dir = Path(entry["env"]["LLMPROXY_DATA_DIR"])
    assert data_dir == PROJECT_ROOT / "var" / "roxyllm"


def test_preview_starts_and_stops_proxy(tmp_path):
    port = _free_port()
    marker = tmp_path / "preview.marker"
    env = dict(os.environ)
    env["PREVIEW_PORT"] = str(port)
    env["PREVIEW_FILE"] = str(marker)
    proc = subprocess.Popen(
        [sys.executable, str(SCRIPT), "roxyllm"],
        cwd=PROJECT_ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        # The script writes the marker once the server answers on /webui.
        deadline = time.time() + 60
        while time.time() < deadline and not marker.exists():
            time.sleep(0.2)
        assert marker.exists(), "preview marker not written - server did not come up"
        info = json.loads(marker.read_text(encoding="utf-8"))
        assert info == {"module": "roxyllm", "port": port}

        # Health endpoint answers (unauthenticated liveness probe).
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as resp:
            assert resp.status == 200
            assert json.loads(resp.read()) == {"status": "ok"}
        # Web UI loads at its served location /webui (Task #0035) ...
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/webui", timeout=5) as resp:
            assert resp.status == 200
            assert b"<!doctype html" in resp.read().lower()
        # ... and at the base URL the board opens: / forwards to /webui
        # (urllib follows the 307, so the preview works unprefixed too).
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as resp:
            assert resp.status == 200
            assert b"<!doctype html" in resp.read().lower()
    finally:
        # Stop the preview exactly like the task board / MAInu Server does.
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=30)

    # The script removed its marker on shutdown.
    assert not marker.exists(), "preview marker not removed on stop"
    # No orphan left: nothing listens on the port any more.
    deadline = time.time() + 15
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                time.sleep(0.2)
        except OSError:
            break
    else:
        pytest.fail("proxy still listening after the preview was stopped")
