---
id: llmproxy-provider-adapter-conventions
kind: knowledge
level: project
binding: informational
topics: providers, adapters, model discovery, conventions
title: llmproxy provider adapter and model discovery conventions
---

# llmproxy provider adapter and model discovery conventions

Facts learned while building the provider registry and model discovery
(Task #0003, REQ-001/REQ-002). Apply these conventions in Tasks #0004-#0005.

## Adapter contract

- Every provider backend is a stateless `ProviderAdapter` subclass
  (`llmproxy/providers/base.py`) with a `type` slug matching the values in
  `KNOWN_PROVIDER_TYPES` (`omlx`, `ollama`, `mtplx`, `vmlx`, `llama-cpp`,
  `lm-studio`, `vllm`).
- Adapters only build requests and parse responses; the `httpx.Client` is
  passed in by the caller. This is what makes stub-based testing possible
  (`httpx.MockTransport` in unit tests, a local `ThreadingHTTPServer` stub
  in integration tests).
- `list_model_ids` raises `ProviderHTTPError` on transport/HTTP failures;
  `probe_model` returns `ModelMetadata` (or None) and may raise - the
  discovery service catches probe failures and degrades to the manual
  parameter path, but never catches listing failures (a broken
  registration must surface loudly).

## Extension point

- `AdapterRegistry` maps type slugs to adapters; `register()` replaces an
  existing type (last registration wins). `default_adapter_registry()`
  pre-fills the seven built-ins from `BUILTIN_ADAPTER_CLASSES`.
- `ProviderRegistry.register` rejects types without an adapter
  (`UnknownProviderTypeError`) - extensibility means "add an adapter",
  never "register an unknown type".

## Credentials

- The credential is stored in the `SecretsStore` only (never in
  `config.json`, never in the `Provider` record). Adapters receive it as a
  parameter and send `Authorization: Bearer <credential>` only when one is
  registered (local loopback providers usually need none).
- Error messages never contain credentials or response bodies:
  `request_json` reports method + URL + status only (HARD-003). Tests prove
  a provider echoing the credential in a 401 body cannot leak it.
- CLI credentials come from `--credential-stdin` or `--credential-env VAR`,
  never from argv (process listings / shell history).

## Provider API shapes (as of Task #0003)

- oMLX, vMLX, MTPLX, vLLM: OpenAI-compatible `GET /v1/models` (ids only) -
  all parameters manual (REQ-002 manual path).
- Ollama: native `GET /api/tags` + `POST /api/show`; context length from
  `model_info` (`llama.context_length` / `context_length`, may be a string);
  modalities not exposed - manual.
- llama.cpp (`llama-server`): `/v1/models` + server-level `/props`
  (`n_ctx`, possibly nested under `default_generation_settings`); older
  builds lack `/props` - probe failure degrades to manual.
- LM Studio: `/v1/models` + catalog `GET /api/v0/models` (0.3.x+);
  `max_context_length` and `type: vlm` (image input + attachment) are
  probed defensively - absent fields stay undetected.

## Model parameters storage

- Scanned models are `ModelInfo` records keyed by `(provider_id, model_id)`
  in the `ConfigStore` (`persist_scan` upserts). Re-scan semantics: fields
  the provider exposes are refreshed; manually selected parameters survive
  the re-scan unless the provider now exposes them. No automatic pruning of
  removed models.
- `ModelInfo.auto_detected` is True only when the provider exposed at least
  one parameter; `ModelScanResult.detected_fields` / `missing_fields` tell
  the operator what to select manually via
  `ModelDiscovery.set_model_parameters` (marks `auto_detected=False`).
- Management CLI: `llmproxy provider add|list|remove`,
  `llmproxy model scan|params` (see `llmproxy/__main__.py`).
