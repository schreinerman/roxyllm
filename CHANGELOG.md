# Changelog

All notable changes to RoxyLLM are documented here. Version numbers follow
Semantic Versioning. Each release section names the commits used for the
comparison; a local tag does not imply that the tag was pushed.

## [Unreleased]

## [0.3.4] - 2026-12-30

Comparison: `a26321d441a2d5efb031eeca52dfdf4ee70e5268` (published tag `v0.3.3`)
to the release commit tagged `v0.3.4`.

### Added

- Buffered SSE provider responses now contribute final PP/TG usage; the Web UI
  status includes compact K/M/B/T counts, accessible responsive states, and
  packaged RoxyLLM branding (Tasks #0087, #0094, and #0096).
- Provider-independent OpenCode routing with logical provider handles and
  account-default aliases (Tasks #0093 and #0098; ADR-0009 and ADR-0010).
- Operator-provisioned account master tokens can register ordinary keys only
  within their own account (Task #0099; ADR-0011).
- Re-create controls for proxy keys and bridge tokens preserve credential IDs
  and metadata, invalidate old secrets, and provide one-time copyable
  replacements (Task #0100).
- Requirement traceability now covers the later bridge, listener, routing,
  status, key lifecycle, OpenCode, branding, and packaging features
  (Task #0095).

### Changed

- OpenCode V2 export emits one logical `providers` block with consistent
  concrete handles and a reserved `default` entry (Task #0098).
- Synchronized the package, runtime, OpenCode plugin, and OpenAPI versions to
  `0.3.4` (Task #0101).
- Updated current installation, user, operations, and requirement-mapping
  documentation and rebuilt the affected PDFs (Task #0101).

## [0.3.3] - 2026-12-26

Comparison: `d5537d8eedacf16fcd991fdc0ae38b7c0364398c` (published tag `v0.3.2`)
to the release commit tagged `v0.3.3`.

### Added

- Automatic interval-based rotation of dedicated bridge tokens for config-file
  usage, with atomic credential updates, CLI precedence, and reconnect handling
  (Task #0089).
- A sourced market comparison of RoxyLLM, LiteLLM, and representative gateway
  and aggregation products (Task #0090).

### Changed

- Synchronized the package, runtime, OpenCode plugin, and OpenAPI versions to
  `0.3.3` (Task #0091).
- Updated current installation, user, operations, market-comparison, and
  requirement-mapping documentation and rebuilt the affected PDFs (Task #0091).

## [0.3.2] - 2026-12-26

Comparison: `db70cc3efc48e61f1f2895768750930cf0b80258` (published tag `v0.3.1`)
to the release commit tagged `v0.3.2`.

### Added

- Persistent PP/TG token usage counters per token endpoint, model, provider,
  and proxy key in `usage.json`. Status exposes the aggregates, and the Web UI
  and management API provide authenticated model/provider reset controls
  (Task #0087).
- Safe JUnit XML parsing with `defusedxml` for requirement traceability and
  regression coverage for XML entity handling (Task #0084).

### Changed

- Synchronized the package, runtime, OpenCode plugin, and OpenAPI versions to
  `0.3.2` (Task #0086).
- Updated current installation, user, operations, requirement-mapping, and
  security documentation and rebuilt the affected PDFs (Task #0086).

### Documentation

- Use repository-relative PNG logo references in the root and documentation
  Markdown files (Task #0088).

## [0.3.1] - 2026-12-26

Comparison: `2553677f121569ce874b3caa978de99e0597f300` (local tag `v0.3.0`)
to the release commit tagged `v0.3.1` (local; not pushed).

### Added

- `roxyllm download opencode-config` downloads an authenticated OpenCode
  configuration, creates a timestamped backup, and supports an explicit file
  target with `-f/--file` (Task #0070).
- `roxyllm apikey rotate` and `roxyllm apikey invalidate` manage the current
  proxy key. Rotation returns the new key once and can selectively update an
  OpenCode configuration with `--update-opencode` (Task #0071).
- Native collapsible groups for providers, accounts, proxy keys, and bridges
  in the Web UI. Groups start closed and explicit open state survives
  refreshes (Task #0067).
- Provider credential set, replace, and remove support without unregistering
  the provider or deleting its models (Task #0068).
- Active-model status visibility with aggregate client counts and timestamps,
  without exposing raw selectors, fingerprints, credentials, or key material
  (Task #0069).
- OpenCode CLI skill and plugin integration with provider registration, model
  discovery, and opt-in API-key rotation (Tasks #0072 and #0073).
- Independent WebUI, proxy, and bridge listeners plus optional exact hostname
  and client-IP allowlists (Task #0079).

### Changed

- Aligned runtime API operation IDs with the API contract and added exact
  contract/runtime equality tests for both app factories (Task #0065).
- Added the requirement-to-test mapping, Markdown report generator, and report
  publication to GitHub Actions, GitLab CI, and Azure Pipelines (Task #0061).
- GitHub Actions and Azure test jobs now install the package with
  `python -m pip install -e .` before pytest (Task #0060).
- Updated packaging metadata and installation documentation for direct CLI
  use and future PyPI installation (Task #0056).
- Synchronized the package, runtime, OpenCode plugin, and OpenAPI versions to
  `0.3.1` and added a regression test for contract/runtime version equality
  (Task #0078).

### Security

- Disabled FastAPI's automatic `/openapi.json`, `/docs`,
  `/docs/oauth2-redirect`, and `/redoc` routes in both app factories. In-process
  schema generation remains available for contract tests (Task #0066).

### Documentation and verification

- Refreshed security and consistency documentation with local verification
  evidence. Hosted pipeline results, DAST/pentest, and container/compose builds
  remain separate open checks (Tasks #0058 and #0064).
- Updated current installation and operations documentation and rebuilt the
  affected PDFs for RoxyLLM 0.3.1 (Task #0078).

## [0.3.0] - 2026-12-25

Comparison: `6117960263171d1aa959ac84a6ba21b6e98b9587` (0.2.0) to
`2553677f121569ce874b3caa978de99e0597f300` (local tag `v0.3.0`). The tag has
not been pushed to the remote.

### Added

- Friendly client model handles, account default models, model aliases, and
  account-level alias bindings with account-scoped resolution (Tasks #0032,
  #0044, #0051, and #0054; ADR-0005 and ADR-0006). Aliases survive provider
  re-scans.
- Web UI bridge-token management, bridge-local provider credentials, bridge
  JSON configuration, and daemon mode (Tasks #0031, #0033, and #0034).
- Status API token backward paths and anonymized machine visibility (Task
  #0038).
- One shared upstream HTTP connection pool for proxy forwarding, avoiding a
  new connection for every chat completion (Task #0048).
- Security response headers, operator-supplied `security.txt`, and the CRA and
  cybersecurity artifact set (Tasks #0039 and #0040).
- Local `deploy.sh`, split/shared-port configuration, and the test-server port
  layout (Tasks #0035, #0043, and #0046).
- Apache-2.0 licensing and packaging metadata (Task #0036).

### Changed

- Set the package and runtime version to `0.3.0` (Task #0059).
- Updated the Web UI, API contract, and documentation for the features
  above.

### Documentation

- Added the marketing overview and refreshed the user, operations, getting
  started, and security documentation (Tasks #0036 and #0047).

## [0.2.0] - 2026-12-16

Comparison: `e0699e36510ed2637df689064ed95e6a1245ed3c` (0.1.0) to
`6117960263171d1aa959ac84a6ba21b6e98b9587` (0.2.0 version commit).

### Added

- V2-native `openconfig.json` export with full routing references and the
  status API with client-activity counts (Tasks #0017 and #0020).
- The RoxyLLM distribution/package rename and one `roxyllm` CLI with `proxy`
  and `bridge` subcommands (Task #0026).
- Pure-Python wheel artifacts and versioned build output (Task #0027).
- English documentation and the initial logo asset set (Tasks #0029 and
  #0030).

### Changed

- Renamed the distribution from `llmproxy` to `roxyllm`, removed the old
  console scripts, and moved the import package to `roxyllm` (Task #0026).

## [0.1.0] - 2026-12-15

Initial checked-in baseline: `e0699e36510ed2637df689064ed95e6a1245ed3c`, under
the distribution name `llmproxy`.

### Added

- Initial provider registration and model discovery, account-scoped proxy
  authentication, request forwarding, OpenCode configuration export, Web UI and
  management API, and outbound provider bridge functionality.
