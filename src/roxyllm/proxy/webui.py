"""Web UI for the operator (REQ-006, Task #0012; port routing Task #0035).

The UI is served BY THE PROXY ITSELF (KISS/YAGNI - no separate frontend
server, no build step, no framework): one self-contained HTML page with
vanilla JavaScript, delivered by the FastAPI app.

Port routing (Task #0035):

- SHARED-PORT mode (proxy and web interface share ONE port -
  ``serve --web-port`` == ``--port``, the full ``create_app`` surface):
  the Web UI lives at its dedicated ``/webui`` location. The root ``/``
  and the legacy ``/ui`` do NOT serve the page any more - they forward
  (307) to ``/webui``; the root namespace belongs to the proxy surface.
- SPLIT-PORT mode (the web interface of ``create_web_app`` on its own
  ``--web-port``): the UI is served at ``/`` and ``/ui``; ``/webui``
  forwards back to ``/`` (307).

The shared-port forwards use a RELATIVE Location (``webui``): a
redirect's Location must survive a path-prefixing proxy (the MAInu
Server serves previews under a path prefix - Task #0013 lesson), and a
relative reference resolves inside the current prefix. All forward
targets are fixed literals - no user input ever reaches the Location
header (no open redirect).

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
  supply-chain surface is zero (STD-001/STD-004). The forward redirects
  carry no data either - same security class as the shell.

Note: like ``server.py`` this module deliberately does NOT use
``from __future__ import annotations`` - FastAPI resolves the endpoint
signatures at definition time.
"""

import base64
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import HTMLResponse, RedirectResponse

from roxyllm import __version__

#: The single self-contained UI page (HTML + inline CSS + inline JS).
WEBUI_PAGE_PATH = Path(__file__).resolve().parent / "webui" / "index.html"
#: The packaged brand asset embedded as a data URI (no external request).
WEBUI_LOGO_PATH = Path(__file__).resolve().parent / "webui" / "logo.svg"


def _page_html() -> str:
    """Render the UI shell with its packaged logo and canonical version.

    Both values are replaced server-side so the HTML file remains a static,
    self-contained shell and installed wheels do not depend on the repository's
    top-level ``logo/`` directory.
    """
    page = WEBUI_PAGE_PATH.read_text(encoding="utf-8")
    logo_uri = "data:image/svg+xml;base64," + base64.b64encode(
        WEBUI_LOGO_PATH.read_bytes()
    ).decode("ascii")
    return page.replace("{{ROXYLLM_VERSION}}", __version__).replace(
        "{{ROXYLLM_LOGO_DATA_URI}}", logo_uri
    )


def _redirect_responses() -> dict:
    """Fresh OpenAPI ``responses`` entry for a forward route (Task #0035).

    A new dict per route: FastAPI merges the entry into the generated
    schema and must not see one shared object across routes.
    """
    return {
        307: {
            "description": "Forward to the Web UI location.",
            "headers": {
                "Location": {"description": "Forward target (fixed literal)."}
            },
        }
    }


def build_webui_router(*, shared_port: bool) -> APIRouter:
    """Build the Web UI router (Task #0035 port routing).

    ``shared_port=True`` (one host/port listener serves proxy + web
    interface - the full ``create_app`` surface): ``/webui`` serves the
    page; ``/`` and ``/ui`` forward there (307, relative Location).
    ``shared_port=False`` (the web interface of an independent listener -
    ``create_web_app``):
    ``/`` and ``/ui`` serve the page; ``/webui`` forwards to ``/`` (307).
    """
    router = APIRouter()

    def web_ui() -> HTMLResponse:
        # The shell is static markup without data (HARD-002 exception,
        # same class as /health); no-cache so operators always get the
        # current UI after an upgrade.
        return HTMLResponse(
            content=_page_html(),
            headers={"Cache-Control": "no-store"},
        )

    if shared_port:
        # Task #0035: the DEDICATED Web UI location of shared-port mode
        # (Task #0016 introduced it; the root and /ui now forward here).
        @router.get(
            "/webui",
            response_class=HTMLResponse,
            operation_id="getWebUiAtWebui",
            summary="Operator Web UI shell at /webui (shared-port mode)",
        )
        def web_ui_webui_route() -> HTMLResponse:
            return web_ui()

        # Task #0035 + Task #0013 (REQ-007): the root no longer serves
        # the UI - it forwards to /webui. RELATIVE Location: the forward
        # survives the MAInu Server preview path prefix (the task board
        # opens a preview at its base URL and must still reach the UI).
        # Fixed target - no open redirect.
        @router.get(
            "/",
            operation_id="getWebUiRoot",
            summary="Forward to the Web UI at /webui (shared-port mode)",
            responses=_redirect_responses(),
        )
        def web_ui_root_route() -> RedirectResponse:
            return RedirectResponse("webui")

        # Legacy location (Task #0012) - forwards to /webui as well, so
        # old bookmarks and the preview readiness probe keep working.
        @router.get(
            "/ui",
            operation_id="getWebUi",
            summary="Forward to the Web UI at /webui (shared-port mode)",
            responses=_redirect_responses(),
        )
        def web_ui_route() -> RedirectResponse:
            return RedirectResponse("webui")
    else:
        # Task #0013 (REQ-007): the web interface answers at its base URL
        # (the task board / MAInu Server open a preview there).
        @router.get(
            "/",
            response_class=HTMLResponse,
            operation_id="getWebUiRoot",
            summary="Operator Web UI shell at the root (web interface)",
        )
        def web_ui_root_route() -> HTMLResponse:
            return web_ui()

        # Legacy location (Task #0012) - keeps serving the page on the
        # web interface's own port.
        @router.get(
            "/ui",
            response_class=HTMLResponse,
            operation_id="getWebUi",
            summary="Operator Web UI shell (web interface)",
        )
        def web_ui_route() -> HTMLResponse:
            return web_ui()

        # Task #0035: on the web interface's own port the UI already
        # lives at / - /webui forwards back to the root.
        @router.get(
            "/webui",
            operation_id="getWebUiAtWebui",
            summary="Forward to the Web UI at / (web interface)",
            responses=_redirect_responses(),
        )
        def web_ui_webui_route() -> RedirectResponse:
            return RedirectResponse("/")

    return router
