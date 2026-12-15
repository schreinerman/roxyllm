"""Web UI for the operator (REQ-006, Task #0012).

The UI is served BY THE PROXY ITSELF (KISS/YAGNI - no separate frontend
server, no build step, no framework): one self-contained HTML page with
vanilla JavaScript, delivered as ``GET /ui`` (and at the root ``GET /``
since Task #0013, REQ-007, so a web preview opened at its base URL shows
the UI; and at ``GET /webui`` since Task #0016 - the dedicated location
when proxy and web interface share one port) by the FastAPI app.

Task #0016 (port separation): in a split-port deployment the web
interface runs on its own port (``llmproxy serve --web-port``, default
80) and serves this page at ``/``, ``/ui`` and ``/webui`` (see
``llmproxy/proxy/webserver.py``); when both ports are equal, the single
server serves the full surface and the page is reachable at all three
locations as well. The page itself is identical in every mode.

Security model (REQ-006, ADR-0002, HARD-002):

- The page is a static shell and carries NO configuration data, so like
  ``/health`` it needs no credentials (contract: ``getWebUi``). All data
  is loaded from the operator-authenticated ``/api/v1`` management API;
  the operator enters the management token in the UI login form and the
  page keeps it in ``sessionStorage`` only (never ``localStorage``, never
  a cookie, never a URL parameter).
- Unauthenticated visitors therefore see an empty login surface; without
  a valid management token every data request answers 401 and the UI stays
  locked (secure by default).
- The page contains no secrets and references no external assets (no CDN):
  supply-chain surface is zero (STD-001/STD-004).

Note: like ``server.py`` this module deliberately does NOT use
``from __future__ import annotations`` - FastAPI resolves the endpoint
signatures at definition time.
"""

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

#: The single self-contained UI page (HTML + inline CSS + inline JS).
WEBUI_PAGE_PATH = Path(__file__).resolve().parent / "webui" / "index.html"


def _page_html() -> str:
    """Read the UI page from the package (fails loudly when missing)."""
    return WEBUI_PAGE_PATH.read_text(encoding="utf-8")


def build_webui_router() -> APIRouter:
    """Build the Web UI router (routes ``GET /``, ``GET /ui`` and ``GET /webui``)."""
    router = APIRouter()

    def web_ui() -> HTMLResponse:
        # The shell is static markup without data (HARD-002 exception,
        # same class as /health); no-cache so operators always get the
        # current UI after an upgrade.
        return HTMLResponse(
            content=_page_html(),
            headers={"Cache-Control": "no-store"},
        )

    @router.get(
        "/ui",
        response_class=HTMLResponse,
        operation_id="getWebUi",
        summary="Operator Web UI shell (REQ-006)",
    )
    def web_ui_route() -> HTMLResponse:
        return web_ui()

    # Task #0013 (REQ-007): the task board / MAInu Server open a preview at
    # its base URL (the root). Serve the same shell there, otherwise the
    # preview answers 404 instead of the Web UI. Same security class as
    # /ui: static shell without data, no credentials (HARD-002).
    @router.get(
        "/",
        response_class=HTMLResponse,
        operation_id="getWebUiRoot",
        summary="Operator Web UI shell at the root (REQ-007)",
    )
    def web_ui_root_route() -> HTMLResponse:
        return web_ui()

    # Task #0016: when proxy and web interface share one port
    # (--web-port == --port), the Web UI is available at the dedicated
    # /webui location; the web interface serves it there as well. Same
    # security class as /ui: static shell without data, no credentials.
    @router.get(
        "/webui",
        response_class=HTMLResponse,
        operation_id="getWebUiAtWebui",
        summary="Operator Web UI shell at /webui (Task #0016)",
    )
    def web_ui_webui_route() -> HTMLResponse:
        return web_ui()

    return router
