"""Unit tests for server-side request forwarding (REQ-003, HARD-001).

Proves the credential isolation of the proxy against stub providers
(``httpx.MockTransport`` - no network):

- the stub provider receives the REGISTERED provider credential, and the
  client's proxy key never appears in the forwarded request (HARD-001);
- models outside the account's selection are not reachable (HARD-004);
- error messages and echoed credentials never leak (HARD-003);
- a bare model id (no slash) resolves to the unique model of the
  account's selection (Task #0019, ADR-0004) - HARD-004 stays in force;
- a bare name may also be an operator-defined ALIAS of a model
  (Task #0032) - same scoping, same error semantics.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from roxyllm.accounts import AccountService
from roxyllm.providers import ProviderRegistry
from roxyllm.proxy.forwarding import (
    CHAT_COMPLETIONS_PATH,
    ForwardingError,
    InvalidModelReference,
    ModelNotReachable,
    RequestForwarder,
    redact_credential,
)
from roxyllm.proxy.model_views import client_model_views
from roxyllm.storage.models import Account, ModelInfo
from roxyllm.storage.store import ConfigStore, SecretsStore

PROXY_KEY = "sk-proxy-key-do-not-leak-1234567890"
PROVIDER_CREDENTIAL = "provider-secret-credential-98765"


class RecordedRequest:
    """What the stub provider saw."""

    def __init__(self) -> None:
        self.method = ""
        self.url = ""
        self.headers: dict[str, str] = {}
        self.json: dict = {}


def make_forwarder(
    registry: ProviderRegistry, handler
) -> RequestForwarder:
    """Forwarder whose upstream calls hit ``handler`` via MockTransport."""
    return RequestForwarder(
        registry, client_factory=lambda: httpx.Client(transport=httpx.MockTransport(handler))
    )


@pytest.fixture()
def recorded() -> RecordedRequest:
    return RecordedRequest()


@pytest.fixture()
def setup(tmp_path: Path, recorded: RecordedRequest):
    """Registered provider + credential, account with a selection.

    Returns ``(config, secrets, registry, provider, accounts, account)``;
    the default stub transport records what the provider sees and answers
    with an OpenAI-shaped completion whose ``model`` is what was received.
    """
    config = ConfigStore(directory=tmp_path)
    secrets = SecretsStore(directory=tmp_path)
    registry = ProviderRegistry(config, secrets)
    provider = registry.register(
        type="vllm",
        name="Stub vLLM",
        base_url="http://provider.example",
        credential=PROVIDER_CREDENTIAL,
    )
    accounts = AccountService(config)
    account = accounts.create_account(
        "team-a", provider_ids=[provider.id], model_refs=[f"{provider.id}/llama3"]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        recorded.method = request.method
        recorded.url = str(request.url)
        recorded.headers = dict(request.headers)
        recorded.json = json.loads(request.content)
        return httpx.Response(200, json={"id": "chatcmpl-1", "model": recorded.json["model"]})

    forwarder = make_forwarder(registry, handler)
    return config, secrets, registry, provider, accounts, account, forwarder


# --- Credential isolation (REQ-003, HARD-001) ------------------------------------


def test_forward_uses_registered_credential_not_client_key(
    setup, recorded: RecordedRequest
) -> None:
    _, _, _, provider, _, account, forwarder = setup
    response = forwarder.forward_chat(account, {"model": f"{provider.id}/llama3", "messages": []})
    assert response.status_code == 200
    # The stub provider received the registered provider credential ...
    assert recorded.headers["authorization"] == f"Bearer {PROVIDER_CREDENTIAL}"
    assert recorded.method == "POST"
    assert recorded.url == f"http://provider.example{CHAT_COMPLETIONS_PATH}"
    # ... and NEVER the client's proxy key (HARD-001). The client key is
    # not even part of the test's upstream path - it only exists client-side.
    forwarded = repr(recorded.headers) + repr(recorded.json) + recorded.url
    assert PROXY_KEY not in forwarded


def test_model_reference_is_rewritten_to_provider_model_id(setup) -> None:
    _, _, _, provider, _, account, forwarder = setup
    response = forwarder.forward_chat(
        account, {"model": f"{provider.id}/llama3", "messages": [{"role": "user", "content": "hi"}]}
    )
    body = json.loads(response.body)
    assert body["model"] == "llama3"  # the provider sees its own model id


def test_forward_without_registered_credential_sends_no_auth_header(tmp_path: Path) -> None:
    config = ConfigStore(directory=tmp_path)
    secrets = SecretsStore(directory=tmp_path)
    registry = ProviderRegistry(config, secrets)
    provider = registry.register(type="ollama", name="Local", base_url="http://local.example")
    account = Account(name="local-account", provider_ids=[provider.id])
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["headers"] = dict(request.headers)
        return httpx.Response(200, json={"ok": True})

    forwarder = make_forwarder(registry, handler)
    response = forwarder.forward_chat(account, {"model": f"{provider.id}/x"})
    assert response.status_code == 200
    assert "authorization" not in captured["headers"]


# --- Account scoping (REQ-004, HARD-004) ------------------------------------------


def test_model_outside_account_selection_is_not_reachable(setup) -> None:
    _, _, _, provider, _, account, forwarder = setup
    with pytest.raises(ModelNotReachable) as excinfo:
        forwarder.forward_chat(account, {"model": f"{provider.id}/secret-model"})
    assert excinfo.value.status_code == 403


def test_account_without_selection_reaches_nothing(setup) -> None:
    _, _, _, provider, _, _, forwarder = setup
    with pytest.raises(ModelNotReachable):
        forwarder.forward_chat(Account(name="empty"), {"model": f"{provider.id}/llama3"})


def test_model_of_unselected_provider_is_not_reachable(setup) -> None:
    _, _, registry, _, _, _, forwarder = setup
    other = registry.register(type="ollama", name="Other", base_url="http://other.example")
    with pytest.raises(ModelNotReachable):
        forwarder.forward_chat(Account(name="team-a"), {"model": f"{other.id}/llama3"})


def test_unregistered_provider_gets_same_answer_as_outside_selection(setup) -> None:
    _, _, _, _, _, account, forwarder = setup
    with pytest.raises(ModelNotReachable) as excinfo:
        forwarder.forward_chat(account, {"model": "no-such-provider/model"})
    # Never confirm what exists in the backend landscape (STD-001).
    assert "not reachable" in str(excinfo.value)


# --- Input validation and error hygiene -------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"model": ""},
        {"model": "/missing-provider"},
        {"model": "missing-model/"},
        {"model": 42},
    ],
)
def test_invalid_model_reference_rejected(setup, body: dict) -> None:
    _, _, _, _, _, account, forwarder = setup
    with pytest.raises(InvalidModelReference):
        forwarder.forward_chat(account, body)


def test_provider_unreachable_is_safe_502(setup) -> None:
    _, _, registry, provider, _, account, _ = setup

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    forwarder = make_forwarder(registry, handler)
    with pytest.raises(ForwardingError) as excinfo:
        forwarder.forward_chat(account, {"model": f"{provider.id}/llama3"})
    assert excinfo.value.status_code == 502
    # The message never contains the credential (HARD-003).
    assert PROVIDER_CREDENTIAL not in str(excinfo.value)


def test_provider_echoing_credential_is_redacted(setup) -> None:
    _, _, registry, provider, _, account, _ = setup

    def handler(request: httpx.Request) -> httpx.Response:
        # A buggy provider echoes the Authorization header in its body.
        echoed = request.headers.get("authorization", "").removeprefix("Bearer ")
        return httpx.Response(401, json={"error": f"bad credential: {echoed}"})

    forwarder = make_forwarder(registry, handler)
    response = forwarder.forward_chat(account, {"model": f"{provider.id}/llama3"})
    assert response.status_code == 401  # provider status passes through
    assert PROVIDER_CREDENTIAL.encode() not in response.body
    assert b"[redacted]" in response.body


def test_redact_credential_helper() -> None:
    body = b'{"error": "got abc123 and abc123"}'
    assert redact_credential(body, "abc123") == b'{"error": "got [redacted] and [redacted]"}'
    assert redact_credential(body, None) == body
    assert redact_credential(body, "") == body


# --- Bare model id resolution (Task #0019, ADR-0004) --------------------------------


@pytest.fixture()
def landscape(
    tmp_path: Path, recorded: RecordedRequest
):
    """Two providers with overlapping model ids; stub transport records.

    Provider A (vllm) has ``llama3`` + ``qwen3``; provider B (ollama) has
    ``llama3`` + ``mistral`` - ``llama3`` exists on BOTH providers, so a
    bare ``llama3`` is ambiguous for an account selecting both.
    Returns ``(config, registry, provider_a, provider_b, forwarder)``.
    """
    config = ConfigStore(directory=tmp_path)
    secrets = SecretsStore(directory=tmp_path)
    registry = ProviderRegistry(config, secrets)
    provider_a = registry.register(
        type="vllm",
        name="Stub vLLM",
        base_url="http://a.example",
        credential=PROVIDER_CREDENTIAL,
    )
    provider_b = registry.register(
        type="ollama",
        name="Stub Ollama",
        base_url="http://b.example",
        credential="credential-b-0019",
    )
    config.upsert_model(ModelInfo(provider_id=provider_a.id, model_id="llama3"))
    config.upsert_model(ModelInfo(provider_id=provider_a.id, model_id="qwen3"))
    config.upsert_model(ModelInfo(provider_id=provider_b.id, model_id="llama3"))
    config.upsert_model(ModelInfo(provider_id=provider_b.id, model_id="mistral"))

    def handler(request: httpx.Request) -> httpx.Response:
        recorded.method = request.method
        recorded.url = str(request.url)
        recorded.headers = dict(request.headers)
        recorded.json = json.loads(request.content)
        return httpx.Response(200, json={"id": "chatcmpl-1", "model": recorded.json["model"]})

    return config, registry, provider_a, provider_b, make_forwarder(registry, handler)


def test_bare_model_id_resolves_within_single_provider_account(
    landscape, recorded: RecordedRequest
) -> None:
    """The Task #0019 case: one provider selected -> the bare id works."""
    _, registry, provider_a, _, forwarder = landscape
    account = AccountService(registry.config).create_account(
        "solo", provider_ids=[provider_a.id]
    )
    response = forwarder.forward_chat(account, {"model": "qwen3", "messages": []})
    assert response.status_code == 200
    # Routed to provider A with ITS credential; the provider sees its own
    # model id (unchanged for a bare request).
    assert recorded.url == f"http://a.example{CHAT_COMPLETIONS_PATH}"
    assert recorded.headers["authorization"] == f"Bearer {PROVIDER_CREDENTIAL}"
    assert recorded.json["model"] == "qwen3"


