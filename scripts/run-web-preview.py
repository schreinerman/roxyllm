#!/usr/bin/env python3
"""Web preview launcher for this project.

Seeded by .install/install.sh from MAInu/templates/scripts/ (empty MODULES);
/mainu-preview-web fills MODULES on the first real preview. This script is
the single source of truth for how each module of this project serves its
website - once it exists, previews are started by running it, never by
re-deriving the launch command.
The MAInu Server starts a preview container per module that runs:

    python3 project/scripts/run-web-preview.py <module>

Usage:
    python3 run-web-preview.py                 # the only module (error if several)
    python3 run-web-preview.py <module>        # start the preview of a module
    python3 run-web-preview.py --list-modules  # print module names, one per line

Contexts (selected by environment):
    PREVIEW_PORT set   -> bind 0.0.0.0:$PREVIEW_PORT, run in the foreground
                          (MAInu Server preview container / task session).
                          PREVIEW_FILE (task sessions): marker written once
                          the server is up, removed on exit.
    PREVIEW_PORT unset -> local: free port on 127.0.0.1, run in the
                          background, print the URL.

MODULES: module name (lower-case letters, digits, hyphens) ->
    {"dir": <folder relative to the repo root>,
     "command": [argv, ...],   # {port}, {host} and {python} are replaced
     optional:
     "path": <landing path the preview opens and waits for, default "/">,
     "env":  {key: value} extra environment for the module process,
             overriding the inherited environment}

Serve only the app folder (never the repo root, .env files or secrets) and
use relative asset URLs so the site works under the MAInu Server path prefix.
"""

import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

START_TIMEOUT_SECONDS = 120


def _find_project_root() -> Path:
    """Nearest ancestor holding the project's pyproject.toml. Works in both
    layouts (Task #0022): MAInu workspace <repo>/project/scripts/... and
    standalone GitLab repo <repo>/scripts/... ."""
    here = Path(__file__).resolve()
    for candidate in here.parents:
        if (candidate / "pyproject.toml").is_file():
            return candidate
    return here.parents[1]


def _find_repo_root(project_root: Path) -> Path:
    """Git root at or above the project root: the MAInu workspace repo root
    (project lives in <repo>/project) or the standalone repo root itself."""
    for candidate in (project_root, *project_root.parents):
        if (candidate / ".git").exists():
            return candidate
    return project_root


PROJECT_ROOT = _find_project_root()
ROOT = _find_repo_root(PROJECT_ROOT)


def project_python() -> str:
    """Interpreter that can run the project's package: the project virtual
    environment when it exists (POSIX and Windows layouts), else this
    interpreter (e.g. when the preview runs inside the project venv)."""
    for rel in (".venv/bin/python", ".venv/Scripts/python.exe"):
        candidate = PROJECT_ROOT / rel
        if candidate.exists():
            return str(candidate)
    return sys.executable


# One entry per previewable part/module of this project.
MODULES = {
    # roxyllm itself (REQ-007): the preview exposes ONE port, so the
    # proxy runs in SHARED-PORT mode (Task #0016: --web-port == --port -
    # one server serves the full surface). Task #0035 (port routing): the
    # Web UI is served at /webui; the root / (which the board opens - the
    # board ignores the "path" key, Task #0013) and /ui FORWARD there
    # (307, relative Location - the forward survives the MAInu Server
    # preview path prefix), so the readiness probe waits for /webui
    # (health: GET /health).
    # The data dir is isolated under project/var/ (git-ignored) so a
    # preview never touches the operator's real config (STD-001 secure by
    # default); LLMPROXY_MANAGEMENT_TOKEN is inherited from the environment
    # when set - without it the Web UI stays locked (ADR-0002).
    "roxyllm": {
        # Folder relative to the repo root (Task #0022): "project" in the
        # MAInu workspace layout, "." in the standalone repo layout.
        "dir": str(PROJECT_ROOT.relative_to(ROOT)),
        "command": [
            "{python}", "-m", "roxyllm", "serve",
            "--host", "{host}", "--port", "{port}", "--web-port", "{port}",
        ],
        "path": "/webui",
        "env": {"LLMPROXY_DATA_DIR": str(PROJECT_ROOT / "var" / "roxyllm")},
    },
}


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def wait_up(url: str, timeout: float = START_TIMEOUT_SECONDS) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            urllib.request.urlopen(url, timeout=3)
            return True
        except Exception:
            time.sleep(1)
    return False


def main() -> int:
    if "--list-modules" in sys.argv:
        for name in sorted(MODULES):
            print(name)
        return 0

    names = sorted(MODULES)
    if not names:
        print("No modules configured in run-web-preview.py", file=sys.stderr)
        return 1
    if len(sys.argv) > 1:
        module = sys.argv[1]
        if module not in MODULES:
            print(f"Unknown module {module!r}. Available: {', '.join(names)}",
                  file=sys.stderr)
            return 1
    elif len(names) == 1:
        module = names[0]
    else:
        print(f"Several modules available, choose one: {', '.join(names)}",
              file=sys.stderr)
        return 1

    spec = MODULES[module]
    port_env = os.environ.get("PREVIEW_PORT", "").strip()
    if port_env:
        host, port = "0.0.0.0", int(port_env)
    else:
        host, port = "127.0.0.1", free_port()
    cwd = ROOT / spec["dir"]
    command = [
        arg.format(port=port, host=host, python=project_python())
        for arg in spec["command"]
    ]
    path = spec.get("path", "/")
    url = f"http://{host}:{port}{path}"
    check_url = url.replace("0.0.0.0", "127.0.0.1")
    print(f"Starting preview of {module!r} on {url}", file=sys.stderr)

    env = dict(os.environ)
    env.update(spec.get("env", {}))
    proc = subprocess.Popen(
        command, cwd=cwd, env=env,
        start_new_session=os.name != "nt",
        stdout=subprocess.DEVNULL if not port_env else None,
        stderr=subprocess.DEVNULL if not port_env else None)
    if not wait_up(check_url):
        proc.terminate()
        print("Preview server did not come up", file=sys.stderr)
        return 1

    if port_env:
        # Server context (preview container / task session): write the task
        # marker (if any), then stay in the foreground until the server exits.
        # docker stop sends SIGTERM to this script - end the server and clean
        # up the marker there as well.
        marker = os.environ.get("PREVIEW_FILE", "").strip()

        def shutdown(signum, frame):
            if marker:
                Path(marker).unlink(missing_ok=True)
            proc.terminate()
            sys.exit(128 + signum)

        signal.signal(signal.SIGTERM, shutdown)
        signal.signal(signal.SIGINT, shutdown)
        if marker:
            Path(marker).write_text(json.dumps({"module": module, "port": port}))
        try:
            proc.wait()
        finally:
            if marker:
                Path(marker).unlink(missing_ok=True)
        return 0

    # Local context: the server keeps running detached; report the URL.
    print(url)
    return 0


if __name__ == "__main__":
    sys.exit(main())
