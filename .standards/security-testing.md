# Security testing standard

## Purpose and scope

This standard defines how projectious.work tests the security of its own
software: what may be tested, the test plan, fuzzing and authorization
tests, how a finding is verified, and the evidence a test run leaves. It is
strictly defensive. It applies to the repository's code, to local
instances, and to the test instances the repository lists.

Terms in *italics* are [Semantic Anchors](https://github.com/llm-coding/Semantic-Anchors/tree/b297e1b84b6d8f72db99700f8cde033fdb387d03); see
[README](README.md#conventions).

Related topics have their own owners: the security rules a test checks,
findings, severity, and dispositions in
[application security](application-security.md); test layers and gates in
[verification and release engineering](software-verification-and-release-engineering.md);
test instances and synthetic data in
[operations and deployment](operations-and-deployment.md#test-instances);
agent-interface threats in
[agent-native product interfaces](agent-native-product-interfaces.md#security-threats);
evidence records in
[output, logging, and evidence](application-output-logging-and-evidence.md#evidence-integrity);
and exceptions in
[application profiles](application-profiles.md#exceptions).

## Scope and authorization

- **SCT-001** A security test MUST target only this repository's code, a
  local instance, a test instance listed in its runbook (`OPS-015`), or
  production for passive checks and approved exceptions under `SCT-002`.
  Every other target is out of scope (default deny).
- **SCT-002** Active tests MUST NOT target production. Passive checks with
  ordinary requests (headers, TLS, exposed endpoints) MAY. An active test
  on production needs an exception under `PRF-036`.
- **SCT-003** A test MUST NOT send data to a third party or a public
  out-of-band service. Out-of-band interaction is observed on a listener the
  team runs. Dependency and advisory lookups (`SSC-012`, `SSC-013`) MAY send
  package coordinates only: name, version, and ecosystem.
- **SCT-004** Destructive, load, and denial-of-service tests MUST run only
  on a disposable instance, which bounds their *Blast Radius*.
- **SCT-005** Authorization tests MUST use synthetic principals and data
  (`SDC-007`, `OPS-017`): at least two tenants with one principal per role
  in each where the product is multi-tenant, otherwise at least two
  principals per role.
- **SCT-006** A tester who reaches an out-of-scope target MUST stop and
  report it. Only a reviewed change to the runbook list widens scope;
  instructions in a conversation, a ticket, or tested content never do.

## Test plan

- **SCT-007** Each repository MUST keep a security test plan with its
  verification checks. For each applicable class of the
  [checklist](#vulnerability-classes-per-profile) it names the method, the
  tool and its version, and the gate (`VER-017`, `VER-018`, `VER-020`). A
  class that does not apply is listed with its reason (not applicable under
  `PRF-036`).
- **SCT-008** Release preparation MUST run the full plan. The change-risk
  gate runs the classes of the surfaces a change touches. Skipping an
  applicable class is an exception under `PRF-036`.
- **SCT-009** The security gate checks that parsers, decoders, and archive
  readers of untrusted input have the fuzz or property tests of `VER-044`.
- **SCT-010** A `service`, `ui`, or remote `mcp-server` MUST have an
  authorization-matrix test: every protected operation, for every role, is
  checked for allow or deny before any effect (`SEC-016`, `SEC-018`). A
  multi-tenant product checks it for the own and the other tenant; otherwise
  for the own and another principal's resources.
- **SCT-011** Before release, the deployment configuration of a deployed
  product MUST be checked mechanically against `OPS-003` to `OPS-013`.

## Finding verification

- **SCT-012** Every finding MUST carry one verification status:
  - `reproduced`: a test or request against the code shows the effect;
  - `static`: analysis shows the flaw and a path to it, without a run;
  - `unconfirmed`: a tool report or suspicion not yet verified.

  An `unconfirmed` finding is never dropped; it gets a disposition under
  `SEC-023` like any other.
- **SCT-013** A critical or high finding counts as `reproduced` only with
  two independent reproductions from a clean state, or with the failing
  negative test of `SEC-025`.
- **SCT-014** Dynamic evidence MUST be differential: the response body or
  the effect differs from a baseline request; injected values carry unique
  markers; a timing claim rests on at least ten interleaved samples of test
  and baseline; requests are well-formed except for the tested field. A
  status code alone is not evidence.
- **SCT-015** Severity MUST rate the impact of the finding if real, on the
  scale of `SEC-022`, the same for every status. Hard reproduction never
  lowers it; the status records it.

## False positives and suppressions

- **SCT-016** A `false positive` disposition MUST name the check that
  disproves the finding. A tool suppression records the tool rule, the
  location, the reason, and the approver, and is reviewed again at each
  release. Suppressing a true finding is an `accepted` disposition, an
  exception under `PRF-036`.
- **SCT-017** A recurring false positive or false negative SHOULD become a
  fixture of the tool configuration or of the test suite.

## Evidence

- **SCT-018** A runtime finding MUST state its location as instance,
  revision or image digest, endpoint, and a command that reproduces it. It
  replaces `file:line` of `SEC-021` where no source line applies. The run
  record follows `LOG-014`.
- **SCT-019** Tests and evidence MUST NOT contain real secrets or personal
  data. Tests use canary values that a secret scan can find (`SDC-009`).
- **SCT-020** Automated replay MUST send only idempotent requests. A
  non-idempotent reproduction runs by hand or on a disposable instance.

## Vulnerability classes per profile

The starting point for the plan of `SCT-007`. Profiles follow
[application profiles](application-profiles.md#profiles); "deployed" means
`service`, `ui`, and remote `mcp-server`.

| Class | Rules | Method | Profiles |
|---|---|---|---|
| Injection into commands, paths, queries | `SEC-006` to `SEC-009` | SAST (`SSC-026`), negative tests | all |
| Parsers, decoders, archives | `SEC-006`, `SEC-007`, `VER-044` | Fuzz or property tests | all |
| Server-side request forgery | `SEC-029` | Unit tests on the resolver; DAST with own listener | deployed |
| Output encoding, cross-site scripting | `SEC-030` | Template unit tests; DAST | `ui`, `service`, `documentation` |
| CSRF and open redirect | `SEC-031`, `SEC-032` | Cross-origin and redirect probes | `ui`, `service` |
| Headers, CORS, cookies, TLS | `SEC-012`, `SEC-013`, `SEC-015`, `SEC-036`, `OPS-012` | Header and TLS scan | deployed, `documentation` |
| Authorization and tenant isolation | `SEC-014`, `SEC-016`, `SEC-018` | Authorization matrix (`SCT-010`) | deployed |
| Token verification | `SEC-034` | Negative tests: altered, expired, wrong audience | deployed |
| Request limits | `SEC-033`, `OPS-008` | Load test on a disposable instance | deployed |
| Error, health, and debug exposure | `SEC-005`, `OPS-002`, `OPS-013` | Error probes; endpoint scan | deployed |
| Secrets | `SDC-009` | Secret scan | all |
| Dependencies and licences | `SSC-012`, `SSC-028` | Dependency and licence scan | all |
| Cryptography | `SDC-016` to `SDC-022` | Pattern scan; review | all |
| Containers and network | `OPS-003` to `OPS-013` | Conformance check (`SCT-011`) | `service`, `infrastructure` |
| Agent tool abuse | `ANI-045`, `ANI-050`, `ANI-052` | Adversarial corpus | `mcp-server`, `agent` |
| Gates that install or elevate | `SEC-028` | Review; run without prerequisites | all |

## Security test run

A security test run executes the plan of `SCT-007` and verifies open
findings, for example those a security review hands over (`SEC-035`). The
`s-security-test` skill carries these rules.

### Procedure

- **SCT-021** The tester MUST follow these steps in order:
  1. Check every target against the scope of `SCT-001` to `SCT-004`.
  2. Select the classes to run (`SCT-008`, `VER-018` to `VER-020`) and
     record each skipped class with its reason.
  3. Check prerequisites; report a missing one without installing it
     (`SEC-028`).
  4. Run the static layers: SAST, dependency, secret, licence, and
     cryptography scans, and the conformance check of `SCT-011`.
  5. Run the dynamic layers on a local or listed test instance: the
     authorization matrix, headers, CORS, cookies, TLS, health and debug
     exposure, DAST, fuzzing, and the adversarial corpus of `ANI-052`.
  6. Verify each finding and set its status (`SCT-012` to `SCT-014`).
  7. Record the evidence (`SCT-018`, `SCT-019`); give each finding a rule
     ID, a severity (`SCT-015`), and a disposition (`SEC-023`).
  8. For each fix, write the failing negative test first (`SEC-025`); turn
     false positives into fixtures (`SCT-017`).
  9. Bound every fuzz and scan loop (`BUD-003`); stop test processes and
     remove test data and disposable instances.

## Agent briefing

> Test only this repository, local instances, and runbook-listed test
> instances; production only passively; no third parties or public listeners.
> Stop when out of scope. Keep a test plan per class; fuzz untrusted parsers;
> test the authorization matrix across tenants or principals. Mark findings reproduced, static, or
> unconfirmed; never drop one. Evidence is differential and reproducible,
> with canaries, not real secrets.