def test_bare_model_id_unique_across_selected_providers_resolves(
    landscape, recorded: RecordedRequest
) -> None:
    _, registry, provider_a, provider_b, forwarder = landscape
    accounts = AccountService(registry.config)
    account = accounts.create_account(
        "both", provider_ids=[provider_a.id, provider_b.id]
    )
    # "mistral" exists only on provider B -> unique even with two providers.
    response = forwarder.forward_chat(account, {"model": "mistral"})
    assert response.status_code == 200
    assert recorded.url == f"http://b.example{CHAT_COMPLETIONS_PATH}"
    assert recorded.headers["authorization"] == "Bearer credential-b-0019"


def test_ambiguous_bare_model_id_is_rejected_with_full_refs(landscape) -> None:
    _, registry, provider_a, provider_b, forwarder = landscape
    account = AccountService(registry.config).create_account(
        "both", provider_ids=[provider_a.id, provider_b.id]
    )
    with pytest.raises(InvalidModelReference) as excinfo:
        forwarder.forward_chat(account, {"model": "llama3"})
    assert excinfo.value.status_code == 400
    message = str(excinfo.value)
    # The answer lists the account's OWN full references (it can already
    # see them via GET /v1/models) and never a credential (HARD-003).
    assert f"{provider_a.id}/llama3" in message
    assert f"{provider_b.id}/llama3" in message
    assert PROVIDER_CREDENTIAL not in message


