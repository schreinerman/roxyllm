"""Contract test: the OpenAPI contract vs the implemented app (P-002).

The contract ``project/openapi/roxyllm.yaml`` is written FIRST (governance
P-002, API-First); this test keeps the implementation in sync with it:

- every contract path and operation exists in the generated OpenAPI schema;
- every operation the contract protects with ``HTTPBearer`` really declares
  the bearer security scheme in the app;
- ``/health`` stays unauthenticated and ``/ui`` stays a credential-free
  static shell (HARD-002; the UI data lives behind ``/api/v1``);
- the contract's bearer scheme is an HTTP bearer scheme (REQ-003);
- the management surface (Task #0011, REQ-006) is present in contract AND
  app - contract-first (P-002) for the Web UI.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from roxyllm.proxy.server import create_app
from roxyllm.storage.store import ConfigStore, SecretsStore

CONTRACT_PATH = Path(__file__).resolve().parents[2] / "openapi" / "roxyllm.yaml"

#: Operation ids of the management surface (Task #0011, REQ-006) plus the
#: bridge token operations (Task #0015). The generic tests below already
#: cover every contract path/operation; this set pins the management
#: surface explicitly so a dropped management operation fails even if it
#: vanishes from the contract AND the app.
MANAGEMENT_OPERATION_IDS = frozenset(
    {
        "listProviders",
        "registerProvider",
        "unregisterProvider",
        "listProviderModels",
        "scanProviderModels",
        "setModelParameters",
        "listAccounts",
        "createAccount",
        "getAccount",
        "setAccountSelection",
        "removeAccount",
        "listProxyKeys",
        "createProxyKey",
        "revokeProxyKey",
        "listBridges",
        "createBridge",
        "revokeBridge",
        "getStatus",
    }
)

#: Endpoints that legitimately need NO credentials (contract test below).
#: ``/health`` is the liveness probe; ``/ui``, the root ``/`` (Task
#: #0013, REQ-007 - the board opens a preview at its base URL) and
#: ``/webui`` (Task #0016/#0035 - the Web UI location when proxy and
#: web interface share one port) are the Web UI routes - the static
#: SHELL and the Task #0035 forwards between the locations. They carry
#: no configuration data, every read and write goes through the
#: operator-authenticated ``/api/v1`` API, so they need no authentication
#: (HARD-002 protects DATA endpoints; all ``/api/v1`` operations stay
#: bearer-protected).
UNAUTHENTICATED_PATHS = frozenset({"/health", "/ui", "/", "/webui"})


@pytest.fixture(scope="module")
def contract() -> dict:
    with CONTRACT_PATH.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    assert isinstance(data, dict)
    return data


@pytest.fixture(scope="module")
def generated(tmp_path_factory: pytest.TempPathFactory) -> dict:
    directory = tmp_path_factory.mktemp("roxyllm-contract")
    app = create_app(
        config=ConfigStore(directory=directory),
        secrets=SecretsStore(directory=directory),
    )
    return app.openapi()


def test_contract_file_exists() -> None:
    assert CONTRACT_PATH.is_file()


def test_all_contract_operations_are_implemented(contract: dict, generated: dict) -> None:
    for path, methods in contract["paths"].items():
        assert path in generated["paths"], f"contract path {path} missing in the app"
        for method in methods:
            if method.startswith("x-"):
                continue
            assert method in generated["paths"][path], f"{method.upper()} {path} not implemented"


def test_protected_operations_declare_bearer_security(contract: dict, generated: dict) -> None:
    for path, methods in contract["paths"].items():
        for method, operation in methods.items():
            if method.startswith("x-") or not isinstance(operation, dict):
                continue
            generated_operation = generated["paths"][path][method]
            if path in UNAUTHENTICATED_PATHS:
                # HARD-002: /health is the liveness probe; /ui is the static
                # Web UI shell without configuration data (Task #0012).
                assert not operation.get("security")
                assert not generated_operation.get("security")
            else:
                assert operation.get("security") == [{"HTTPBearer": []}]
                assert generated_operation.get("security") == [{"HTTPBearer": []}]


def test_contract_bearer_scheme_is_http_bearer(contract: dict) -> None:
    scheme = contract["components"]["securitySchemes"]["HTTPBearer"]
    assert scheme["type"] == "http"
    assert scheme["scheme"] == "bearer"


def _operation_ids(schema: dict) -> set[str]:
    """All operation ids declared by a (contract or generated) schema."""
    ids: set[str] = set()
    for methods in schema["paths"].values():
        for operation in methods.values():
            if isinstance(operation, dict) and "operationId" in operation:
                ids.add(str(operation["operationId"]))
    return ids


def test_management_operations_exist_in_contract_and_app(contract: dict, generated: dict) -> None:
    """Task #0011 (REQ-006): the management surface is contract-first (P-002).

    Every management operation must appear in the contract AND in the
    generated app schema - the Web UI (Task #0012) builds against the
    contract, so a management operation that exists only in code (or only
    in the contract) breaks this test.
    """
    contract_ids = _operation_ids(contract)
    generated_ids = _operation_ids(generated)
    missing_contract = MANAGEMENT_OPERATION_IDS - contract_ids
    missing_app = MANAGEMENT_OPERATION_IDS - generated_ids
    assert not missing_contract, (
        f"management operations missing in the contract: {sorted(missing_contract)}"
    )
    assert not missing_app, f"management operations missing in the app: {sorted(missing_app)}"


def test_webui_operation_exists_in_contract_and_app(contract: dict, generated: dict) -> None:
    """Task #0012 (REQ-006): the Web UI route is contract-first (P-002).

    ``GET /ui`` serves the operator Web UI shell; it must appear in the
    contract AND in the generated app schema.
    """
    assert "getWebUi" in _operation_ids(contract), "getWebUi missing in the contract"
    assert "getWebUi" in _operation_ids(generated), "getWebUi missing in the app"


def test_webui_root_operation_exists_in_contract_and_app(contract: dict, generated: dict) -> None:
    """Task #0013 (REQ-007): the root route is contract-first (P-002).

    ``GET /`` serves the same Web UI shell (the task board opens a preview
    at its base URL); it must appear in the contract AND in the app schema.
    """
    assert "getWebUiRoot" in _operation_ids(contract), "getWebUiRoot missing in the contract"
    assert "getWebUiRoot" in _operation_ids(generated), "getWebUiRoot missing in the app"


def test_webui_webui_path_operation_exists_in_contract_and_app(
    contract: dict, generated: dict
) -> None:
    """Task #0016: the /webui route is contract-first (P-002).

    ``GET /webui`` serves the same Web UI shell (the dedicated location
    when proxy and web interface share one port); it must appear in the
    contract AND in the app schema.
    """
    assert "getWebUiAtWebui" in _operation_ids(contract), "getWebUiAtWebui missing in the contract"
    assert "getWebUiAtWebui" in _operation_ids(generated), "getWebUiAtWebui missing in the app"
