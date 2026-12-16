"""Model discovery and parameter capture (REQ-002).

For every registered provider the ``ModelDiscovery`` service can scan the
supported models:

1. The provider's adapter lists the model ids (``list_model_ids``).
2. If the provider exposes per-model metadata, the adapter probes it
   (``probe_model``) and the parameters are auto-detected. A failing probe
   degrades gracefully to "no metadata" - the provider then follows the
   manual path.
3. Fields the provider does not expose are left to the user: the operator
   selects them via ``set_model_parameters`` (text/image input, text
   output, max context, max output, attachment) - REQ-002 manual path.

``persist_scan`` stores the scanned models per provider in the
``ConfigStore``. A re-scan refreshes the fields the provider exposes and
keeps manually selected parameters for the fields it does not (no automatic
pruning of removed models, YAGNI).

Security design: the provider credential is resolved server-side from the
registration (HARD-001) and never appears in results or error messages
(HARD-003).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import httpx

from roxyllm.bridge.service import BRIDGE_PROVIDER_TYPE
from roxyllm.providers.base import (
    MANUAL_PARAMETER_FIELDS,
    ModelMetadata,
    ModelNotFoundError,
    ProviderAdapter,
    UnknownProviderTypeError,
)
from roxyllm.providers.http import ProviderHTTPError, make_client
from roxyllm.providers.registry import AdapterRegistry, default_adapter_registry
from roxyllm.storage.models import Modality, ModelInfo, Provider
from roxyllm.storage.store import ConfigStore, SecretsStore


@dataclass
class ModelScanResult:
    """One scanned model: the record plus which fields were auto-detected.

    ``detected_fields`` lists the parameters the provider exposed;
    ``missing_fields`` lists the parameters the user still has to select
    manually (REQ-002). ``auto_detected`` is True when the provider
    exposed at least one parameter.
    """

    model: ModelInfo
    detected_fields: list[str] = field(default_factory=list)
    missing_fields: list[str] = field(default_factory=list)

    @property
    def auto_detected(self) -> bool:
        return bool(self.detected_fields)


class ModelDiscovery:
    """Scans providers for models and captures their parameters (REQ-002)."""

    def __init__(
        self,
        config: ConfigStore,
        secrets: SecretsStore,
        adapters: AdapterRegistry | None = None,
        *,
        bridge_client_factory: Callable[[str], httpx.Client] | None = None,
    ) -> None:
        self.config = config
        self.secrets = secrets
        self.adapters = adapters if adapters is not None else default_adapter_registry()
        # Task #0015: builds the relay client of a bridge provider (takes
        # the provider id). Bridge providers are only reachable through
        # their live bridge connection; None = direct client (the local
        # URL then has to be reachable from this process).
        self._bridge_client_factory = bridge_client_factory

    # --- Scanning ------------------------------------------------------------

    def scan(
        self,
        provider: Provider,
        *,
        client: httpx.Client | None = None,
    ) -> list[ModelScanResult]:
        """Scan the models offered by ``provider`` (no persistence).

        ``client`` may be injected for tests (stub providers); otherwise a
        fresh HTTP client is created and closed after the scan. Bridge
        providers (Task #0015) get their relay client unless one is
        injected.
        """
        adapter = self._adapter_for(provider)
        credential = self.secrets.get_credential(provider.id)
        own_client = client is None
        if client is None:
            client = self._make_scan_client(provider)
        try:
            model_ids = adapter.list_model_ids(client, provider, credential)
            results: list[ModelScanResult] = []
            for model_id in model_ids:
                metadata = self._safe_probe(adapter, client, provider, credential, model_id)
                results.append(self._build_result(provider, model_id, metadata))
            return results
        finally:
            if own_client:
                client.close()

    def _make_scan_client(self, provider: Provider) -> httpx.Client:
        """The HTTP client for one scan (direct or bridge relay)."""
        if provider.type == BRIDGE_PROVIDER_TYPE and self._bridge_client_factory is not None:
            return self._bridge_client_factory(provider.id)
        return make_client()

    def persist_scan(
        self,
        provider: Provider,
        *,
        client: httpx.Client | None = None,
    ) -> list[ModelScanResult]:
        """Scan ``provider`` and store the models in the ``ConfigStore``.

        Re-scan semantics: fields the provider exposes are refreshed; fields
        the operator selected manually survive the re-scan unless the
        provider now exposes them. Returns the scan results
        (``result.model`` holds the stored record).
        """
        results = self.scan(provider, client=client)
        for result in results:
            existing = self._find_model_optional(provider.id, result.model.model_id)
            result.model = self._merge_scan_with_existing(result, existing)
            self.config.upsert_model(result.model)
        return results

    # --- Manual parameter path (REQ-002) --------------------------------------

    def set_model_parameters(
        self,
        provider_id: str,
        model_id: str,
        *,
        input_modalities: list[Modality | str] | None = None,
        output_modalities: list[Modality | str] | None = None,
        attachment: bool | None = None,
        context_limit: int | None = None,
        output_limit: int | None = None,
        aliases: list[str] | None = None,
    ) -> ModelInfo:
        """Let the user select model parameters manually (REQ-002).

        Only the given fields are changed; the model is marked
        ``auto_detected=False`` because the operator - not the provider -
        supplied them. ``aliases`` (Task #0032) are operator-defined names
        a bare request model may resolve to. Raises ``ModelNotFoundError``
        when the model is not registered for the provider (run
        ``persist_scan`` first).
        """
        existing = self._find_model(provider_id, model_id)
        updates: dict[str, object] = {"auto_detected": False}
        if input_modalities is not None:
            self._require_non_empty(input_modalities, "input_modalities")
            updates["input_modalities"] = input_modalities
        if output_modalities is not None:
            self._require_non_empty(output_modalities, "output_modalities")
            updates["output_modalities"] = output_modalities
        if attachment is not None:
            updates["attachment"] = attachment
        if context_limit is not None:
            updates["context_limit"] = context_limit
        if output_limit is not None:
            updates["output_limit"] = output_limit
        if aliases is not None:
            updates["aliases"] = aliases
        merged = {**existing.model_dump(), **updates}
        return self.config.upsert_model(ModelInfo.model_validate(merged))

    # --- Internals -------------------------------------------------------------

    def _adapter_for(self, provider: Provider) -> ProviderAdapter:
        adapter = self.adapters.get(provider.type)
        if adapter is None:
            raise UnknownProviderTypeError(f"no adapter for provider type '{provider.type}'")
        return adapter

    def _safe_probe(
        self,
        adapter: ProviderAdapter,
        client: httpx.Client,
        provider: Provider,
        credential: str | None,
        model_id: str,
    ) -> ModelMetadata | None:
        """Probe metadata, degrading to None on provider errors.

        A probe failure means "the provider does not expose metadata for
        this model" - the manual path applies (REQ-002). Listing failures
        are NOT caught here: a broken registration must surface loudly.
        """
        try:
            return adapter.probe_model(client, provider, credential, model_id)
        except ProviderHTTPError:
            return None

    def _build_result(
        self,
        provider: Provider,
        model_id: str,
        metadata: ModelMetadata | None,
    ) -> ModelScanResult:
        if metadata is None:
            model = ModelInfo(
                provider_id=provider.id,
                model_id=model_id,
                display_name=model_id,
                auto_detected=False,
            )
            detected: list[str] = []
        else:
            detected = metadata.detected_fields()
            model = ModelInfo(
                provider_id=provider.id,
                model_id=model_id,
                display_name=metadata.display_name or model_id,
                input_modalities=metadata.input_modalities or [Modality.TEXT],
                output_modalities=metadata.output_modalities or [Modality.TEXT],
                attachment=metadata.attachment if metadata.attachment is not None else False,
                context_limit=metadata.context_limit,
                output_limit=metadata.output_limit,
                auto_detected=bool(detected),
            )
        missing = [name for name in MANUAL_PARAMETER_FIELDS if name not in detected]
        return ModelScanResult(model=model, detected_fields=detected, missing_fields=missing)

    def _find_model(self, provider_id: str, model_id: str) -> ModelInfo:
        model = self._find_model_optional(provider_id, model_id)
        if model is None:
            raise ModelNotFoundError(
                f"model '{model_id}' is not registered for provider '{provider_id}' "
                f"(run a model scan first)"
            )
        return model

    def _find_model_optional(self, provider_id: str, model_id: str) -> ModelInfo | None:
        for model in self.config.list_models(provider_id):
            if model.model_id == model_id:
                return model
        return None

    @staticmethod
    def _merge_scan_with_existing(result: ModelScanResult, existing: ModelInfo | None) -> ModelInfo:
        """Refresh exposed fields, keep manually selected ones (REQ-002).

        A re-scan must not silently discard parameters the operator chose
        manually: while the stored record is manual (``auto_detected=False``
        or the value was set via ``set_model_parameters``), undetected
        fields keep their stored value.
        """
        if existing is None:
            return result.model
        data = result.model.model_dump()
        if not existing.auto_detected:
            existing_data = existing.model_dump()
            for field_name in MANUAL_PARAMETER_FIELDS:
                if field_name not in result.detected_fields:
                    data[field_name] = existing_data[field_name]
        # Aliases are operator-defined (Task #0032) - no provider ever
        # exposes them, so they ALWAYS survive a re-scan.
        data["aliases"] = list(existing.aliases)
        data["auto_detected"] = result.auto_detected
        return ModelInfo.model_validate(data)

    @staticmethod
    def _require_non_empty(values: list[Modality | str], name: str) -> None:
        if not values:
            raise ValueError(f"{name} must not be empty")