def test_unknown_bare_model_id_answers_not_reachable(landscape) -> None:
    """No match = same answer as any unreachable model (no oracle, STD-001)."""
    _, registry, _, _, forwarder = landscape
    account = AccountService(registry.config).create_account("solo", provider_ids=[])
    with pytest.raises(ModelNotReachable) as excinfo:
        forwarder.forward_chat(account, {"model": "no-such-model"})
    assert excinfo.value.status_code == 403
    assert "not reachable" in str(excinfo.value)


def test_bare_model_id_outside_account_selection_is_not_reachable(landscape) -> None:
    """HARD-004 stays in force: selection scopes the bare-id resolution."""
    _, registry, _, provider_b, forwarder = landscape
    account = AccountService(registry.config).create_account(
        "b-only", provider_ids=[provider_b.id]
    )
    # qwen3 exists on provider A only - outside the account's selection.
    with pytest.raises(ModelNotReachable):
        forwarder.forward_chat(account, {"model": "qwen3"})


def test_bare_model_id_respects_model_refs(landscape, recorded: RecordedRequest) -> None:
    _, registry, provider_a, _, forwarder = landscape
    account = AccountService(registry.config).create_account(
        "refs", provider_ids=[provider_a.id], model_refs=[f"{provider_a.id}/llama3"]
    )
    # llama3 is in the model_refs -> resolves ...
    assert forwarder.forward_chat(account, {"model": "llama3"}).status_code == 200
    # ... qwen3 belongs to the selected provider but NOT to the model_refs.
    with pytest.raises(ModelNotReachable):
        forwarder.forward_chat(account, {"model": "qwen3"})


