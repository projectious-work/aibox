# Application security standard

## Purpose and scope

This standard defines the minimum application security practices for
projectious.work software: the security model, safe handling of input,
files, and processes, web and identity controls, security review of a
change, and the response to security defects. Projects add stronger controls
according to their trust boundary, data sensitivity, deployment model, and
release risk.

Terms in *italics* are [Semantic Anchors](https://github.com/llm-coding/Semantic-Anchors/tree/b297e1b84b6d8f72db99700f8cde033fdb387d03); see
[README](README.md#conventions).

Related topics have their own owners:

- secrets, data classification, retention, and cryptography:
  [secrets, data, and cryptography](secrets-data-and-cryptography.md);
- dependencies, licences, release supply chain, and vulnerability deadlines:
  [software supply chain](software-supply-chain.md);
- deployed instances, containers, and networks:
  [operations and deployment](operations-and-deployment.md);
- security test plans, test runs, and finding verification:
  [security testing](security-testing.md);
- identity and authorization of agent-facing operations:
  [agent-native product interfaces](agent-native-product-interfaces.md#identity-and-authorization).

## Security model

- **SEC-001** Every released application MUST document its security model:
  - protected assets and sensitive data;
  - trust boundaries and privileged actors;
  - credentials and authorization model;
  - external processes, services, plugins, and network destinations;
  - persistence, retention, and deletion responsibilities (see
    [data classification, retention, and deletion](secrets-data-and-cryptography.md#data-classification-retention-and-deletion));
  - likely abuse and failure paths; and
  - the supported security-reporting process.
- **SEC-037** The security model MUST mark each protection it names as
  `met`, `partly met`, `planned`, or `out of scope`. `met` links its evidence,
  such as a test, a check, or a configuration file, so that a planned
  protection is not read as an existing one.
- **SEC-002** Every external surface MUST have a threat model built with
  *STRIDE*. An external surface is any interface that receives data or
  requests from outside the process's trust boundary: network endpoints,
  command-line arguments and files from users, plugins, imported archives,
  and agent tools. The threat model is proportionate: a small CLI MAY use one
  *STRIDE* table that covers all its surfaces.
- **SEC-003** Every web or HTTP interface MUST be reviewed against the
  current *OWASP Top 10*, and the review result is kept with the threat
  model.
- **SEC-004** Security-sensitive behavior MUST fail closed.
- **SEC-005** Error messages, diagnostics, and logs MUST NOT expose
  credentials, personal data, private content, internal paths beyond what
  the caller needs, or unsafe recovery instructions. Redaction mechanics are
  owned by the
  [output, logging, and evidence standard](application-output-logging-and-evidence.md#redaction-and-data-handling).

## Input, filesystem, and process safety

- **SEC-006** Applications MUST validate all untrusted input: structured
  data, versions, sizes, paths, archives, URLs, and encodings. Validation
  happens where untrusted data enters, and again before use in a filesystem
  or process operation (*Defensive Programming according to McConnell*; see
  the
  [architecture standard](software-architecture-and-code-design.md#code-conventions)).
- **SEC-007** File operations MUST account for traversal, symlinks, special
  files, permissions, partial writes, and races.
- **SEC-008** Programs MUST invoke external tools with an argument array. A
  shell command string is used only where shell semantics are required,
  reviewed, and recorded, and untrusted values are never interpolated into
  it.
- **SEC-009** Programs invoking external tools MUST control the working
  directory, forwarded environment variables, stdin, timeouts, cancellation,
  and captured output.
- **SEC-028** A verification or release gate MUST report a missing
  prerequisite with non-executing guidance and MUST NOT install system
  packages, invoke elevation, or change system configuration. Host gates
  also follow the
  [human-controlled host-phase execution standard](human-controlled-host-phase-execution.md)
  (`HCP-016`, `HCP-017`, `HCP-019`).
- **SEC-029** A server-side request to a URL that untrusted input chooses or
  influences MUST go only to an allowlisted destination. The check applies
  to the resolved address after DNS resolution and again on every redirect;
  loopback, link-local, private, and metadata addresses are denied unless
  allowlisted.

## Web and identity

- **SEC-012** HTTP responses MUST set security headers appropriate to the
  content: `Strict-Transport-Security`, a restrictive
  `Content-Security-Policy` for HTML, `X-Content-Type-Options: nosniff`,
  framing control (`frame-ancestors` or `X-Frame-Options`), and a
  `Referrer-Policy`.
- **SEC-036** Where the hosting platform cannot set response headers, such as
  a static site on GitHub Pages (`DOC-070`), `SEC-012` applies to the headers
  the platform allows. The site sets a restrictive `Content-Security-Policy`
  in a `meta` element where possible.
- **SEC-013** CORS MUST NOT combine a wildcard or reflected origin with
  credentials. Allowed origins are an explicit list.
- **SEC-014** Authorization MUST NOT rely on the client IP address or on
  forwarded headers such as `X-Forwarded-For`. Such values MAY inform rate
  limits and logs only when set by a trusted proxy.
- **SEC-015** Session cookies MUST be `Secure` and `HttpOnly`, set
  `SameSite` (`Lax` or `Strict`), use the `__Host-` prefix (`Path=/`, no
  `Domain`) unless a narrower scope is required, and have a bounded
  lifetime. The session identifier is renewed at login and invalidated at
  logout.
- **SEC-016** An allowlist entry MUST match both the identity and the tenant.
  An identity allowed in one tenant gains nothing in another.
- **SEC-017** Host, service, and instance names MUST be neutral: they do not
  reveal customers, internal project names, software versions, or more of an
  instance's purpose than operation needs.
- **SEC-018** Every request to a protected operation MUST be authorized on
  the server side for that operation and resource, following
  *Principle of Least Privilege*; hiding a control in the interface is not
  authorization.
- **SEC-030** Output that carries untrusted data MUST be encoded for its
  context (HTML body, attribute, URL, JavaScript, CSS, SQL, shell, or log).
  Raw HTML from untrusted input passes an allowlist sanitizer before output.
- **SEC-031** A state-changing request authenticated by a cookie MUST carry
  a CSRF token or pass an `Origin` check against the allowed origins.
  `SameSite` (`SEC-015`) is an additional layer of *Defense in Depth*, not
  the defence.
- **SEC-032** A redirect target taken from a request MUST be a relative path
  or match an allowlist of destinations.
- **SEC-033** Every external endpoint MUST limit request size, request rate,
  and concurrent work per principal, and per client where no principal
  exists. A rejected request fails before expensive work starts.
- **SEC-034** A service that accepts a signed or encrypted token MUST verify
  the signature with an expected, fixed algorithm, and check the issuer,
  audience, expiry, and not-before time. A token that fails any check is
  rejected.

## Products with AI models

These rules apply to a product that sends input to a generative AI model at run
time, for example a chat assistant, a search over documents, or an agent. Agents
that work on a repository follow [agent building](agent-building.md), and
operations offered to agents follow
[agent-native product interfaces](agent-native-product-interfaces.md).

- **SEC-038** The threat model (`SEC-002`) of such a product MUST cover each risk
  of the current
  [OWASP Top 10 for LLM applications](https://genai.owasp.org/2026/08/03/owasp-genai-llm-top-10-2026),
  with its protection or the reason why it does not apply.
- **SEC-039** Model output is untrusted input. It MUST be validated against the
  expected form and encoded for its context (`SEC-006`, `SEC-030`) before it
  reaches a browser, a query, a command, a file path, or a tool.
- **SEC-040** Access decisions MUST be made by code outside the model. The model
  reaches only data and operations that the requesting user may use, and a search
  over documents applies the user's permissions at query time, before a text
  reaches the model.
- **SEC-041** A system prompt MUST NOT contain secrets, and no protection rests on
  its staying hidden or being obeyed.
- **SEC-042** A model that reads untrusted content and can reach private data MUST
  NOT be able to send data out without a control outside the model: a fixed list of
  destinations, or a person who approves the individual action. Links and images in
  model output that load from elsewhere are such a way out.
- **SEC-043** Content that enters a document index, a long-term memory, or training
  data MUST carry its source and be removable. Content of one tenant never enters
  the index or memory of another.
- **SEC-044** Each request and each user MUST have limits for tokens, steps, run
  time, and cost, in addition to `SEC-033`.
- **SEC-045** The product MUST pin the version of its model where the provider
  offers one. A change of the model, the system prompt, the tools, or the content
  sources counts as a change of an external surface (`SEC-019`) and repeats the
  affected red-team cases (`SCT-026`).
- **SEC-046** Where a wrong answer can cause harm, the product MUST show the sources
  of the answer and say that it can be wrong.

## Security review of a change

A security review checks a change against this standard, the
[secrets, data, and cryptography standard](secrets-data-and-cryptography.md),
the [software supply chain standard](software-supply-chain.md), the
[operations standard](operations-and-deployment.md) where the change is
deployed, and the identity and authorization rules of
[agent-native product interfaces](agent-native-product-interfaces.md#identity-and-authorization)
where they apply.

- **SEC-019** Every change that touches an external surface, authentication,
  authorization, secrets, sensitive data, cryptography, dependencies, or
  deployment MUST receive a security review before merge. An agent or a
  person MAY perform it. A dependency-only update satisfies this rule with
  the evidence of `SSC-004` and `SSC-012` and a vulnerability scan; the full
  steps of `SEC-020` apply when the update adds a dependency or changes its
  licence.
### Procedure

- **SEC-020** The reviewer MUST follow these steps in order:
  1. List the changed files and classify each as surface, logic, data,
     dependency, configuration, or deployment.
  2. Identify the external surfaces and trust boundaries the change touches,
     and compare them with the documented security model and threat model.
  3. Check every changed surface against `SEC-006` to `SEC-018`, `SEC-028`
     to `SEC-034`, and the host-gate rules `HCP-016`, `HCP-017`, and `HCP-019`, and web or HTTP
     changes against the *OWASP Top 10*.
  4. Check secrets, data handling, classification, retention, and
     cryptography against the secrets, data, and cryptography standard.
  5. Check identity and authorization against the identity and
     authorization rules that apply.
  6. Check added or upgraded dependencies and licences against the software
     supply chain standard.
  7. Check deployment changes against the operations standard.
  8. Confirm that security fixes carry the negative tests of `SEC-025`.
  9. Record every finding, then record the review result.
- **SEC-021** Each finding MUST state the violated rule ID, the location as
  `file:line`, the severity, a short description, and a disposition. A
  finding with no matching rule names the closest rule and says why.
- **SEC-022** Severity MUST use this scale:

  | Severity | Meaning |
  |---|---|
  | critical | Exploitable remotely without authentication, or exposes secrets or restricted data; fix before merge. |
  | high | Exploitable with low effort or limited access, or breaks a trust boundary; fix before merge. |
  | medium | Exploitable only under specific conditions, or weakens a control; fix before release. |
  | low | *Defense in Depth* gap with no known exploit path. |
  | info | Observation or hardening suggestion; no rule is violated. |

  Where a CVSS score exists, the qualitative CVSS rating maps to the same
  names.
- **SEC-023** Disposition MUST be one of: `fixed` (with the fixing commit),
  `accepted` (an exception under `PRF-036`, with owner approval, reason, and
  expiry), `deferred` (with a
  tracked issue and a deadline within the
  [fix deadlines](software-supply-chain.md#vulnerability-handling-and-fix-deadlines)
  of `SSC-028`),
  or `false positive` (with the reason).
- **SEC-024** The findings list MUST be complete. Findings are never
  truncated, sampled, or summarized away; a long list is grouped, not cut.
  A review with no findings says so and lists the steps performed.
- **SEC-035** Each finding MUST also state its verification status under
  `SCT-012`. A `static` finding names the path from an external surface to
  the flaw. An `unconfirmed` finding, and a `static` finding of high or
  critical severity, is handed to a security test run (`SCT-021`).

## Security regressions and response

- **SEC-025** Every security fix MUST add a permanent negative test or
  fixture that fails without the fix.
- **SEC-026** Public communication about a vulnerability MUST use
  coordinated disclosure and safe release notes.

Published vulnerable tags are never moved; a corrected version is released
normally (`GIT-039`).

## Retired rules

- SEC-010: retired in v3.0.0; see `HCP-017`, `HCP-019`
- SEC-011: retired in v3.0.0; see `SEC-028`
- SEC-027: retired in v3.0.0; see `GIT-039`

## Agent briefing

> Threat-model every external surface with *STRIDE*; check web interfaces against
> the *OWASP Top 10*. Validate input where it enters; encode output for its context;
> argument arrays, not shell strings. Errors and logs expose nothing private. Lock
> down headers, CORS, cookies, CSRF, redirects, outbound URLs, tokens, and limits;
> authorize identity and tenant, never by IP. AI products: model output is untrusted,
> code decides access. Report every finding with rule ID, location, severity, status, disposition.
