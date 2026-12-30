---
id: roxyllm-storage-conventions
kind: knowledge
level: project
binding: informational
topics: storage, config, secrets, data model, conventions
title: roxyllm persistent storage conventions
---

# roxyllm persistent storage conventions

Facts learned while building the storage foundation (Task #0002). Apply these
conventions in Tasks #0003-#0005.

## Data directory

- Environment variable `LLMPROXY_DATA_DIR` overrides the directory; default
  `~/.llmproxy` (`roxyllm.storage.store.default_data_dir`).
- Directory is created mode `0o700` on POSIX; `config.json` and `secrets.json`
  are written mode `0o600` (atomic: temp file + `os.replace` + fsync).

## Two stores, one directory

- `ConfigStore` (`config.json`): sections `providers`, `models`, `accounts`,
  `proxy_keys`. No secret material. Records are pydantic models
  (`Provider`, `ModelInfo`, `Account`, `ProxyKeyRecord`).
- `SecretsStore` (`secrets.json`): provider credential values keyed by
  provider id. Values are write-only through the API; never log them, never
  put them in error messages (REQ-100, HARD-003).

## Proxy keys

- Stored as SHA-256 hashes only (`hash_proxy_key`); resolution via
  `ConfigStore.resolve_proxy_key` with `hmac.compare_digest`.
- Keys must be high-entropy (generate with `secrets` module in Task #0004).
- `add_proxy_key` requires an existing account and rejects duplicates;
  `remove_account` cascades key records; `remove_provider` cascades models.
- Task #0099/ADR-0011 adds backward-compatible `ProxyKeyRecord.is_master`
  (default `false`), one-master-per-account enforcement, and rotation
  preservation. The check retains the ConfigStore single-writer assumption and
  is not multi-process atomic.
- Provider credentials are NOT cascade-deleted by `remove_provider` (stores
  are independent) - the registration API must delete them explicitly.

## Model references

- Global model reference format: `<provider_id>/<model_id>` (`ModelInfo.ref`);
  accounts select models via `model_refs` and providers via `provider_ids`.

## Validation boundary

- All input is validated by pydantic models at the store boundary (STD-001):
  `base_url` must be http(s), limits positive, `key_hash` lowercase SHA-256.
- `Provider.type` is a free slug (extensible, REQ-001); built-in types are
  documented in `KNOWN_PROVIDER_TYPES`.