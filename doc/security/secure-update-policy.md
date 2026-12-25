# Secure Update Policy — RoxyLLM

> Task #0040 (2026-12-16). EU CRA Annex I Part I (security updates) and
> Annex I Part II §5-6 (secure, timely, free-of-charge updates).
> Architecture per BeST `sbom-cvd-secure-update.md` §3, adapted to the
> product's deployment model: **self-hosted server software** — there is
> no manufacturer-operated push channel; updates are operator-driven.
> Task #0064 refresh (2026-12-25) records local evidence and open limits.

## Deployment models and update channels

| Model | Artefact | Update procedure |
|-------|----------|------------------|
| Python wheel | `roxyllm-<version>-py3-none-any.whl` (pure Python, py3-none-any — one file, every architecture) | `pip install --upgrade roxyllm==<version>` from the trusted source (GitLab package registry / built `dist/`) |
| Docker Compose | image `llmproxy:<version-tag>` (never `latest` alone — docker-compose.yml pins the tag) | Update the tag in `docker-compose.yml` (or `.env`), `docker compose up -d --build`; data volume survives |
| From source | git tag | `git checkout <tag>`, reinstall via `install.sh` (only install path, Hard Rule #5) |

The local package and local `v0.3.0` tag are 0.3.0, but Task #0057 has not
defined the exact intended release commit. The checked compose file uses
`llmproxy:0.1.0`; no compose build or image scan was run in Task #0064,
so no claim is made that this image corresponds to the 0.3.0 release.

## Integrity and authenticity

| Control | Status |
|---------|--------|
| Version pinning | Package versions are pinned and tested; dependencies are pinned in `requirements.txt`. The compose image tag and Dockerfile base-image tag are pinned, but the base image is not digest-pinned (S-006). |
| Supply-chain scan of every build | Pipeline `sbom`, `sca`, `secrets`, `sast`, and `iac-scan` jobs are configured. Task #0064 local checks passed in their stated scope; hosted exact-release results are not verified. |
| SBOM published with every release | Pipeline artefact publication is configured; no exact-release hosted publication was verified. Local reference copy: `doc/security/sbom.json`. |
| Transport security | Operator's choice: TLS via reverse proxy for the service itself (HSTS header sent); download channels (GitLab registry, pip index) are TLS by default. |
| Cryptographic artefact signing | **Deferred** — risk R-003 (Low): wheel/image signatures (e.g. cosign) need a registry/infra decision. No signing claim is made. |
| Hash verification | Not verified in Task #0064. pip-audit did not perform hash verification. Docker operators may pin by digest (`image@sha256:...`) as a hardening option; the current base image is tag-pinned (S-006). |

## Rollback protection

Self-hosted server software has no anti-rollback counter (not applicable —
the operator owns the host). Rollback procedure: keep the previous wheel
version / image tag; downgrade is a documented operator action. Data
format is forward-compatible within 0.x (ConfigStore/SecretsStore JSON,
versioned by the storage schema); a downgrade that cannot read the data
dir must restore the backup taken before the update (both manuals).

## Automatic updates

Not provided — justified as a policy decision (Annex I Part I "automatic
security updates *where applicable*"): RoxyLLM runs on infrastructure the
operator owns; a manufacturer push channel would contradict the
self-hosted, no-telemetry design (privacy by design) and the single-tenant
trust model. The operator-controlled update procedures above ARE the
update mechanism. The Web UI/CLI report the running version
(`roxyllm --version`, Web UI footer) so operators can detect drift.
This is not a legal compliance determination.

## Free of charge

All updates, including security updates, are free of charge (Apache-2.0,
no paid tier, no feature gates). This is a policy statement, not a
market-placement verification.

## Support period

Security updates are provided for the **support period: 5 years** from
first market placement (CRA minimum — see `cra-risk-assessment.md` §2).
No first-market-placement date is asserted here. After support ends,
consider releasing the maintenance branch as community support (BeST §5).
End-of-support is announced in the release notes.

## Update verification checklist (operator)

1. Read the release notes (fix list, CVE references).
2. Update via the channel of your deployment (table above).
3. Verify: `roxyllm --version`, `/health` → 200, Web UI loads, one
   chat completion end-to-end.
4. For a release claim, verify the exact intended commit and hosted
   GitHub, GitLab, and Azure results; Task #0057 must define that commit.
5. On failure: roll back to the previous version/tag, restore the data
   backup if the data dir was touched, report the issue per
   `cvd-policy.md` if security-relevant.

## Task #0064 limits

No push, tag publication, artifact signing, container/compose build,
DAST, or penetration test was performed. Local 0.3.0 source/tag checks
do not close these release-level gaps.
