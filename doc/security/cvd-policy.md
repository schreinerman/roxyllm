# Coordinated Vulnerability Disclosure (CVD) Policy — RoxyLLM

> Task #0039 (2026-12-16). Aligned with ISO/IEC 29147 and ISO/IEC 30111
> and with the EU CRA (Regulation (EU) 2024/2847, Art. 13) handling of
> vulnerabilities; see BeST `sbom-cvd-secure-update.md` §2.
>
> **This CVD policy is the MANUFACTURER's policy for the RoxyLLM product
> and is valid for RoxyLLM only.** It does not cover deployments,
> operators, or third-party services built on top of RoxyLLM. The
> operator of a RoxyLLM deployment must make sure a valid `security.txt`
> (RFC 9116) is supplied at the deployed endpoint — RoxyLLM serves it at
> `/.well-known/security.txt` from operator-supplied configuration
> (see "security.txt for deployments" below, Task #0040).

## Reporting a vulnerability

**Contact:** info@io-expert.com (Manuel Schreiner, project owner)

Please include:

1. A description of the issue and its impact (confidentiality,
   integrity, availability).
2. Reproduction steps: version/commit (`roxyllm --version`, wheel name,
   or git sha), deployment mode (local Python, Docker Compose,
   split/shared-port), and a minimal proof of concept.
3. Your assessment of CVSS v3.1 base score, if available.

For sensitive reports, use the contact above and note "sensitive" in the
subject line; we will arrange encrypted communication if needed.

## Our commitment

- **Acknowledgement:** within 3 business days.
- **Triage:** we confirm or decline the report within 7 business days.
- **Fix timeline:** Critical/High vulnerabilities are fixed before the
  next release (the CI security gate blocks release on `high`+ findings,
  STD-005); Medium/Low are scheduled and tracked in
  `doc/security/risk-register.md`.
- **Disclosure:** we ask reporters to keep details confidential until a
  fix or 90 days (whichever comes first) have passed. We credit
  reporters in the release notes unless they prefer anonymity.

## Safe harbor

We will not pursue legal action against researchers who:

- act in good faith and avoid privacy violations, data destruction, and
  service degradation;
- only access and modify data with the explicit permission of the
  system owner (RoxyLLM is self-hosted — test only systems you operate
  or are authorized to test);
- report findings through this policy and give us the opportunity to
  remediate before public disclosure.

## Scope

In scope: the RoxyLLM proxy server, management API, Web UI, provider
bridge, CLI, packaging (wheel/Docker image), and the CI pipelines of
this repository.

Out of scope: vulnerabilities in third-party LLM providers behind the
proxy (report those to the provider), social engineering, and findings
from automated scanners without a working proof of concept.

## security.txt for deployments (RFC 9116, Task #0040)

RoxyLLM serves the vulnerability disclosure contact file at
`/.well-known/security.txt` (alias `/security.txt`) from the
operator-supplied environment variables (docker-compose.yml forwards
them; see `.env.example`):

| Variable | RFC 9116 field | Notes |
|---|---|---|
| `LLMPROXY_SECURITY_CONTACT` | `Contact` | REQUIRED — `mailto:`, `https:` or `callto:` URI |
| `LLMPROXY_SECURITY_EXPIRES` | `Expires` | ISO-8601; empty = default of one year from start |
| `LLMPROXY_SECURITY_ENCRYPTION` | `Encryption` | optional (PGP key URL) |
| `LLMPROXY_SECURITY_POLICY` | `Policy` | optional (your CVD policy URL) |
| `LLMPROXY_SECURITY_ACKNOWLEDGMENTS` | `Acknowledgments` | optional |
| `LLMPROXY_SECURITY_CANONICAL` | `Canonical` | optional |
| `LLMPROXY_SECURITY_LANGUAGES` | `Preferred-Languages` | optional |

Without a valid `LLMPROXY_SECURITY_CONTACT` the endpoints answer 404 —
RoxyLLM never invents disclosure data. The manufacturer's CVD for the
RoxyLLM product itself remains this document (info@io-expert.com).

## Supported versions

The latest released wheel (currently 0.2.x, `project/dist/`) and the
current `main` branch. Older versions are not actively maintained;
upgrade to a supported version first.

## Vulnerability handling workflow

1. Report received → acknowledged → triaged (reproduce on `main`).
2. Risk scored (CVSS v3.1) and entered in `doc/security/risk-register.md`.
3. Fix developed test-first (HARD-005: every fix gets a regression
   test) and verified by the full pipeline (secrets, SAST, SCA, tests).
4. Release with a note in the changelog; SBOM regenerated
   (`doc/security/sbom.json`) on any dependency change.
