"""Security response headers for every HTTP response (Task #0039).

BeST ``security.md`` section 8 requires the security headers below on
every web application response. RoxyLLM serves an operator Web UI
(``/webui``, ``/``) and a JSON API; the middleware adds the headers to
ALL responses of both app factories (``create_app`` and
``create_web_app``) so no surface is missed.

Values are tuned for the self-contained UI page (inline CSS + inline JS,
zero external assets - see ``roxyllm/proxy/webui.py``):

- ``Content-Security-Policy``: ``default-src 'none'`` with inline
  script/style allowed (the page is one self-contained file; a nonce
  would require templating the page per request - rejected per KISS)
  and same-origin ``connect-src`` for the ``/api/v1`` fetches.
  ``frame-ancestors 'none'`` blocks clickjacking.
- ``X-Content-Type-Options: nosniff`` / ``X-Frame-Options: DENY``:
  legacy equivalents for older clients.
- ``Referrer-Policy: no-referrer``: the UI never needs referrers; the
  page carries no external links.
- ``Permissions-Policy``: the product uses no camera, microphone or
  geolocation - all disabled.
- ``Strict-Transport-Security``: sent unconditionally; browsers ignore
  it on plain-HTTP origins, so LAN/HTTP deployments are unaffected and
  HTTPS deployments get HSTS for free.

Existing headers on a response are never overwritten (set-if-absent),
so a route that sets one of these itself keeps its value.
"""

from starlette.types import ASGIApp, Message, Receive, Scope, Send

#: The security headers applied to every response (BeST security.md §8).
SECURITY_HEADERS: dict[str, str] = {
    "Content-Security-Policy": (
        "default-src 'none'; "
        "script-src 'unsafe-inline'; "
        "style-src 'unsafe-inline'; "
        "img-src data:; "
        "connect-src 'self'; "
        "form-action 'self'; "
        "base-uri 'self'; "
        "frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
}


class SecurityHeadersMiddleware:
    """Pure ASGI middleware adding :data:`SECURITY_HEADERS` to responses.

    Set-if-absent: a header already present on the response (set by a
    route or another middleware) is kept unchanged.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                existing = {
                    key.decode("latin-1").lower()
                    for key, _ in message.get("headers", [])
                }
                extra = [
                    (name.lower().encode("latin-1"), value.encode("latin-1"))
                    for name, value in SECURITY_HEADERS.items()
                    if name.lower() not in existing
                ]
                if extra:
                    message = dict(message)
                    message["headers"] = list(message.get("headers", [])) + extra
            await send(message)

        await self.app(scope, receive, send_with_headers)
