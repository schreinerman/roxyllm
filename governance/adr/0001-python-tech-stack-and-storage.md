# ADR-0001: Python tech stack and secure persistent storage design

- Status: accepted
- Date: 2026-12-12
- Task: #0002 (Foundation)
- Governance: P-003 (secure by design), STD-001 (secure by default), STD-004 (NIS2/CRA), STD-002 (cross-platform)

## Context and Problem Statement

llmproxy needs a tech stack (PROJECT.md > Tech Stack was tbd) and a persistent
storage foundation for providers, proxy keys, accounts, models and model
parameters (REQ-001..REQ-005). Provider credentials and proxy keys are secret
material: they must never be logged, printed, or returned in plaintext
(REQ-100, HARD-003), and the client's proxy key must never reach a provider
(HARD-001).

## Decision Drivers

- KISS / YAGNI (P-001, MAInu Hard Rule #15): no external database, no ORM.
- Cross-platform macOS/Linux/WSL (STD-002, Hard Rule #11).
- Secure by default (STD-001): validate at boundaries, least privilege, no
  plaintext secrets at rest.
- Testability in all three CI/CD pipelines (STD-003/STD-005, HARD-005).

## Considered Options

1. Python 3.11+ with pydantic models and JSON-file stores (chosen).
2. Python with SQLite as the storage backend.
3. Node.js/TypeScript stack.

## Decision Outcome

Python 3.11+ (developed and tested on 3.13) with pydantic for validation and
two JSON-file stores in one data directory (`LLMPROXY_DATA_DIR`, default
`~/.llmproxy`):

- `ConfigStore` (`config.json`): providers, models, accounts, proxy key
  records. Proxy keys are stored as SHA-256 hashes only; lookups compare
  hashes in constant time (`hmac.compare_digest`).
- `SecretsStore` (`secrets.json`): provider credential values, separated from
  the config; directory mode 0700, file mode 0600 on POSIX.
- Atomic writes (temp file + `os.replace` + fsync); error messages never
  contain secret values.
- FastAPI/httpx are added in Task #0003/#0004 when the HTTP surface actually
  exists (YAGNI - not a dependency before it is used).

SQLite was rejected for now: JSON files are human-inspectable, dependency-free
and sufficient for the expected data volume; the store API isolates the
storage choice, so switching later does not touch the models. Node was
rejected: the MAInu ecosystem and adapters are Python-first here.

### Positive Consequences

- No secret material in `config.json`; plaintext keys never persist (REQ-100).
- Simple, crash-safe persistence; easy to test (pytest, tmp directories).
- Clear foundation for Tasks #0003-#0005 (registry, auth, export).

### Negative Consequences

- No concurrent-writer safety yet (single-writer assumption; locking added in
  Task #0004 if the proxy becomes multi-process).
- SHA-256 hashing of proxy keys is fast by design; keys must therefore be
  high-entropy (generated with `secrets` in Task #0004), never user-chosen
  low-entropy passphrases.
- File permissions hardening is POSIX-only; on native Windows the user
  profile ACLs protect the directory (WSL is the supported Windows path).

## Pros and Cons of the Options

### Python + pydantic + JSON stores (chosen)
- Good: minimal dependencies, strong validation, cross-platform, fast to test.
- Bad: no built-in concurrency control; manual query logic as data grows.

### Python + SQLite
- Good: transactions, concurrency, queries.
- Bad: extra complexity now (YAGNI); binary file not human-inspectable;
  secret handling still needs the same separation.

### Node.js/TypeScript
- Good: async I/O model fits proxies.
- Bad: diverges from the MAInu/BeST Python track and adapter ecosystem here.

## Links

- `project/src/llmproxy/storage/models.py`, `project/src/llmproxy/storage/store.py`
- `project/agent-memory/REQUIREMENT.md` (REQ-001..REQ-005, REQ-100)
- `MAInu/governance/std-001-secure-by-default.md`, `p-003-secure-by-design.md`