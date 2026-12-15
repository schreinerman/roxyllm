"""Preview start/stop tests (REQ-007, Task #0013).

Proves:

- ``project/scripts/run-web-preview.py`` registers the ``llmproxy``
  module: it runs ``python -m llmproxy serve`` with the project data dir
  (``LLMPROXY_DATA_DIR`` under ``project/var/``, git-ignored) and waits
  for the Web UI at ``/ui``;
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

# <repo root>/project/tests/integration/<this file>
REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPO_ROOT / "project" / "scripts" / "run-web-preview.py"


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


def test_llmproxy_module_registered():
    module = _load_preview_script()
    entry = module.MODULES["llmproxy"]
    assert entry["dir"] == "project"
    command = entry["command"]
    assert "{python}" in command
    assert command[command.index("{python}") + 1: command.index("{python}") + 4] == [
        "-m",
        "llmproxy",
        "serve",
    ]
    assert "{host}" in command and "{port}" in command
    # Task #0016: the preview exposes ONE port, so the proxy runs in
    # shared-port mode (--web-port == --port; Web UI at /webui, /ui and /).
    assert "--web-port" in command
    assert command[command.index("--web-port") + 1] == "{port}"
    # Readiness probe targets the Web UI (the root path is not routed).
    assert entry["path"] == "/ui"
    # Isolated project data dir, git-ignored (project/var/).
    data_dir = Path(entry["env"]["LLMPROXY_DATA_DIR"])
    assert data_dir == module.ROOT / "project" / "var" / "llmproxy"


def test_preview_starts_and_stops_proxy(tmp_path):
    port = _free_port()
    marker = tmp_path / "preview.marker"
    env = dict(os.environ)
    env["PREVIEW_PORT"] = str(port)
    env["PREVIEW_FILE"] = str(marker)
    proc = subprocess.Popen(
        [sys.executable, str(SCRIPT), "llmproxy"],
        cwd=REPO_ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        # The script writes the marker once the server answers on /ui.
        deadline = time.time() + 60
        while time.time() < deadline and not marker.exists():
            time.sleep(0.2)
        assert marker.exists(), "preview marker not written - server did not come up"
        info = json.loads(marker.read_text(encoding="utf-8"))
        assert info == {"module": "llmproxy", "port": port}

        # Health endpoint answers (unauthenticated liveness probe).
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as resp:
            assert resp.status == 200
            assert json.loads(resp.read()) == {"status": "ok"}
        # Web UI loads.
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/ui", timeout=5) as resp:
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
