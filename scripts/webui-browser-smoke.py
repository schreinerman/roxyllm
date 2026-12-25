#!/usr/bin/env python3
"""Manual browser smoke test for the roxyllm Web UI (REQ-006, Task #0012).

Drives a real (headless) Chromium through the FULL operator configuration
flow against a freshly started proxy:

    login -> register provider -> scan models -> set parameters
          -> create account + selection -> create key (one-time display)
          -> download openconfig.json -> set/replace/remove provider credential

and saves one screenshot per step into the output folder (task log folder
for Task #0012: project/agent-memory/tasks/logs/0012/).

The provider is a local stub server (Ollama-style /api/tags + /api/show)
started by this script, so the smoke test needs no live LLM backend.

Requirements (checked, never installed by this script):

- ``playwright`` Python package (pinned in MAInu/dependencies/requirements.txt)
- a Chromium/Chrome binary (searched on PATH; override with --browser)
- the project venv (project/.venv) with roxyllm installed, or roxyllm
  importable by this interpreter

Usage:

    python3 project/scripts/webui-browser-smoke.py [--outdir DIR]
        [--token TOKEN] [--port PORT] [--browser PATH]

Exit code 0 = all steps passed, 1 = a step failed, 2 = prerequisites
missing (playwright or browser). Screenshots are PNG files named
01-login.png ... 10-credential-removed.png. Credential inputs stay masked.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# <repo root>/project/scripts/webui-browser-smoke.py
REPO_ROOT = Path(__file__).resolve().parents[2]
PROJECT_DIR = REPO_ROOT / "project"
DEFAULT_OUTDIR = PROJECT_DIR / "tmp" / "webui-smoke"

STUB_MODELS = [{"name": "smoke-meta"}, {"name": "smoke-plain"}]
STUB_AUTHORIZATIONS: list[str | None] = []


# --- Stub provider (Ollama-style) ------------------------------------------------


class _StubHandler(BaseHTTPRequestHandler):
    """Minimal Ollama-style stub: /api/tags lists models, /api/show probes."""

    def _send(self, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802 (http.server API)
        STUB_AUTHORIZATIONS.append(self.headers.get("Authorization"))
        if self.path.split("?")[0] == "/api/tags":
            self._send({"models": STUB_MODELS})
        else:
            self._send({})

    def do_POST(self) -> None:  # noqa: N802 (http.server API)
        STUB_AUTHORIZATIONS.append(self.headers.get("Authorization"))
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            body = {}
        if self.path.split("?")[0] == "/api/show":
            if body.get("name") == "smoke-meta":
                self._send({"model_info": {"llama.context_length": 4096}})
            else:
                self._send({"model_info": {}})
        else:
            self._send({})

    def log_message(self, *args) -> None:  # keep the smoke output clean
        pass


def start_stub_provider() -> tuple[ThreadingHTTPServer, str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _StubHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    return server, f"http://127.0.0.1:{port}"


# --- Proxy server -----------------------------------------------------------------


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def proxy_python() -> str:
    """Interpreter that can import roxyllm (project venv preferred)."""
    for candidate in (
        PROJECT_DIR / ".venv" / "bin" / "python",
        PROJECT_DIR / ".venv" / "Scripts" / "python.exe",
    ):
        if candidate.is_file():
            return str(candidate)
    return sys.executable


def start_proxy(port: int, token: str, data_dir: Path) -> subprocess.Popen:
    env = dict(os.environ)
    env["LLMPROXY_MANAGEMENT_TOKEN"] = token
    env["LLMPROXY_DATA_DIR"] = str(data_dir)
    if str(PROJECT_DIR / "src") not in env.get("PYTHONPATH", ""):
        env["PYTHONPATH"] = str(PROJECT_DIR / "src")
    proc = subprocess.Popen(
        [
            proxy_python(),
            "-m",
            "roxyllm",
            "serve",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--web-port",
            str(port),
        ],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    url = f"http://127.0.0.1:{port}/health"
    deadline = time.time() + 30
    while time.time() < deadline:
        if proc.poll() is not None:
            output = proc.stdout.read() if proc.stdout else ""
            raise RuntimeError(f"proxy exited early:\n{output}")
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status == 200:
                    return proc
        except Exception:
            time.sleep(0.5)
    proc.terminate()
    raise RuntimeError("proxy did not become healthy within 30 s")


def find_browser(explicit: str | None) -> str:
    if explicit:
        return explicit
    for name in ("chromium", "chromium-browser", "chrome", "google-chrome"):
        path = shutil.which(name)
        if path:
            return path
    raise FileNotFoundError(
        "no Chromium/Chrome binary found (pass --browser <path>)"
    )


# --- The browser smoke itself ------------------------------------------------------


class SmokeFailure(RuntimeError):
    pass


def run_smoke(base_url: str, token: str, outdir: Path, browser: str) -> None:
    from playwright.sync_api import expect, sync_playwright

    outdir.mkdir(parents=True, exist_ok=True)
    steps: list[str] = []

    def shot(page, name: str) -> None:
        path = outdir / name
        page.screenshot(path=str(path), full_page=True)
        steps.append(name)
        print(f"  screenshot: {path}")

    def open_group(page, selector: str):
        """Task #0067: prove closed default, then open and close once."""
        group = page.locator(selector).first
        assert not group.evaluate("el => el.open"), f"group starts open: {selector}"
        group.locator("summary").click()
        assert group.evaluate("el => el.open"), f"group did not open: {selector}"
        group.locator("summary").click()
        assert not group.evaluate("el => el.open"), f"group did not close: {selector}"
        group.locator("summary").click()
        assert group.evaluate("el => el.open"), f"group did not reopen: {selector}"
        return group

    def ensure_open(page, selector: str):
        group = page.locator(selector).first
        if not group.evaluate("el => el.open"):
            group.locator("summary").click()
        assert group.evaluate("el => el.open"), f"group did not open: {selector}"
        return group

    with sync_playwright() as playwright:
        chromium_type = playwright.chromium
        try:
            browser_obj = chromium_type.launch(executable_path=browser, headless=True)
        except Exception:
            # Fall back to the playwright-managed browser when usable.
            browser_obj = chromium_type.launch(headless=True)
        context = browser_obj.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()
        page.set_default_timeout(15000)
        browser_errors = []
        page.on("pageerror", lambda exc: browser_errors.append(str(exc)))
        page.on(
            "console",
            lambda msg: browser_errors.append(msg.text) if msg.type == "error" else None,
        )

        try:
            # 0. The UI is served by the proxy itself.
            page.goto(f"{base_url}/ui")
            expect(page.locator("#login")).to_be_visible()
            assert page.title().startswith("RoxyLLM"), page.title()

            # 1. Login with the management token (ADR-0002).
            page.fill("#token", token)
            page.click("#login")
            expect(page.locator("#status")).to_have_text("logged in")
            expect(page.locator("#providers")).to_be_visible()
            shot(page, "01-login.png")

            # 2. Register a provider (stub, Ollama-style).
            page.select_option("#p-type", "ollama")
            page.fill("#p-name", "Smoke Provider")
            page.fill("#p-url", STUB_BASE_URL)
            page.click("#provider-form button[type=submit]")
            expect(page.locator("#status")).to_have_text("provider registered")
            expect(page.locator("#provider-list .card")).to_have_count(1)
            expect(page.locator("#provider-list .card").first).to_contain_text(
                "Smoke Provider"
            )
            shot(page, "02-provider-registered.png")
            open_group(page, "#provider-list .entity-group")

            # 3. Scan the models.
            page.click("#provider-list [data-act=scan]")
            expect(page.locator("#status")).to_have_text("scan: 2 model(s) for Smoke Provider")
            expect(page.locator("#provider-list table")).to_contain_text("smoke-meta")
            expect(page.locator("#provider-list table")).to_contain_text("smoke-plain")
            shot(page, "03-models-scanned.png")

            # 4. Set parameters manually on the model without metadata.
            page.click("#provider-list [data-model=smoke-plain]")
            form = page.locator("#provider-list .paramform")
            expect(form).to_be_visible()
            form.locator("input[name=ctx]").fill("2048")
            form.locator("input[name=outlimit]").fill("512")
            form.locator("[data-act=save-params]").click()
            expect(page.locator("#status")).to_contain_text("parameters saved")
            expect(page.locator("#provider-list .card")).to_contain_text("2048")
            shot(page, "04-parameters-set.png")

            # 5. Create an account and select provider + models.
            page.fill("#a-name", "smoke-account")
            page.click("#account-form button[type=submit]")
            expect(page.locator("#status")).to_have_text("account created")
            card = open_group(page, "#account-list .entity-group")
            card.locator(".sel-provider").first.check()
            card.locator(".sel-model").nth(0).check()
            card.locator(".sel-model").nth(1).check()
            card.locator("[data-act=save]").click()
            expect(page.locator("#status")).to_have_text("selection saved for smoke-account")
            shot(page, "05-account-selection.png")

            # 6. Create a proxy key - one-time display panel.
            page.select_option("#k-account", index=0)
            page.fill("#k-label", "smoke-laptop")
            page.click("#key-form button[type=submit]")
            expect(page.locator("#status")).to_have_text("proxy key created")
            panel = page.locator("#key-created")
            expect(panel).to_be_visible()
            expect(panel).to_contain_text("delivered EXACTLY ONCE")
            api_key = panel.locator("input").input_value()
            assert api_key and len(api_key) > 10, "one-time key not displayed"
            # Keep throwaway credentials out of the visual evidence.
            panel.locator("input").evaluate("el => { el.type = 'password'; }")
            page.locator("#oc-key").evaluate("el => { el.type = 'password'; }")
            open_group(page, "#key-list .entity-group")
            shot(page, "06-key-created.png")

            # 7. Download openconfig.json with the just-created key.
            page.fill("#oc-key", api_key)
            with page.expect_download() as download_info:
                page.click("#oc-form button[type=submit]")
            download = download_info.value
            assert download.suggested_filename == "openconfig.json"
            downloaded = Path(download.path())
            document = json.loads(downloaded.read_text(encoding="utf-8"))
            assert document["$schema"] == "https://opencode.ai/config.json"
            assert document["provider"], "openconfig.json has no provider block"
            expect(page.locator("#oc-status")).to_contain_text("downloaded")
            shot(page, "07-openconfig-downloaded.png")

            # 8. Set a credential on the already registered provider.
            provider_group = ensure_open(page, "#provider-list .entity-group")
            credential_input = provider_group.locator(".credential-input")
            credential_input.fill("first-smoke-credential-0068")
            provider_group.locator("[data-act=save-credential]").click()
            expect(page.locator("#status")).to_have_text(
                "credential saved for Smoke Provider"
            )
            expect(provider_group).to_contain_text("credential set")
            expect(provider_group.locator(".credential-input")).to_have_value("")
            expect(provider_group.locator("[data-act=remove-credential]")).to_be_enabled()
            shot(page, "08-credential-set.png")

            # 9. Replace it and prove the replacement is used upstream.
            credential_input = provider_group.locator(".credential-input")
            credential_input.fill("replacement-smoke-credential-0068")
            provider_group.locator("[data-act=save-credential]").click()
            expect(page.locator("#status")).to_have_text(
                "credential saved for Smoke Provider"
            )
            expect(provider_group.locator(".credential-input")).to_have_value("")
            shot(page, "09-credential-replaced.png")
            provider_group.locator("[data-act=scan]").click()
            expect(page.locator("#status")).to_have_text(
                "scan: 2 model(s) for Smoke Provider"
            )
            assert STUB_AUTHORIZATIONS, "stub provider saw no requests"
            assert STUB_AUTHORIZATIONS[-1] == (
                "Bearer replacement-smoke-credential-0068"
            )

            # 10. Remove only the credential; provider and models stay.
            page.once("dialog", lambda dialog: dialog.accept())
            provider_group.locator("[data-act=remove-credential]").click()
            expect(page.locator("#status")).to_have_text(
                "credential removed for Smoke Provider"
            )
            expect(provider_group).to_contain_text("no credential")
            expect(provider_group).to_contain_text("smoke-meta")
            expect(provider_group).to_contain_text("smoke-plain")
            expect(page.locator("#provider-list .card")).to_have_count(1)
            expect(provider_group.locator("[data-act=remove-credential]")).to_be_disabled()
            shot(page, "10-credential-removed.png")
            assert not browser_errors, f"browser errors: {browser_errors}"
        finally:
            context.close()
            browser_obj.close()

    print(f"steps OK: {len(steps)} screenshots in {outdir}")


