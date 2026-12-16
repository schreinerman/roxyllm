# Secure Update Policy — RoxyLLM

> Task #0040 (2026-12-16). EU CRA Annex I Part I (security updates) and
> Annex I Part II §5-6 (secure, timely, free-of-charge updates).
> Architecture per BeST `sbom-cvd-secure-update.md` §3, adapted to the
> product's deployment model: **self-hosted server software** — there is
> no manufacturer-operated push channel; updates are operator-driven.

## Deployment models and update channels

| Model | Artefact | Update procedure |
|-------|----------|------------------|
| Python wheel | `roxyllm-<version>-py3-none-any.whl` (pure Python, py3-none-any — one file, every architecture) | `pip install --upgrade roxyllm==<version>` from the trusted source (GitLab package registry / built `dist/`) |
| Docker Compose | image `llmproxy:<version-tag>` (never `latest` alone — docker-compose.yml pins the tag) | Update the tag in `docker-compose.yml` (or `.env`), `docker compose up -d --build`; data volume survives |
| From source | git tag | `git checkout <tag>`, reinstall via `install.sh` (only install path, Hard Rule #5) |

## Integrity and authenticity

| Control | Status |
|---------|--------|
| Version pinning | Yes — compose image tag pinned; wheels versioned (`roxyllm.__version__` pinned to pyproject by `test_packaging.py`); dependencies fully pinned (requirements.txt) |
| Supply-chain scan of every build | Yes — pipeline `sbom` + `sca` + `secrets` + `sast` + `iac-scan` jobs; high+ findings fail the build (STD-005) |
| SBOM published with every release | Yes — pipeline artefact (30 days); `doc/security/sbom.json` reference copy |
| Transport security | Operator's choice: TLS via reverse proxy for the service itself (HSTS header sent); download channels (GitLab registry, pip index) are TLS by default |
| Cryptographic artefact signing | **Deferred** — risk R-003 (Low): pipelines pin dependencies and publish SBOMs, but wheel/image signatures (e.g. cosign) need a registry/infra decision. Documented accepted gap; recommended for the mid-term roadmap. |
| Hash verification | `pip install` verifies wheel hashes from the index; Docker operators may pin by digest (`image@sha256:...`) — documented as a hardening option |

## Rollback protection

Self-hosted server software has no anti-rollback counter (not applicable —
the operator owns the host). Rollback procedure: keep the previous wheel
version / image tag; downgrade is a documented operator action. Data
format is forward-compatible within 0.x (ConfigStore/SecretsStore JSON,
versioned by the storage schema); a downgrade that cannot read the data
dir must restore the backup taken before the update (both manuals).

## Automatic updates

Not provided — justified (Annex I Part I "automatic security updates
*where applicable*"): RoxyLLM runs on infrastructure the operator owns;
a manufacturer push channel would contradict the self-hosted,
no-telemetry design (privacy by design) and the single-tenant trust
model. The operator-controlled update procedures above ARE the secure
update mechanism; the Web UI/CLI report the running version
(`roxyllm --version`, Web UI footer) so operators can detect drift.

## Free of charge

All updates, including security updates, are free of charge (Apache-2.0,
no paid tier, no feature gates).

## Support period

Security updates are provided for the **support period: 5 years** from
first market placement (CRA minimum — see `cra-risk-assessment.md` §2).
After support ends, consider releasing the maintenance branch as
community support (BeST §5). End-of-support is announced in the release
notes.

## Update verification checklist (operator)

1. Read the release notes (fix list, CVE references).
2. Update via the channel of your deployment (table above).
3. Verify: `roxyllm --version`, `/health` → 200, Web UI loads, one
   chat completion end-to-end.
4. On failure: roll back to the previous version/tag, restore the data
   backup if the data dir was touched, report the issue per
   `cvd-policy.md` if security-relevant.