def test_bare_model_id_is_case_sensitive(landscape) -> None:
    """Exact match only - no fuzzy matching against the model inventory."""
    _, registry, provider_a, _, forwarder = landscape
    account = AccountService(registry.config).create_account(
        "solo", provider_ids=[provider_a.id]
    )
    with pytest.raises(ModelNotReachable):
        forwarder.forward_chat(account, {"model": "LLAMA3"})


# --- Model alias resolution (Task #0032) --------------------------------------------


@pytest.fixture()
def alias_landscape(tmp_path: Path, recorded: RecordedRequest):
    """Provider with two models; ``qwen3`` gets the operator alias ``coder``.

    Provider A (vllm): ``llama3`` + ``qwen3`` (aliases: ``coder``).
    Provider B (ollama): ``mistral`` (aliases: ``writer``).
    Returns ``(config, registry, provider_a, provider_b, forwarder)``.
    """
    config = ConfigStore(directory=tmp_path)
    secrets = SecretsStore(directory=tmp_path)
    registry = ProviderRegistry(config, secrets)
    provider_a = registry.register(
        type="vllm",
        name="Stub vLLM",
        base_url="http://a.example",
        credential=PROVIDER_CREDENTIAL,
    )
    provider_b = registry.register(
        type="ollama",
        name="Stub Ollama",
        base_url="http://b.example",
        credential="credential-b-0032",
    )
    config.upsert_model(
        ModelInfo(provider_id=provider_a.id, model_id="llama3")
    )
    config.upsert_model(
        ModelInfo(provider_id=provider_a.id, model_id="qwen3", aliases=["coder"])
    )
    config.upsert_model(
        ModelInfo(provider_id=provider_b.id, model_id="mistral", aliases=["writer"])
    )

    def handler(request: httpx.Request) -> httpx.Response:
        recorded.method = request.method
        recorded.url = str(request.url)
        recorded.headers = dict(request.headers)
        recorded.json = json.loads(request.content)
        return httpx.Response(200, json={"id": "chatcmpl-1", "model": recorded.json["model"]})

    return config, registry, provider_a, provider_b, make_forwarder(registry, handler)


