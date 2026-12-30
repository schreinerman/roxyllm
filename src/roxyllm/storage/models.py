"""Persistent data models for roxyllm (foundation for REQ-001..REQ-005).

The models cover providers (REQ-001), model information and parameters
(REQ-002), accounts (REQ-004) and proxy key records (REQ-003).

Security design (governance STD-001, P-003; REQ-100 / HARD-003):

- Secret material (provider credentials, proxy keys in plaintext) is NEVER
  part of these models. Provider credentials live in the ``SecretsStore``
  (separate owner-read-only file); proxy keys are stored only as SHA-256
  hashes in the ``ConfigStore``.
- All values are validated at the system boundary (pydantic), so invalid
  data never reaches the persistent storage.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# Known provider types (REQ-001). The provider list is extensible:
# ``Provider.type`` is a free slug and adapters (Task #0003) decide which
# types they support. This tuple only documents the out-of-the-box set.
# "bridge" (Task #0015) is the provider type of a LOCAL provider that a
# running ``roxyllm bridge`` connection brings into the proxy.
KNOWN_PROVIDER_TYPES: tuple[str, ...] = (
    "omlx",
    "ollama",
    "mtplx",
    "vmlx",
    "llama-cpp",
    "lm-studio",
    "vllm",
    "bridge",
)


class Modality(str, Enum):
    """Input/output modality of a model (REQ-002, openconfig export)."""

    TEXT = "text"
    IMAGE = "image"
    AUDIO = "audio"
    VIDEO = "video"


def _utc_now() -> datetime:
    """Current time as an aware UTC datetime (storage timestamps)."""
    return datetime.now(timezone.utc)


def _new_id() -> str:
    """Fresh random identifier for a new record."""
    return uuid4().hex


class Provider(BaseModel):
    """A registered LLM provider (REQ-001).

    The provider's own authentication credentials are stored separately in
    the ``SecretsStore`` and referenced by ``id`` - they are never part of
    this model (REQ-100, HARD-001).
    """

    id: str = Field(default_factory=_new_id)
    type: str
    name: str
    base_url: str
    created_at: datetime = Field(default_factory=_utc_now)

    @field_validator("type", "name")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be empty")
        return value.strip()

    @field_validator("base_url")
    @classmethod
    def _http_url(cls, value: str) -> str:
        """Validate at the system boundary (STD-001): only http(s) URLs."""
        value = value.strip()
        if not value.startswith(("http://", "https://")):
            raise ValueError("base_url must start with http:// or https://")
        return value.rstrip("/")


class ModelInfo(BaseModel):
    """A model offered by a provider, with its parameters (REQ-002).

    ``auto_detected`` is True when the provider exposed the parameters;
    False when the user selected them manually (REQ-002 manual path).
    """

    provider_id: str
    model_id: str
    display_name: str = ""
    input_modalities: list[Modality] = Field(default_factory=lambda: [Modality.TEXT])
    output_modalities: list[Modality] = Field(default_factory=lambda: [Modality.TEXT])
    attachment: bool = False
    context_limit: int | None = None
    output_limit: int | None = None
    auto_detected: bool = True
    #: Operator-defined alias names (Task #0032). A bare ``model`` name in
    #: a chat completion request resolves to this model when it matches the
    #: model id OR one of its aliases - scoped by the account's selection
    #: (HARD-004), exactly like the bare model id resolution of ADR-0004.
    aliases: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=_utc_now)

    @property
    def ref(self) -> str:
        """Global model reference used by accounts and the openconfig export."""
        return f"{self.provider_id}/{self.model_id}"

    @field_validator("provider_id", "model_id")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be empty")
        return value.strip()

    @field_validator("aliases")
    @classmethod
    def _valid_aliases(cls, values: list[str]) -> list[str]:
        """Aliases are bare names (Task #0032).

        Each alias must be a non-empty string without a ``/`` - a name with
        a slash would look like a full ``<provider_id>/<model_id>``
        reference and is rejected at the system boundary.
        """
        cleaned: list[str] = []
        for value in values:
            value = value.strip()
            if not value:
                raise ValueError("alias must not be empty")
            if "/" in value:
                raise ValueError("alias must not contain '/'")
            cleaned.append(value)
        return cleaned

    @field_validator("context_limit", "output_limit")
    @classmethod
    def _positive_or_none(cls, value: int | None) -> int | None:
        if value is not None and value <= 0:
            raise ValueError("limits must be positive")
        return value


class Account(BaseModel):
    """An account bound to one or more proxy keys (REQ-004).

    ``provider_ids`` and ``model_refs`` are the allowed selection: a proxy
    key maps to this account, and the account limits which providers and
    models are reachable with that key (HARD-004).

    ``alias_targets`` holds account-level alias bindings (Task #0044):
    a bare name (model id or alias) mapped to the ``<provider_id>/<model_id>``
    it resolves to. A binding makes an otherwise AMBIGUOUS name (the same
    alias on several reachable models) route to the operator's choice
    instead of answering 400 (ADR-0004/ADR-0005). A binding only takes
    effect while the bound model stays reachable (HARD-004 stays in force).

    ``default_model`` (Task #0051) is the account's preferred model
    reference ``<provider_id>/<model_id>`` - the ``model`` entry of the
    account's openconfig.json export (null = the first reachable model in
    sorted order). Like the alias bindings it only takes effect while the
    model stays reachable (HARD-004); ``AccountService`` drops an
    unreachable default when the selection changes (fail secure).
    """

    id: str = Field(default_factory=_new_id)
    name: str
    provider_ids: list[str] = Field(default_factory=list)
    model_refs: list[str] = Field(default_factory=list)
    #: Alias name -> ``<provider_id>/<model_id>`` (Task #0044, ADR-0005).
    alias_targets: dict[str, str] = Field(default_factory=dict)
    #: Default model reference for the openconfig export (Task #0051).
    default_model: str | None = None

    @field_validator("name")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be empty")
        return value.strip()

    @field_validator("alias_targets")
    @classmethod
    def _valid_alias_targets(cls, value: dict[str, str]) -> dict[str, str]:
        """Validate the account-level alias bindings (Task #0044, STD-001).

        Keys are bare names: non-empty, no ``/`` (same rule as
        ``ModelInfo.aliases``). Values are full ``<provider_id>/<model_id>``
        references: both sides non-empty. Whether the bound model is
        reachable is a SELECTION question, checked by ``AccountService``
        (the binding may legitimately outlive a temporary selection change
        only within one validated update).
        """
        cleaned: dict[str, str] = {}
        for key, target in value.items():
            name = key.strip()
            ref = target.strip()
            if not name:
                raise ValueError("alias name must not be empty")
            if "/" in name:
                raise ValueError("alias name must not contain '/'")
            provider_id, separator, model_id = ref.partition("/")
            if not separator or not provider_id or not model_id:
                raise ValueError(
                    f"alias target for '{name}' must have the format "
                    "<provider_id>/<model_id>"
                )
            cleaned[name] = f"{provider_id}/{model_id}"
        return cleaned

    @field_validator("default_model")
    @classmethod
    def _valid_default_model(cls, value: str | None) -> str | None:
        """Validate the account default model reference (Task #0051, STD-001).

        ``None`` (no default) is kept; a value must be a full
        ``<provider_id>/<model_id>`` reference with both sides non-empty.
        Whether the model is reachable is a SELECTION question, checked by
        ``AccountService``.
        """
        if value is None:
            return None
        cleaned = value.strip()
        provider_id, separator, model_id = cleaned.partition("/")
        if not separator or not provider_id or not model_id or "/" in model_id:
            raise ValueError(
                "default_model must have the format <provider_id>/<model_id>"
            )
        return f"{provider_id}/{model_id}"

    def allows_model(self, model_ref: str) -> bool:
        """True if the given ``<provider_id>/<model_id>`` reference is allowed.

        Pure model-list check: True only when the reference is explicitly
        listed in ``model_refs``. The proxy request path uses ``allows``
        below, which also enforces the provider selection.
        """
        return model_ref in self.model_refs

    def allows(self, provider_id: str, model_ref: str) -> bool:
        """HARD-004 check for the proxy request path (REQ-004).

        A model is reachable for this account only when

        1. its provider is selected (``provider_id`` in ``provider_ids``), and
        2. either no explicit model selection exists (all models of the
           selected providers are reachable) or ``model_ref`` is listed in
           ``model_refs``.

        Secure by default (STD-001): an account with an empty selection
        reaches nothing.
        """
        if provider_id not in self.provider_ids:
            return False
        if self.model_refs:
            return model_ref in self.model_refs
        return True


class ProxyKeyRecord(BaseModel):
    """A proxy authentication key record (REQ-003, REQ-004).

    Only the SHA-256 hash of the key is stored. The plaintext key is never
    persisted, logged, or returned (REQ-100, HARD-003).
    """

    key_id: str = Field(default_factory=_new_id)
    key_hash: str
    account_id: str
    label: str = ""
    created_at: datetime = Field(default_factory=_utc_now)
    is_master: bool = False

    @field_validator("key_hash")
    @classmethod
    def _sha256_hex(cls, value: str) -> str:
        if len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
            raise ValueError("key_hash must be a lowercase SHA-256 hex digest")
        return value

    @field_validator("account_id")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be empty")
        return value.strip()


class TokenUsageRecord(BaseModel):
    """Persistent PP/TG counters for one token endpoint and model.

    Only record identifiers and aggregate token counts are stored. In
    particular, this model has no plaintext key, key hash, provider
    credential, or other secret field (HARD-003). ``pp`` is the provider's
    standard ``usage.prompt_tokens`` value and ``tg`` is
    ``usage.completion_tokens``; both are strict non-negative integers.
    """

    model_config = ConfigDict(extra="forbid")

    key_id: str
    provider_id: str
    model_ref: str
    pp: int = Field(ge=0, strict=True)
    tg: int = Field(ge=0, strict=True)

    @field_validator("key_id", "provider_id", "model_ref")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be empty")
        return value.strip()

    @model_validator(mode="after")
    def _model_ref_matches_provider(self) -> "TokenUsageRecord":
        provider_id, separator, model_id = self.model_ref.partition("/")
        if not separator or provider_id != self.provider_id or not model_id:
            raise ValueError("model_ref must have the format <provider_id>/<model_id>")
        return self


class BridgeTokenRecord(BaseModel):
    """A bridge token record (Task #0015).

    Same security class as ``ProxyKeyRecord``: only the SHA-256 hash of the
    token is stored. The plaintext token is delivered exactly once at
    creation and is never persisted, logged, or returned (REQ-100,
    HARD-003).
    """

    token_id: str = Field(default_factory=_new_id)
    token_hash: str
    label: str = ""
    created_at: datetime = Field(default_factory=_utc_now)

    @field_validator("token_hash")
    @classmethod
    def _sha256_hex(cls, value: str) -> str:
        if len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
            raise ValueError("token_hash must be a lowercase SHA-256 hex digest")
        return value
