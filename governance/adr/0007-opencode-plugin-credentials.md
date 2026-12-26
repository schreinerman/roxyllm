# ADR-0007: OpenCode plugin credential and rotation boundary

- Status: accepted
- Date: 2026-12-25
- Task: #0073 (OpenCode plugin)
- Governance: P-003, STD-001, P-001

## Context and Problem Statement

OpenCode must offer RoxyLLM as a provider, accept a proxy URL and API key,
scan models, and optionally rotate the proxy API key at a user-selected
interval. The key must remain in OpenCode's native credential store and must
not appear in plugin RPC input/output, TUI status, logs, persisted plugin
settings, or errors.

## Decision

1. The Python installer copies one self-contained plugin package into
   OpenCode's global `plugins/roxyllm/` directory. It does not edit
   `opencode.json`, run npm installation, or handle API keys.
2. The TUI uses OpenCode's native `/connect` key flow for secret entry. Form
   metadata contains only `baseURL` and `rotationIntervalMinutes`; the key is
   stored as the credential value by OpenCode. Subsequent non-secret settings
   use plugin storage, never credential metadata or `opencode.json`.
3. The typed RPC contract has no API-key input or output. Status and errors
   use fixed, redacted messages. Model inventory is sanitized before it is
   published.
4. Rotation reads the currently active OpenCode credential server-side and
   sends it only as the bearer credential to `POST <proxy>/v1/apikey/rotate`.
   The returned new key is passed directly to OpenCode's native credential
   activation flow. Rotation is disabled at interval zero; a positive
   user-entered interval enables it.
5. Published provider inventory uses `sourceConnection`, and the provider is
   reloaded after credential changes so models from an old account are not
   retained.

## Consequences

- OpenCode remains the owner of plaintext credential storage; the plugin does
  not create a second secret store.
- OpenCode v2.3.0's promise plugin context exposes credential activation but
  not credential removal. The proxy invalidates the old key after rotation;
  the plugin does not claim to remove the old OpenCode credential record.
- Every RPC, TUI, and error path must be tested with sentinel old and new keys
  to prove that neither value is disclosed.
