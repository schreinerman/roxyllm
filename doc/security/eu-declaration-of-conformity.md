# EU Declaration of Conformity — RoxyLLM

> Task #0040 (2026-12-16). Draft per EU CRA (Regulation (EU) 2024/2847)
> Art. 19 — to be **signed and provided with the product at market
> placement** (a simplified version with a URL to the full DoC is
> permitted). Product class: Default (unlisted) → conformity assessment
> **Module A** (internal control). Keep with the Annex VII technical
> documentation for 10 years or the support period, whichever is longer.
> Task #0064 refresh (2026-12-25) records local evidence only.
>
> **Not yet signed — do not publish as valid compliance proof.**

---

## EU DECLARATION OF CONFORMITY

**No.** RoxyLLM-DoC-001 (draft)

1. **Product**: Serially-produced software product (proxy server with
   digital elements), trade name **RoxyLLM**, distribution name
   `roxyllm`, version **TBD per release**. The Task #0064 local assessment
   covered package 0.3.0 and the standalone clone's local `v0.3.0` tag;
   the exact intended release commit is pending Task #0057. Use the
   exact wheel/image tag when signing.
2. **Manufacturer**: Manuel Schreiner (io-expert)
   Address: <TBD — street, postal code, city, country>
   E-mail: info@io-expert.com
   Single point of contact for vulnerability reports:
   info@io-expert.com (policy: `doc/security/cvd-policy.md`).

3. **Object of the declaration** (product identification sufficient to
   trace it): RoxyLLM — self-hosted proxy in front of heterogeneous LLM
   providers; delivered as a Python wheel, a Docker Compose stack, or
   from source (Apache-2.0; repository `ai/llm-proxy`).

4. **Intended use**: routing and access-managed forwarding of LLM API
   traffic for technically skilled operators; deployment on infrastructure
   owned by the operator (self-hosted). Any use beyond this is not
   intended by the manufacturer.

5. This declaration of conformity is issued under the sole responsibility
   of the manufacturer named above.

6. **Object of the declaration** is in conformity with the applicable
   essential requirements of Regulation (EU) 2024/2847 (**Cyber
   Resilience Act**), **Annex I Part I and Part II**, as demonstrated by
   the technical documentation listed below.

7. **Harmonised standards / common specifications**: none applied (no
   harmonised standard for this product category exists at the time of
   drafting). The essential requirements are met by the solutions
   documented in the technical documentation (Annex I justification:
   `doc/security/annex1-justification.md`).

8. **Other EU legislation**: none applying that would require additional
   declarations. (No radio equipment → RED not applicable; not a medical
   device, machinery, or motor vehicle.)

9. **Supplementary information**: not applicable.

**Conformity assessment**: Module A (internal control, self-assessment) —
the product is not listed in Annex III (class: Default).

**Technical documentation** (Annex VII), kept available for 10 years or
the support period (5 years from first market placement), whichever is
longer:

| Document | Path |
|----------|------|
| Cybersecurity risk assessment | `doc/security/cra-risk-assessment.md` |
| Threat model (STRIDE) | `doc/security/threat-model.md` |
| Risk register | `doc/security/risk-register.md` |
| Annex I justification | `doc/security/annex1-justification.md` |
| SBOM + policy | `doc/security/sbom.json`, `doc/security/sbom-policy.md` |
| CVD policy | `doc/security/cvd-policy.md` |
| Secure update policy | `doc/security/secure-update-policy.md` |
| Compliance check report | `doc/security/cra-compliance-check.md` |
| Test/scan reports | `doc/security/cybersec-check-report.md`, `doc/security/trivy-report.md`, pipeline artefacts |

## Task #0064 local evidence (not a signature)

- Source tree: 406 tests passed; local `v0.3.0` tag: 401 tests passed.
- Ruff passed on both trees; pip-audit 2.10.1 reported no known
  vulnerabilities; Semgrep 1.189.0 reported 0 findings; Trivy 0.77.0
  reference-SBOM scans reported 0 vulnerabilities.
- The local tag is commit `2553677f121569ce874b3caa978de99e0597f300`.
  Task #0057 has not defined the exact intended release scope. Hosted
  GitHub, GitLab, and Azure results for that commit are not verified.
- DAST, penetration testing, and container/compose builds were not run.
  The DoC remains unsigned with the manufacturer address TBD. No legal
  compliance certification or market-placement claim is made.

Signed for and on behalf of the manufacturer:

Signature: ______________________

Name / function: Manuel Schreiner — manufacturer (sole proprietor)

Place, date: ______________________

---

> Open points before signing: fill the manufacturer address (item 2);
> fix the exact product version per release (item 1) after Task #0057;
> re-run the compliance check on the exact intended release commit.
> Local 0.3.0 checks found no High/Critical findings in their checked
> scope, but they are not a substitute for that release review.