STUB_BASE_URL = ""  # set by main() before run_smoke()


def main() -> int:
    global STUB_BASE_URL

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--outdir", default=str(DEFAULT_OUTDIR), help="screenshot folder")
    parser.add_argument("--token", default="smoke-management-token-0123456789")
    parser.add_argument("--port", type=int, default=0, help="proxy port (0 = free)")
    parser.add_argument("--browser", default=None, help="path to a Chromium/Chrome binary")
    args = parser.parse_args()

    try:
        import playwright  # noqa: F401
    except ImportError:
        print("ERROR: the playwright package is missing "
              "(pinned in MAInu/dependencies/requirements.txt).", file=sys.stderr)
        return 2
    try:
        browser = find_browser(args.browser)
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    STUB_AUTHORIZATIONS.clear()
    data_dir = PROJECT_DIR / "tmp" / "webui-smoke-data"
    if data_dir.exists():
        shutil.rmtree(data_dir)
    data_dir.mkdir(parents=True)

    stub_server, stub_url = start_stub_provider()
    STUB_BASE_URL = stub_url
    port = args.port or free_port()
    proxy_proc = None
    try:
        proxy_proc = start_proxy(port, args.token, data_dir)
        print(f"proxy up on http://127.0.0.1:{port} (stub provider: {stub_url})")
        run_smoke(f"http://127.0.0.1:{port}", args.token, Path(args.outdir), browser)
        print("WEB UI SMOKE TEST: PASS")
        return 0
    except Exception as exc:
        print(f"WEB UI SMOKE TEST: FAIL - {exc}", file=sys.stderr)
        return 1
    finally:
        if proxy_proc is not None:
            proxy_proc.terminate()
            try:
                proxy_proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proxy_proc.kill()
        stub_server.shutdown()


if __name__ == "__main__":
    sys.exit(main())
