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


def test_llmproxy_module_registered():
    module = _load_preview_script()
    entry = module.MODULES["llmproxy"]
    # Task #0022: "dir" is layout-dependent ("project" in the MAInu
    # workspace, "." in the standalone repo) but must always resolve to
    # the project root that holds pyproject.toml.
    assert (module.ROOT / entry["dir"]).resolve() == PROJECT_ROOT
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
    # Isolated project data dir, git-ignored (var/ under the project root).
    data_dir = Path(entry["env"]["LLMPROXY_DATA_DIR"])
    assert data_dir == PROJECT_ROOT / "var" / "llmproxy"


def test_preview_starts_and_stops_proxy(tmp_path):
    port = _free_port()
    marker = tmp_path / "preview.marker"
    env = dict(os.environ)
    env["PREVIEW_PORT"] = str(port)
    env["PREVIEW_FILE"] = str(marker)
    proc = subprocess.Popen(
        [sys.executable, str(SCRIPT), "llmproxy"],
        cwd=PROJECT_ROOT,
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