def test_alias_resolves_to_its_model(alias_landscape, recorded: RecordedRequest) -> None:
    """The bare alias routes to the model - with the provider's own id upstream."""
    _, registry, provider_a, _, forwarder = alias_landscape
    account = AccountService(registry.config).create_account("solo", provider_ids=[provider_a.id])
    response = forwarder.forward_chat(account, {"model": "coder", "messages": []})
    assert response.status_code == 200
    assert recorded.url == f"http://a.example{CHAT_COMPLETIONS_PATH}"
    assert recorded.headers["authorization"] == f"Bearer {PROVIDER_CREDENTIAL}"
    # The provider sees its OWN model id - never the alias.
    assert recorded.json["model"] == "qwen3"


def test_model_id_still_resolves_alongside_aliases(alias_landscape) -> None:
    _, registry, provider_a, _, forwarder = alias_landscape
    account = AccountService(registry.config).create_account("solo", provider_ids=[provider_a.id])
    assert forwarder.forward_chat(account, {"model": "qwen3"}).status_code == 200
    assert forwarder.forward_chat(account, {"model": "llama3"}).status_code == 200


def test_alias_outside_account_selection_is_not_reachable(alias_landscape) -> None:
    """HARD-004 stays in force: aliases resolve only inside the selection."""
    _, registry, _, provider_b, forwarder = alias_landscape
    account = AccountService(registry.config).create_account(
        "b-only", provider_ids=[provider_b.id]
    )
    # "coder" is an alias of a model on provider A - outside this account.
    with pytest.raises(ModelNotReachable) as excinfo:
        forwarder.forward_chat(account, {"model": "coder"})
    assert excinfo.value.status_code == 403
    assert "not reachable" in str(excinfo.value)


def test_alias_respects_model_refs(alias_landscape) -> None:
    _, registry, provider_a, _, forwarder = alias_landscape
    account = AccountService(registry.config).create_account(
        "refs", provider_ids=[provider_a.id], model_refs=[f"{provider_a.id}/llama3"]
    )
    # llama3 is in the model_refs; qwen3 (aliased "coder") is not.
    assert forwarder.forward_chat(account, {"model": "llama3"}).status_code == 200
    with pytest.raises(ModelNotReachable):
        forwarder.forward_chat(account, {"model": "coder"})


def test_alias_matching_several_reachable_models_is_rejected(alias_landscape) -> None:
    """Same alias on two reachable models -> 400 with the own full refs."""
    _, registry, provider_a, provider_b, forwarder = alias_landscape
    # Give provider B's mistral the SAME alias "coder" -> ambiguous.
    mistral = next(
        m for m in registry.config.list_models(provider_b.id) if m.model_id == "mistral"
    )
    mistral.aliases = ["coder"]
    registry.config.upsert_model(mistral)
    account = AccountService(registry.config).create_account(
        "both", provider_ids=[provider_a.id, provider_b.id]
    )
    with pytest.raises(InvalidModelReference) as excinfo:
        forwarder.forward_chat(account, {"model": "coder"})
    message = str(excinfo.value)
    assert f"{provider_a.id}/qwen3" in message
    assert f"{provider_b.id}/mistral" in message
    assert PROVIDER_CREDENTIAL not in message  # HARD-003


# --- Account-level alias bindings (Task #0044, ADR-0005) ----------------------------


