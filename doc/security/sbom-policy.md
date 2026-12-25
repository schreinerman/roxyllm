# SBOM Policy — RoxyLLM

> Task #0040 (2026-12-16). EU CRA Art. 13 / Annex I Part II §1 requires a
> machine-readable SBOM maintained throughout the support period. This
> policy defines how RoxyLLM's SBOM is generated, kept current, scanned
> and provided. Tooling per BeST `sbom-cvd-secure-update.md` §1/§1a and
> `cyclonedx.md`.
> Task #0064 refresh (2026-12-25) records the local 0.3.0 evidence and
> keeps the two SBOM representations distinct.

## Format

**CycloneDX** (JSON), the CRA-preferred format (security-focused, native
vulnerability enrichment). SPDX only if licence-compliance tooling is
added later (YAGNI — not the case today).

The local reference SBOM is CycloneDX **1.7**. The separate pip-audit
dependency inventories are CycloneDX **1.4**. No SBOM schema validation
was performed in Task #0064.

## Generation

| Context | Tool | Command / evidence |
|---------|------|--------------------|
| Local reference SBOM (`doc/security/sbom.json`) | trivy 0.77.0 | Generated explicitly from `requirements.txt`; final artifact metadata names `requirements.txt`. CycloneDX 1.7, 6 components. |
| Dependency inventory (`doc/security/sbom-pip-audit.json` and archived tag copy) | pip-audit 2.10.1 | CycloneDX 1.4; 51 source components and 49 local-tag components. This is a separate inventory, not the Trivy reference SBOM. |
| CI pipelines (all three) | cdxgen | `sbom` job: `ghcr.io/cyclonedx/cdxgen:latest` produces `bom.cdx.json`, published as a pipeline artefact. Exact-release hosted results are not verified. |
| Vulnerability scan of the SBOM | trivy | `sca` job is configured as `trivy sbom bom.cdx.json --scanners vuln --exit-code 1 --severity HIGH,CRITICAL --ignore-unfixed`. Local reference-SBOM scans reported 0 vulnerabilities. |

The reference SBOM contains 6 components; the broader pip-audit inventories
contain 51 source and 49 tagged-clone components. Full transitive coverage
and schema validation remain open. Source-only `build` and
`pyproject_hooks` entries reflect the tag's older `requirements-dev.txt`.

## Currency (regeneration triggers)

1. **Every dependency change** (`requirements.txt`, `requirements-dev.txt`,
   `pyproject.toml`) — regenerate the appropriate reference SBOM and
   dependency inventory before the change is merged; the CI `sbom`/`sca`
   jobs regenerate + scan on every build regardless.
2. **Every release** — attach the pipeline SBOM artefact only after the
   exact release commit and hosted publication are verified.
3. The reference file `doc/security/sbom.json` is committed in the repo
   and available to market surveillance authorities on request
   (CRA Art. 13(3)); it is NOT required to be public.

## Scan cadence

- Every pipeline run: configured SCA gate (fail on HIGH/CRITICAL,
  ignore-unfixed); exact-release hosted execution remains unverified.
- Weekly (manual or scheduled): re-run the local trivy scan against the
  reference SBOM; new CVEs go through the reachability validation of
  BeST `cve-reachability-validation.md` before they enter
  `risk-register.md`.
- Keep pip-audit as the dependency-audit evidence for pip-audit-generated
  inventories. A Trivy report with no `Results` section for those
  inventories is **not** proof of a clean scan.

## Task #0064 evidence and limits

- Trivy filesystem reports contain 27 successes and 0 failures; config
  reports contain 20 successes and 0 failures. No vulnerability or secret
  findings are present in those JSON reports.
- Trivy scans of the source and local-tag Trivy-generated reference SBOMs
  reported one result with 0 vulnerabilities each.
- Trivy reports for the pip-audit-generated SBOMs have no `Results`
  section and are not clean-scan proof.
- Exact intended release scope is unresolved (Task #0057). Hosted
  GitHub, GitLab, and Azure results, DAST/pentest, and container/compose
  builds were not run. No artifact-signing or schema-validation claim is
  made.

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
