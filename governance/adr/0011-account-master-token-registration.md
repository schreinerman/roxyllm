# ADR-0011: Account master-token registration

- Status: accepted
- Date: 2026-12-30
- Task: #0099 (Account Token)
- Governance: P-001, P-002, P-003, STD-001, STD-004, REQ-004, REQ-012, REQ-100
- Supersedes: ADR-0002 (only its prohibition on client-key minting; the operator management-token model remains unchanged)

## Context and Problem Statement

Task #0099 explicitly requests one master token per account. A holder of that
token must be able to register new ordinary proxy tokens under the same
account without receiving the global operator management token.

ADR-0002 keeps client proxy keys and the operator management token strictly
separate. The new requirement is a deliberate, narrow exception to its
no-minting rule. It must not weaken account scoping, hash-only secret storage,
or the management API boundary.

## Decision Drivers

- Least privilege: a master token can mint ordinary keys for its own account
  only. It cannot mint another master, list keys, revoke keys, or access the
  operator management API.
- Secure by default: missing or invalid credentials return 401; an ordinary
  account key returns 403 on the registration operation.
- One master per account: the operator provisions the master through the
  existing management API or CLI. A second master for the same account is a
  conflict.
- Existing lifecycle: generated plaintext is delivered once, only SHA-256
  hashes are stored, and rotation preserves the master flag.
- KISS: reuse `ProxyKeyRecord`, `AccountService`, and the existing key-created
  response instead of adding a parallel account-secret model.

## Decision Outcome

1. `ProxyKeyRecord` gains `is_master`, defaulting to `false` so existing
   configuration files remain valid. The operator can create a master key with
   the management API or CLI.
2. A new proxy operation, `POST /v1/keys`, accepts a master proxy key as
   `Authorization: Bearer`. The account is derived from the authenticated
   master record; no account identifier is accepted from the caller.
3. The operation creates an ordinary (`is_master: false`) key and returns the
   new plaintext once. It does not expose key hashes, other keys, provider
   credentials, or the management token.
4. `/api/v1/*` remains operator-token-only. In particular, a master token is
   not accepted by the management API.
5. Ordinary proxy keys retain their existing account-scoped model, chat,
   export, rotation, and invalidation behavior. Rotation preserves `is_master`.

## Considered Options

### Reuse `POST /api/v1/keys` with a master-token exception

Rejected: it mixes a delegated account capability into the operator management
surface and makes the authentication dependency more complex. The dedicated
proxy operation keeps the operator boundary intact.

### Store a separate master hash on `Account`

Rejected: it duplicates the existing proxy-key credential lifecycle and requires
a second authentication and rotation path. A flag on the existing key record
reuses proven hash-only storage and lifecycle behavior.

## Consequences

- Positive: account owners can delegate ordinary key registration without
  receiving global operator privileges; existing storage and tests remain the
  foundation.
- Negative: a compromised master token can mint additional ordinary keys for
  its account. This residual risk is recorded in the security risk register;
  revocation and rotation remain available.
- The one-master check retains the `ConfigStore` single-writer assumption; it
  is not multi-process atomic. Concurrent writers to one data directory are
  unsupported.
- The OpenAPI contract, contract tests, HTTP tests, CLI tests, and security
  documentation define the new behavior before release.

## Verification

Task #0099 verifies master provisioning, ordinary-key registration, account
binding, non-master rejection, no master minting, one-master enforcement,
hash-only storage, one-time delivery, rotation preservation, and the unchanged
management API boundary. Evidence is recorded in
`project/agent-memory/tasks/logs/0099/`.