@pytest.fixture()
def ambiguous_alias_landscape(alias_landscape):
    """The alias_landscape with "coder" on BOTH reachable models.

    Provider A (vllm): ``qwen3`` (alias ``coder``); provider B (ollama):
    ``mistral`` re-aliased to ``coder`` -> the name is ambiguous without
    a binding. Returns ``(config, registry, provider_a, provider_b,
    forwarder)`` like ``alias_landscape``.
    """
    config, registry, provider_a, provider_b, forwarder = alias_landscape
    mistral = next(
        m for m in registry.config.list_models(provider_b.id) if m.model_id == "mistral"
    )
    mistral.aliases = ["coder"]
    registry.config.upsert_model(mistral)
    return config, registry, provider_a, provider_b, forwarder


def test_alias_binding_resolves_an_ambiguous_name(
    ambiguous_alias_landscape, recorded: RecordedRequest
) -> None:
    """The binding wins: the ambiguous name routes to the bound model."""
    _, registry, provider_a, provider_b, forwarder = ambiguous_alias_landscape
    service = AccountService(registry.config)
    account = service.create_account(
        "both", provider_ids=[provider_a.id, provider_b.id]
    )
    account = service.set_selection(
        account.id, alias_targets={"coder": f"{provider_b.id}/mistral"}
    )
    response = forwarder.forward_chat(account, {"model": "coder", "messages": []})
    assert response.status_code == 200
    # The bound provider/model served the request - with its OWN model id.
    assert recorded.url == f"http://b.example{CHAT_COMPLETIONS_PATH}"
    assert recorded.headers["authorization"] == "Bearer credential-b-0032"
    assert recorded.json["model"] == "mistral"


def test_alias_binding_can_pin_the_other_candidate(
    ambiguous_alias_landscape, recorded: RecordedRequest
) -> None:
    _, registry, provider_a, provider_b, forwarder = ambiguous_alias_landscape
    service = AccountService(registry.config)
    account = service.create_account(
        "both", provider_ids=[provider_a.id, provider_b.id]
    )
    account = service.set_selection(
        account.id, alias_targets={"coder": f"{provider_a.id}/qwen3"}
    )
    assert forwarder.forward_chat(account, {"model": "coder"}).status_code == 200
    assert recorded.url == f"http://a.example{CHAT_COMPLETIONS_PATH}"
    assert recorded.json["model"] == "qwen3"


def test_alias_binding_outside_the_selection_answers_403(ambiguous_alias_landscape) -> None:
    """HARD-004 defense in depth: a binding outside the selection is 403.

    The selection endpoint refuses such bindings (400); this proves the
    request path rejects them too when an account record carries one
    anyway (e.g. config edited outside the API) - no existence oracle.
    """
    _, registry, provider_a, provider_b, forwarder = ambiguous_alias_landscape
    account = Account(
        name="scoped",
        provider_ids=[provider_b.id],
        alias_targets={"coder": f"{provider_a.id}/qwen3"},
    )
    with pytest.raises(ModelNotReachable) as excinfo:
        forwarder.forward_chat(account, {"model": "coder"})
    assert excinfo.value.status_code == 403


def test_alias_binding_still_honours_model_refs(ambiguous_alias_landscape) -> None:
    """A binding to a model outside model_refs is not reachable (HARD-004)."""
    _, registry, provider_a, provider_b, forwarder = ambiguous_alias_landscape
    account = Account(
        name="refs",
        provider_ids=[provider_a.id, provider_b.id],
        model_refs=[f"{provider_b.id}/mistral"],
        alias_targets={"coder": f"{provider_a.id}/qwen3"},
    )
    with pytest.raises(ModelNotReachable):
        forwarder.forward_chat(account, {"model": "coder"})


