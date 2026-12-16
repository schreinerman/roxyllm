# SBOM Policy — RoxyLLM

> Task #0040 (2026-12-16). EU CRA Art. 13 / Annex I Part II §1 requires a
> machine-readable SBOM maintained throughout the support period. This
> policy defines how RoxyLLM's SBOM is generated, kept current, scanned
> and provided. Tooling per BeST `sbom-cvd-secure-update.md` §1/§1a and
> `cyclonedx.md`.

## Format

**CycloneDX** (JSON), the CRA-preferred format (security-focused, native
vulnerability enrichment). SPDX only if licence-compliance tooling is
added later (YAGNI — not the case today).

## Generation

| Context | Tool | Command |
|---------|------|---------|
| Local reference SBOM (`doc/security/sbom.json`) | trivy | `trivy fs --format cyclonedx --output doc/security/sbom.json .` (run from `project/`) |
| CI pipelines (all three) | cdxgen | `sbom` job: `ghcr.io/cyclonedx/cdxgen:latest` produces `bom.cdx.json`, published as a pipeline artefact |
| Vulnerability scan of the SBOM | trivy | `sca` job: `trivy sbom bom.cdx.json --scanners vuln --exit-code 1 --severity HIGH,CRITICAL --ignore-unfixed` (fail gate, STD-005) |

Minimum elements covered by CycloneDX defaults: component name, version,
supplier (purl), license, hashes, dependency graph (trivy/cdxgen
transitive coverage — 24 components at Task #0039).

## Currency (regeneration triggers)

1. **Every dependency change** (`requirements.txt`, `requirements-dev.txt`,
   `pyproject.toml`) — the reference SBOM is regenerated before the
   change is merged; the CI `sbom`/`sca` jobs regenerate + scan on every
   build regardless.
2. **Every release** — the wheel build attaches the pipeline SBOM
   artefact.
3. The reference file `doc/security/sbom.json` is committed in the repo
   and available to market surveillance authorities on request
   (CRA Art. 13(3)); it is NOT required to be public.

## Scan cadence

- Every pipeline run: SCA gate (fail on HIGH/CRITICAL, ignore-unfixed).
- Weekly (manual or scheduled): re-run the local trivy scan against the
  reference SBOM; new CVEs go through the reachability validation of
  BeST `cve-reachability-validation.md` before they enter
  `risk-register.md`.

## Related obligations

- **CVD policy**: `cvd-policy.md` (product contact info@io-expert.com).
- **security.txt (RFC 9116)**: deployments serve the operator's contact
  at `/.well-known/security.txt` (alias `/security.txt`) from the
  `LLMPROXY_SECURITY_*` environment variables (Task #0040; 404 when
  unconfigured). Template:

  ```text
  Contact: mailto:security@example.org
  Expires: 2027-12-31T23:59:59Z
  Encryption: https://example.org/pgp-key.txt
  Policy: https://example.org/vulnerability-disclosure-policy
  Preferred-Languages: en, de
  ```

- **Secure updates**: `secure-update-policy.md`.