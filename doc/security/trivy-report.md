# Trivy Vulnerability Report

Task #0064 refresh (2026-12-25). Raw report: `trivy-report.json`.
Trivy version: **0.77.0**.

## Severity Summary

| Severity | Count |
|----------|------:|
| Critical | 0 |
| High | 0 |
| Medium | 0 |
| Low | 0 |
| Unknown | 0 |

No vulnerabilities were reported **in the checked Trivy-generated
reference-SBOM scans**. The reference SBOM was generated explicitly from
`requirements.txt`: CycloneDX 1.7 with 6 components. Source and local
`v0.3.0` tag reference-SBOM scans each reported one result with 0
vulnerabilities.

## Other local scans

- Filesystem reports: 27 successes, 0 failures; no vulnerability or secret
  findings are present in those JSON reports.
- Configuration reports: 20 successes, 0 failures.
- pip-audit 2.10.1 separately reported no known vulnerabilities on both
  trees. Its CycloneDX inventories contain 51 source and 49 tagged-clone
  components. Trivy reports for those pip-audit-generated SBOMs have no
  `Results` section and are **not** clean-scan proof.

## Limits

These are local scans, not a full container scan, hosted-pipeline result,
DAST/pentest, or proof of exploit absence. Exact intended release scope is
pending Task #0057. Hosted GitHub, GitLab, and Azure results and
container/compose builds were not verified. No SBOM schema validation was
performed. Raw evidence is archived under
`/workspace/project/agent-memory/tasks/logs/0064/`.
