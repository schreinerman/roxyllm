"""HTTP helpers for provider adapters (REQ-001, REQ-002).

Thin wrappers around ``httpx`` so every adapter behaves consistently:

- One client factory with a sane timeout.
- Bearer auth header only when a credential was registered (local
  loopback providers often need none - MAInu BeST local-ai-macos.md).
- ``request_json`` raises ``ProviderHTTPError`` on transport failures or
  HTTP error statuses. Error messages contain the method, the URL and the
  status code - never credentials and never response bodies (HARD-003).
"""

from __future__ import annotations

from typing import Any

import httpx

from llmproxy.providers.base import ProviderError

DEFAULT_TIMEOUT = 10.0


class ProviderHTTPError(ProviderError):
    """Provider endpoint unreachable or returned an unusable response.

    The message never contains the provider credential or the response body
    (HARD-003).
    """


def make_client(timeout: float = DEFAULT_TIMEOUT) -> httpx.Client:
    """Create the HTTP client used for provider calls."""
    return httpx.Client(timeout=timeout, follow_redirects=False)


def auth_headers(credential: str | None) -> dict[str, str]:
    """Build the auth header for a registered credential (or empty)."""
    if credential:
        return {"Authorization": f"Bearer {credential}"}
    return {}


def request_json(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    credential: str | None = None,
    json_body: object | None = None,
) -> Any:
    """Perform one provider request and return the parsed JSON body.

    Raises:
        ProviderHTTPError: transport error, HTTP status >= 400, or a body
            that is not valid JSON. Messages never contain credentials.
    """
    try:
        response = client.request(
            method,
            url,
            headers=auth_headers(credential),
            json=json_body,
        )
    except httpx.HTTPError as exc:
        raise ProviderHTTPError(f"{method} {url} failed: {type(exc).__name__}") from exc
    if response.status_code >= 400:
        raise ProviderHTTPError(f"{method} {url} returned status {response.status_code}")
    try:
        return response.json()
    except ValueError as exc:
        raise ProviderHTTPError(f"{method} {url} returned no valid JSON") from exc
