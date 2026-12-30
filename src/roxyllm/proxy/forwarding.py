"""Server-side request forwarding (REQ-003, HARD-001).

The ``RequestForwarder`` takes an authenticated account and a client
request body, checks the account's model selection (HARD-004), resolves
the provider and its credential SERVER-SIDE from the registration only
(HARD-001), and forwards the request to the provider's OpenAI-compatible
endpoint.

Security design (HARD-001, HARD-003, REQ-100):

- NO client header is ever forwarded: the upstream call carries only the
  registered provider credential (``Authorization: Bearer``) and the
  content type. The client's proxy key cannot leak upstream.
- The model reference ``<provider_id>/<model_id>`` is rewritten to the
  provider's own model id before forwarding. A bare name (no slash) is
  accepted too and resolves to the UNIQUE model with that model id - or
  with one of its operator-defined aliases (Task #0032) - inside the
  account's selection (Task #0019, ADR-0004) - HARD-004 still
  applies: only reachable models resolve. An account-level alias binding
  (``Account.alias_targets``, Task #0044, ADR-0005) resolves a bound name
  to its bound model even when several reachable models share the name.
  Ambiguous names without a binding answer 400
  with the full references; unknown names answer 403 like any
  unreachable model (no existence oracle).
- Error messages never contain credentials or provider response bodies.
- If a provider echoes the credential back in its response body, every
  occurrence is redacted before the response reaches the client.
- Bridge providers (Task #0015) are relayed through their live bridge
  connection (``bridge_client_factory``); an offline or revoked bridge
  answers ``BridgeOffline`` (503). The relayed call carries NO client
  header either - the bridge token authenticates the bridge connection,
  not the request.

Stability with multiple clients (Task #0048):

- Non-bridge forwarding uses ONE shared, connection-pooled
  ``httpx.Client`` for the lifetime of the forwarder (keep-alive, HTTP
  connection reuse across requests and clients). Creating a client per
  request opened and closed a fresh TCP connection for every chat
  completion; with several clients on one provider that connection churn
  (handshakes, TIME_WAIT accumulation, provider accept-queue overflow)
  made the upstream answers unstable. The shared client is created
  lazily under a lock and is thread-safe (httpx pools connections per
  origin); ``close()`` releases it. Bridge relay clients stay
  per-request - they wrap the already-open WebSocket connection and open
  no upstream socket of their own.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from typing import Callable

import httpx

from roxyllm.bridge.service import BRIDGE_PROVIDER_TYPE
from roxyllm.bridge.transport import BridgeUnavailable
from roxyllm.providers.http import auth_headers, make_client
from roxyllm.providers.registry import ProviderRegistry
from roxyllm.proxy.model_views import client_model_views, matching_client_models
from roxyllm.storage.models import Account

#: Path of the OpenAI-compatible chat completions endpoint every built-in
#: provider family serves (ollama added it in newer versions; see the
#: provider adapters of Task #0003).
CHAT_COMPLETIONS_PATH = "/v1/chat/completions"

#: Upstream timeout for chat completions - LLM answers can be slow, so the
#: 10 s discovery timeout of the adapters is too short here.
FORWARD_TIMEOUT = 120.0

_REDACTED = b"[redacted]"


class ForwardingError(Exception):
    """Forwarding failed; ``status_code`` is the HTTP status to answer with.

    Messages never contain provider credentials or response bodies
    (HARD-003).
    """

    status_code = 502


class InvalidModelReference(ForwardingError):
    """The request body lacks a usable ``model`` field."""

    status_code = 400


class ModelNotReachable(ForwardingError):
    """The model is outside the account's selection (HARD-004) or its
    provider is not registered."""

    status_code = 403


class BridgeOffline(ForwardingError):
    """The provider is a bridge provider (Task #0015) and no live bridge
    connection exists (offline, revoked, or not wired)."""

    status_code = 503


def _usage_counts(payload: object) -> tuple[int, int] | None:
    """Validate standard OpenAI-compatible usage fields in one payload."""
    if not isinstance(payload, dict):
        return None
    usage = payload.get("usage")
    if not isinstance(usage, dict):
        return None
    pp = usage.get("prompt_tokens")
    tg = usage.get("completion_tokens")
    if type(pp) is not int or type(tg) is not int or pp < 0 or tg < 0:
        return None
    return pp, tg


def _extract_sse_token_usage(response: httpx.Response) -> tuple[int, int] | None:
    """Read usage from the data chunks of a buffered SSE response."""
    try:
        text = response.content.decode("utf-8")
    except UnicodeDecodeError:
        return None
    result: tuple[int, int] | None = None
    for line in text.splitlines():
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if not data or data == "[DONE]":
            continue
        try:
            payload = json.loads(data)
        except ValueError:
            continue
        if not isinstance(payload, dict) or "usage" not in payload:
            continue
        result = _usage_counts(payload)
        if result is None:
            return None
    return result


def extract_token_usage(response: httpx.Response) -> tuple[int, int] | None:
    """Extract strict PP/TG counts from a successful provider response.

    Standard JSON responses and buffered OpenAI-compatible SSE responses are
    supported. OpenCode streaming requests carry usage in the final SSE data
    chunk when ``stream_options.include_usage`` is enabled. Only
    ``usage.prompt_tokens`` and ``usage.completion_tokens`` are accepted.
    Both values must be strict non-negative integers (booleans and numeric
    strings do not count). Error responses and missing or malformed usage
    return ``None`` so the caller never invents a counter value.
    """
    if not 200 <= response.status_code < 300:
        return None
    try:
        payload = response.json()
    except (TypeError, ValueError):
        return _extract_sse_token_usage(response)
    return _usage_counts(payload)


@dataclass(frozen=True)
class ForwardedResponse:
    """The provider's response, ready to pass through to the client."""

    status_code: int
    body: bytes
    content_type: str
    #: Canonical resolved model reference used for status activity (Task #0069).
    model_ref: str
    #: Valid provider usage counts, or None when unavailable/malformed.
    pp: int | None = None
    tg: int | None = None


def redact_credential(body: bytes, credential: str | None) -> bytes:
    """Remove every occurrence of the provider credential from a body.

    A buggy or malicious provider may echo the ``Authorization`` value in
    its response body; the proxy must never pass that on to the client
    (HARD-003).
    """
    if not credential:
        return body
    needle = credential.encode("utf-8")
    if needle and needle in body:
        return body.replace(needle, _REDACTED)
    return body


class RequestForwarder:
    """Forwards authenticated requests to the registered provider."""

    def __init__(
        self,
        providers: ProviderRegistry,
        *,
        client_factory: Callable[[], httpx.Client] | None = None,
        bridge_client_factory: Callable[[str], httpx.Client] | None = None,
    ) -> None:
        self._providers = providers
        self._client_factory = client_factory or (
            lambda: make_client(timeout=FORWARD_TIMEOUT)
        )
        # Task #0015: builds the relay client of a bridge provider (takes
        # the provider id). None = bridge providers answer "offline".
        self._bridge_client_factory = bridge_client_factory
        # Task #0048: ONE shared connection-pooled client for all
        # non-bridge upstream calls (keep-alive / connection reuse).
        # Created lazily under the lock; httpx.Client is thread-safe.
        self._client_lock = threading.Lock()
        self._shared_client: httpx.Client | None = None

    def _upstream_client(self) -> httpx.Client:
        """The shared upstream client, created on first use (Task #0048).

        Double-checked locking keeps concurrent first requests (several
        clients hitting the proxy at once) from building more than one
        client. The client lives for the lifetime of the forwarder - its
        pooled connections are released when the process exits.
        """
        if self._shared_client is None:
            with self._client_lock:
                if self._shared_client is None:
                    self._shared_client = self._client_factory()
        return self._shared_client

    def close(self) -> None:
        """Release the shared upstream client (idempotent).

        Optional cleanup hook: without it the pooled connections die with
        the process. The multi-listener deployment shares one service
        container between its listeners, so no app teardown calls this -
        closing on one surface's shutdown would break the others.
        """
        with self._client_lock:
            if self._shared_client is not None:
                self._shared_client.close()
                self._shared_client = None

    def forward_chat(
        self,
        account: Account,
        body: dict,
        *,
        client: httpx.Client | None = None,
    ) -> ForwardedResponse:
        """Forward one chat completion request (REQ-003).

        ``client`` may be injected for tests (``httpx.MockTransport`` or a
        stub server); otherwise the SHARED connection-pooled client of the
        forwarder is used (Task #0048 - keep-alive across requests and
        clients, never closed per request). Bridge providers
        (Task #0015) always use their per-request relay client - the
        injected ``client`` never bypasses a bridge.
        """
        provider_id, model_id = self._parse_model_ref(account, body)
        provider = self._providers.get(provider_id)
        if provider is None:
            # Same answer as "outside the selection": never confirm what
            # exists in the backend landscape (least privilege, STD-001).
            raise ModelNotReachable("model is not reachable for this account")
        model_ref = f"{provider_id}/{model_id}"
        if not account.allows(provider_id, model_ref):
            raise ModelNotReachable("model is not reachable for this account")
        # HARD-001: the credential comes from the registration only, never
        # from the client request.
        credential = self._providers.get_credential(provider_id)
        upstream_url = f"{provider.base_url}{CHAT_COMPLETIONS_PATH}"
        upstream_body = {**body, "model": model_id}
        headers = {"Content-Type": "application/json", **auth_headers(credential)}
        own_client = client is None
        shared_client = False
        if client is None:
            if provider.type == BRIDGE_PROVIDER_TYPE:
                # Task #0015: the local provider URL is only reachable
                # through the live bridge connection (relay client).
                if self._bridge_client_factory is None:
                    raise BridgeOffline(f"bridge for provider '{provider.name}' is offline")
                client = self._bridge_client_factory(provider.id)
            else:
                # Task #0048: shared pooled client - NOT closed per request.
                client = self._upstream_client()
                shared_client = True
        try:
            try:
                response = client.request("POST", upstream_url, headers=headers, json=upstream_body)
            except BridgeUnavailable as exc:
                # The bridge went offline / the token was revoked between
                # resolution and the call (fixed message, HARD-003).
                raise BridgeOffline(str(exc)) from exc
            except httpx.HTTPError as exc:
                raise ForwardingError(
                    f"provider '{provider.name}' could not be reached ({type(exc).__name__})"
                ) from exc
            usage = extract_token_usage(response)
            return ForwardedResponse(
                status_code=response.status_code,
                body=redact_credential(response.content, credential),
                content_type=response.headers.get("content-type", "application/json"),
                model_ref=model_ref,
                pp=usage[0] if usage is not None else None,
                tg=usage[1] if usage is not None else None,
            )
        finally:
            # Per-request clients (injected ones and bridge relay clients)
            # are closed here; the shared client (Task #0048) is not.
            if own_client and not shared_client:
                client.close()

    def _client_views(self, account: Account):
        """The current account-scoped friendly handles for request resolution."""
        return client_model_views(
            account,
            self._providers.config.list_models(),
            self._providers.config.list_providers(),
        )

    def _parse_model_ref(self, account: Account, body: dict) -> tuple[str, str]:
        """Extract ``(<provider_id>, <model_id>)`` from the request body.

        Full references remain valid. Task #0054 also accepts the friendly
        provider/model selectors and unique bare handles returned to clients;
        legacy opencode sends the latter as a bare model name. Every form is
        resolved inside the account's selection (HARD-004).
        """
        model_ref = body.get("model")
        if not isinstance(model_ref, str) or not model_ref.strip():
            raise InvalidModelReference(
                'request body must contain a non-empty "model" field: '
                "<provider_id>/<model_id> or a unique client model handle"
            )
        ref = model_ref.strip()
        provider_id, separator, model_id = ref.partition("/")
        if not separator:
            return self._resolve_bare_name(account, ref)
        if not provider_id or not model_id:
            raise InvalidModelReference(
                'request body field "model" must have the format '
                "<provider_id>/<model_id>"
            )
        # A selected raw provider id always means a full reference. Otherwise
        # try the friendly selector first; an unknown raw ref still follows
        # the existing not-reachable path below.
        if provider_id not in account.provider_ids:
            matches = matching_client_models(self._client_views(account), ref)
            if len(matches) == 1:
                model = matches[0].model
                return model.provider_id, model.model_id
            if len(matches) > 1:  # pragma: no cover - allocator guarantees uniqueness
                raise InvalidModelReference(f'model selector "{ref}" is ambiguous')
        return provider_id, model_id

    def _resolve_bare_name(self, account: Account, name: str) -> tuple[str, str]:
        """Resolve a bare name to its unique reachable model.

        Task #0019 / ADR-0004: clients (e.g. OpenCode with the openconfig
        export) send the bare model id. Task #0032: a bare name may also
        be an operator-defined ALIAS of a model. Task #0044 / ADR-0005: an
        account-level BINDING (``Account.alias_targets``) wins over
        everything - a bound name resolves to its bound model even when
        several reachable models share the name.

        The name resolves only inside the account's selection (HARD-004
        stays in force): exactly one matching model forwards; no match
        answers like any unreachable model (403, no existence oracle,
        STD-001); several matches (the same name on several reachable
        models, and no binding) answer 400 listing the account's own full
        references for disambiguation. Task #0054 friendly handles are
        resolved first when unique; shared original names keep this behaviour
        (HARD-003/STD-001).
        """
        bound = account.alias_targets.get(name)
        if bound is not None:
            provider_id, _, model_id = bound.partition("/")
            if account.allows(provider_id, bound):
                return provider_id, model_id
            # The binding points outside the selection (only possible when
            # the selection changed underneath a kept binding): answer like
            # any unreachable model - no existence oracle.
            raise ModelNotReachable("model is not reachable for this account")
        # Task #0054: a unique exported handle is an exact client-facing
        # route. Shared original names are deliberately not assigned as
        # handles, so they still reach the existing ambiguity logic below.
        client_matches = matching_client_models(self._client_views(account), name)
        if len(client_matches) == 1:
            model = client_matches[0].model
            return model.provider_id, model.model_id
        if len(client_matches) > 1:  # pragma: no cover - allocator guarantees uniqueness
            raise InvalidModelReference(f'model handle "{name}" is ambiguous')
        matches = [
            model
            for model in self._providers.config.list_models()
            if (model.model_id == name or name in model.aliases)
            and account.allows(model.provider_id, model.ref)
        ]
        if len(matches) == 1:
            return matches[0].provider_id, matches[0].model_id
        if not matches:
            raise ModelNotReachable("model is not reachable for this account")
        refs = ", ".join(sorted(model.ref for model in matches))
        raise InvalidModelReference(
            f'model "{name}" matches several reachable models; '
            f"use the full reference instead: {refs}"
        )
