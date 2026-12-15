"""Persistent storage and data models (foundation for REQ-001..REQ-005).

Public API:

- Models: ``Provider``, ``ModelInfo``, ``Modality``, ``Account``,
  ``ProxyKeyRecord``, ``BridgeTokenRecord``, ``KNOWN_PROVIDER_TYPES``.
- Stores: ``ConfigStore`` (providers, models, accounts, proxy key and
  bridge token hashes), ``SecretsStore`` (provider credentials,
  owner-read-only file), ``hash_proxy_key``, ``default_data_dir``,
  ``StorageError``.
"""

from llmproxy.storage.models import (
    KNOWN_PROVIDER_TYPES,
    Account,
    BridgeTokenRecord,
    Modality,
    ModelInfo,
    Provider,
    ProxyKeyRecord,
)
from llmproxy.storage.store import (
    CONFIG_FILE_NAME,
    SECRETS_FILE_NAME,
    ConfigStore,
    SecretsStore,
    StorageError,
    default_data_dir,
    hash_proxy_key,
)

__all__ = [
    "CONFIG_FILE_NAME",
    "SECRETS_FILE_NAME",
    "KNOWN_PROVIDER_TYPES",
    "Account",
    "BridgeTokenRecord",
    "ConfigStore",
    "Modality",
    "ModelInfo",
    "Provider",
    "ProxyKeyRecord",
    "SecretsStore",
    "StorageError",
    "default_data_dir",
    "hash_proxy_key",
]