def test_alias_colliding_with_another_model_id_is_rejected(alias_landscape) -> None:
    """An alias equal to another reachable model's id -> ambiguous (400)."""
    _, registry, provider_a, provider_b, forwarder = alias_landscape
    # Alias "llama3" on provider B's mistral collides with provider A's
    # llama3 model id - both reachable for the account.
    mistral = next(
        m for m in registry.config.list_models(provider_b.id) if m.model_id == "mistral"
    )
    mistral.aliases = ["llama3"]
    registry.config.upsert_model(mistral)
    account = AccountService(registry.config).create_account(
        "both", provider_ids=[provider_a.id, provider_b.id]
    )
    with pytest.raises(InvalidModelReference):
        forwarder.forward_chat(account, {"model": "llama3"})


def test_unknown_alias_answers_not_reachable(alias_landscape) -> None:
    """No match = same answer as any unreachable model (no oracle, STD-001)."""
    _, registry, _, _, forwarder = alias_landscape
    account = AccountService(registry.config).create_account("solo", provider_ids=[])
    with pytest.raises(ModelNotReachable) as excinfo:
        forwarder.forward_chat(account, {"model": "no-such-alias"})
    assert excinfo.value.status_code == 403


def test_alias_is_case_sensitive(alias_landscape) -> None:
    """Exact match only - no fuzzy matching against the aliases."""
    _, registry, provider_a, _, forwarder = alias_landscape
    account = AccountService(registry.config).create_account("solo", provider_ids=[provider_a.id])
    with pytest.raises(ModelNotReachable):
        forwarder.forward_chat(account, {"model": "Coder"})


# --- Friendly client handles (Task #0054) ----------------------------------------


def test_client_handle_and_friendly_selector_route_to_the_same_model(
    alias_landscape, recorded: RecordedRequest
) -> None:
    config, registry, provider_a, _, forwarder = alias_landscape
    account = AccountService(config).create_account("solo", provider_ids=[provider_a.id])
    views = client_model_views(account, config.list_models(), config.list_providers())
    view = next(view for view in views if view.model.ref == f"{provider_a.id}/qwen3")

    assert view.handle == "coder"
    for name in (view.handle, view.selector):
        response = forwarder.forward_chat(account, {"model": name})
        assert response.status_code == 200
        assert recorded.url == f"http://a.example{CHAT_COMPLETIONS_PATH}"
        assert recorded.json["model"] == "qwen3"


def test_duplicate_client_handles_route_without_changing_original_ambiguity(
    ambiguous_alias_landscape, recorded: RecordedRequest
) -> None:
    config, registry, provider_a, provider_b, forwarder = ambiguous_alias_landscape
    account = AccountService(config).create_account(
        "both", provider_ids=[provider_a.id, provider_b.id]
    )
    views = client_model_views(account, config.list_models(), config.list_providers())

    assert len({view.handle for view in views}) == len(views)
    assert "coder" not in {view.handle for view in views}
    for view in views:
        response = forwarder.forward_chat(account, {"model": view.handle})
        assert response.status_code == 200
        assert recorded.json["model"] == view.model.model_id

    # The original shared alias still has the ADR-0004/ADR-0005 behavior.
    with pytest.raises(InvalidModelReference):
        forwarder.forward_chat(account, {"model": "coder"})


def test_friendly_selector_cannot_escape_the_account_selection(alias_landscape) -> None:
    config, registry, provider_a, provider_b, forwarder = alias_landscape
    account = AccountService(config).create_account("b-only", provider_ids=[provider_b.id])
    views = client_model_views(account, config.list_models(), config.list_providers())
    other = next(
        view
        for view in client_model_views(
            Account(name="all", provider_ids=[provider_a.id, provider_b.id]),
            config.list_models(),
            config.list_providers(),
        )
        if view.model.provider_id == provider_a.id
    )

    assert other.selector not in {view.selector for view in views}
    with pytest.raises(ModelNotReachable) as excinfo:
        forwarder.forward_chat(account, {"model": other.selector})
    assert excinfo.value.status_code == 403
