"""RFC 9116 security.txt from operator-supplied environment (Task #0040).

The EU Cyber Resilience Act (Regulation (EU) 2024/2847, Art. 13, Annex I
Part II) requires a coordinated vulnerability disclosure capability for
products with digital elements. RoxyLLM's OWN manufacturer CVD lives in
``doc/security/cvd-policy.md`` (contact info@io-expert.com) and is valid
for the RoxyLLM product only. For an OPERATION of RoxyLLM, the OPERATOR
has to make sure a valid security.txt is supplied at the deployed
endpoint - this module serves it:

- ``GET /.well-known/security.txt`` (RFC 9116 location) and the
  convenience alias ``GET /security.txt`` (some scanners probe it);
- the fields come from the ``LLMPROXY_SECURITY_*`` environment variables
  (docker-compose.yml / .env - Task #0040):

  =====================================  ==============================
  Variable                               RFC 9116 field
  =====================================  ==============================
  ``LLMPROXY_SECURITY_CONTACT``          ``Contact`` (REQUIRED)
  ``LLMPROXY_SECURITY_EXPIRES``          ``Expires``
  ``LLMPROXY_SECURITY_ENCRYPTION``       ``Encryption``
  ``LLMPROXY_SECURITY_POLICY``           ``Policy``
  ``LLMPROXY_SECURITY_ACKNOWLEDGMENTS``  ``Acknowledgments``
  ``LLMPROXY_SECURITY_CANONICAL``        ``Canonical``
  ``LLMPROXY_SECURITY_LANGUAGES``        ``Preferred-Languages``
  =====================================  ==============================

Rules (secure by default, P-003/STD-001):

- ``LLMPROXY_SECURITY_CONTACT`` is REQUIRED and must be a ``mailto:``,
  ``https:`` or ``callto:`` URI. Without a valid contact the endpoints
  answer 404 - RoxyLLM never invents disclosure data.
- ``LLMPROXY_SECURITY_EXPIRES`` (RFC 9116 requires the field): when the
  operator does not set it, a default of one year from app start is
  served; an unparseable value falls back to the same default with a
  warning (the contact still gates the response).
- Field values must not contain CR/LF (file-format injection guard); a
  polluted CONTACT rejects the whole file (404), a polluted optional
  field is dropped with a warning.
- The response carries no proxy data - it is the operator's own public
  contact information, the same unauthenticated class as ``/health``
  (HARD-002 exception, contract ``getSecurityTxt``).
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Mapping

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse

LOG = logging.getLogger(__name__)

#: RFC 9116 allows Contact URIs with these schemes.
CONTACT_SCHEMES = ("mailto:", "https:", "callto:")

#: Default validity horizon when LLMPROXY_SECURITY_EXPIRES is unset
#: (RFC 9116 requires the Expires field; one year is a common choice).
DEFAULT_EXPIRES_DELTA = timedelta(days=365)

#: (environment variable, RFC 9116 field name) in served order.
#: Contact must come first; the rest follow the declared order.
SECURITY_TXT_FIELDS: tuple[tuple[str, str], ...] = (
    ("LLMPROXY_SECURITY_CONTACT", "Contact"),
    ("LLMPROXY_SECURITY_EXPIRES", "Expires"),
    ("LLMPROXY_SECURITY_ENCRYPTION", "Encryption"),
    ("LLMPROXY_SECURITY_POLICY", "Policy"),
    ("LLMPROXY_SECURITY_ACKNOWLEDGMENTS", "Acknowledgments"),
    ("LLMPROXY_SECURITY_CANONICAL", "Canonical"),
    ("LLMPROXY_SECURITY_LANGUAGES", "Preferred-Languages"),
)


def _default_expires(now: datetime | None = None) -> str:
    """ISO-8601 default for the required Expires field (one year out)."""
    moment = now if now is not None else datetime.now(timezone.utc)
    return (moment + DEFAULT_EXPIRES_DELTA).strftime("%Y-%m-%dT%H:%M:%SZ")


def _valid_expires(value: str) -> bool:
    """True when the value parses as an ISO-8601 date or datetime."""
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


def build_security_txt(
    environ: Mapping[str, str] | None = None,
    *,
    now: datetime | None = None,
) -> str | None:
    """Build the security.txt content, or None when not configured.

    ``environ`` defaults to ``os.environ`` (read once when the app is
    built). Returns None when the REQUIRED Contact is missing or
    invalid - the endpoints then answer 404 (never invent disclosure
    data). Returns the RFC 9116 file (trailing newline included)
    otherwise.
    """
    env = os.environ if environ is None else environ

    def value(name: str) -> str:
        return (env.get(name) or "").strip()

    def clean(raw: str) -> bool:
        """True when the value carries no CR/LF (file-injection guard)."""
        return "\r" not in raw and "\n" not in raw

    contact = value("LLMPROXY_SECURITY_CONTACT")
    if not contact:
        return None
    if not clean(contact) or not contact.lower().startswith(CONTACT_SCHEMES):
        LOG.warning(
            "LLMPROXY_SECURITY_CONTACT is missing or not a mailto:/https:/callto: "
            "URI - no security.txt served (404)."
        )
        return None

    lines = [f"Contact: {contact}"]

    expires = value("LLMPROXY_SECURITY_EXPIRES")
    if not expires:
        expires = _default_expires(now)
    elif not clean(expires) or not _valid_expires(expires):
        LOG.warning(
            "LLMPROXY_SECURITY_EXPIRES is not a valid ISO-8601 date - "
            "serving the default (one year) instead."
        )
        expires = _default_expires(now)
    lines.append(f"Expires: {expires}")

    for name, field in SECURITY_TXT_FIELDS[2:]:
        raw = value(name)
        if not raw:
            continue
        if not clean(raw):
            LOG.warning("%s contains CR/LF - field dropped.", name)
            continue
        lines.append(f"{field}: {raw}")

    return "\n".join(lines) + "\n"


def build_security_txt_router(*, environ: Mapping[str, str] | None = None) -> APIRouter:
    """Build the security.txt router (both app factories include it).

    The content is built ONCE at app construction (the environment of a
    running process is fixed in practice); ``environ`` is injectable for
    tests. Both routes are unauthenticated by design - the file carries
    the operator's own public contact data and no proxy information
    (HARD-002 exception class, like /health).
    """
    content = build_security_txt(environ)
    router = APIRouter()

    def _response() -> PlainTextResponse:
        if content is None:
            raise HTTPException(
                status_code=404,
                detail="no security.txt configured (LLMPROXY_SECURITY_CONTACT)",
            )
        # no-store: the file must be current after an operator change.
        return PlainTextResponse(content, headers={"Cache-Control": "no-store"})

    @router.get(
        "/.well-known/security.txt",
        response_class=PlainTextResponse,
        operation_id="getSecurityTxt",
        summary="RFC 9116 security.txt (operator-supplied, Task #0040)",
    )
    def security_txt() -> PlainTextResponse:
        return _response()

    @router.get(
        "/security.txt",
        response_class=PlainTextResponse,
        operation_id="getSecurityTxtAlias",
        summary="Alias of /.well-known/security.txt (RFC 9116 convention)",
    )
    def security_txt_alias() -> PlainTextResponse:
        return _response()

    return router
