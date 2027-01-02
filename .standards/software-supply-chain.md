# Software supply chain standard

## Purpose and scope

This standard defines how projectious.work software selects, records,
updates, and licenses its dependencies, how releases prove what they contain,
and how known vulnerabilities are handled and by when. It applies to every
repository that has dependencies, vendored content, or published outputs.

Terms in *italics* are [Semantic Anchors](https://github.com/llm-coding/Semantic-Anchors/tree/b297e1b84b6d8f72db99700f8cde033fdb387d03); see
[README](README.md#conventions).

The checks here run as local verification gates of the
[verification and release-engineering standard](software-verification-and-release-engineering.md#verification-gates)
(no CI, `VER-002`), or as settings of the repository host. Severity names
follow the [application security scale](application-security.md#security-review-of-a-change)
(`SEC-022`).

## Dependency policy

- **SSC-001** Every direct dependency MUST have a documented purpose.
- **SSC-002** Selection and upgrade review MUST consider maintenance,
  licence, provenance, transitive weight, vulnerabilities, platform support,
  and whether a standard-library or small local solution is clearer.
- **SSC-003** Dependencies MUST be declared. Applications and tools pin the
  resolved versions in a committed lockfile where the ecosystem supports
  one. Libraries declare compatible version ranges and commit a lockfile for
  their own development and tests where their language guide requires one.
- **SSC-004** Dependency updates MUST include the relevant tests, advisory
  review, and changelog or migration review. An upgrade is merged only when
  the tests pass on the upgraded versions.
- **SSC-031** A new version of a dependency, direct or transitive, MUST have
  been public for at least **7 days** before it enters a manifest or lockfile,
  because malicious releases are often found within days.
  - The package manager and the update service of the repository host enforce
    the wait where they support it. Otherwise the release date is checked in
    the pull request.
  - A version that fixes a known vulnerability of the version in use is taken
    without waiting. The pull request names the advisory.
  - The company's own packages are exempt. Repositories MAY set a longer wait.
- **SSC-032** Before a new dependency is added, the person or agent MUST look it
  up in the registry and confirm that:
  - a package with exactly this name exists;
  - its publisher and its linked source repository belong to the intended
    project; and
  - its age, releases, and use fit that project.

  A name that a model, a web page, or a skill suggests is not evidence, because
  models invent package names and attackers register them. The pull request
  records the result. A package that fails the check is not installed, not even
  as a trial.
- **SSC-006** Vendored source, fonts, media, binaries, and generated bundles
  MUST retain their licence, required notices, and provenance.

Supported dependency versions are tested in the release test matrix
(`VER-020`).

## Licences

- **SSC-030** The licence rules (`SSC-007` to `SSC-012`, `SSC-033` to
  `SSC-035`, and the licence review of `SSC-013`) apply to what the repository
  distributes and to what its software depends on:
  - linked, bundled, and vendored components, and the contents of published
    packages, archives, and container images; and
  - every declared dependency (`SSC-003`), also one that a package manager
    fetches for the user and one that is used only for development, build, or
    test.

  They do not apply to a separate program that the repository only references
  and that the user obtains directly from its producer, for example through an
  install script or a template the user selects. Such a program needs no
  licence review, approval, or exception. Parts copied from it into the
  repository are vendored content (`SSC-006`), and a published image that
  contains it distributes it. All other rules still apply to it.
- **SSC-007** Every dependency and vendored item MUST have a licence that
  fits this table, identified by its SPDX identifier where one exists:

  | ID | Category | Examples | Use |
  |---|---|---|---|
  | **SSC-008** | Permissive | MIT, MIT-0, BSD-2-Clause, BSD-3-Clause, Apache-2.0, ISC, Zlib, 0BSD, BSL-1.0 (Boost), PSF-2.0, CC0-1.0, Unlicense, BlueOak-1.0.0, Unicode-3.0, Unicode-DFS-2016; for fonts and media also OFL-1.1 and CC-BY-4.0 | Allowed, with the required notices. |
  | **SSC-009** | Weak copyleft | LGPL-2.1-only, LGPL-2.1-or-later, LGPL-3.0-only, LGPL-3.0-or-later, MPL-2.0, EPL-2.0 | Allowed after a recorded review of how the component is linked, modified, and distributed. |
  | **SSC-010** | Strong or network copyleft, source-available | GPL-2.0-only, GPL-2.0-or-later, GPL-3.0-only, GPL-3.0-or-later, AGPL-3.0-only, AGPL-3.0-or-later, BUSL-1.1, SSPL-1.0, and licences that restrict field of use, such as CC-BY-NC-4.0 and the other CC-BY-NC licences | Only with recorded owner approval. |
  | **SSC-011** | Unknown or none | No licence, unclear licence, or a licence not listed here | Forbidden until classified into a row above. |

- **SSC-012** A licence scan against this table MUST run as part of release
  preparation and whenever dependencies change. Findings in the rows of
  `SSC-009` and `SSC-010` block the change until the recorded review or
  approval exists; findings in `SSC-011` block it until reclassified.
- **SSC-033** A component whose licence is an SPDX expression with several
  licences is classified by its operators:
  - `OR`: the repository chooses one of the licences, and the row of the chosen
    licence applies. `MPL-2.0 OR Apache-2.0` is allowed as Apache-2.0.
  - `AND`: every licence applies, and each one MUST meet the conditions of its
    row. `MIT AND GPL-3.0-only` needs the owner approval of `SSC-010`.

  Parentheses are resolved first, then `AND`, then `OR`. The licence scan or its
  review SHOULD name the licence chosen for an `OR`.
- **SSC-034** The licence review SHOULD record content embedded in a dependency
  separately, with its own licence and origin: fonts, icons, images, grammars,
  dictionaries, and binaries. The licence that the package declares does not
  always cover them, and a scan that reads only package metadata does not find
  them. A licence found this way is classified like any other (`SSC-007`).
- **SSC-035** A distributed program, archive, or container image SHOULD contain
  the licence texts and notices of all components it includes, for example in a
  file `THIRD-PARTY-NOTICES` that the build generates from the resolved
  versions. Notices that a licence requires stay mandatory (`SSC-006`,
  `SSC-008`). An SBOM (`SSC-014`) names licences but does not replace their texts.

## Release supply chain

- **SSC-013** Every release of a repository that publishes software
  artifacts MUST include:
  - vulnerability analysis of reachable code and dependency manifests;
  - static security analysis appropriate to the language;
  - licence and provenance review;
  - SBOM generation (`SSC-014`);
  - scanning of built artifacts, not only source;
  - checksums and signatures or attestations;
  - build metadata identifying the source commit and toolchain; and
  - independent post-publication verification.
- **SSC-014** Every published package, image, binary, and archive MUST ship
  an SBOM; documentation-only releases are exempt.
- **SSC-015** Signing identities, publishing credentials, trust roots, and
  trusted caches MUST be scoped to the minimum release stage, subject,
  destination, and lifetime that require them (*Principle of Least
  Privilege*).
- **SSC-016** Production credentials MUST NOT be exposed to candidate
  preparation or credential-free validation.
- **SSC-017** Authorization evidence MUST identify the exact immutable
  subject and intended distribution target; it cannot be replayed for a
  changed candidate or a broader destination.
- **SSC-018** Vulnerability evidence MUST preserve the complete raw scanner
  output and a normalized disposition.
- **SSC-019** Fix-available findings at the blocking severity MUST fail the
  gate. The blocking severity is `high` unless the repository's documented
  verification checks (`VER-001`) set a stricter one. No-fix findings at that severity become explicit
  publication-required warnings rather than being silently ignored or making
  release permanently impossible.
- **SSC-020** Scanner failure and reviewed exceptions MUST be reported as
  distinct outcomes.
- **SSC-021** Content-addressed caches MAY be reused only when their
  identity binds the candidate or source and the relevant toolchain inputs,
  and no validation command or runtime probe is skipped. A repository that
  reuses caches MUST evidence the selected cache policy and cache identity,
  and a force-fresh mode MUST be available and used for cache-sensitive
  changes: any change that can alter what a cache key fails to capture, for
  example changes to the toolchain, lockfiles, build or cache configuration,
  generated inputs, or environment-dependent build steps.
- **SSC-022** Downloaded package and build caches MUST remain outside
  repository scanner roots or use an explicit reviewed exclusion.
- **SSC-023** External runtime prerequisites MUST be inventoried separately
  from packaged dependencies.
- **SSC-024** A source-provided container definition MUST NOT be presented
  as a published or supported container image unless the project publishes
  and supports one.

## Vulnerability handling and fix deadlines

- **SSC-025** Dependency alerts and automated security updates MUST be
  switched on in the repository host settings; the host runs these updates
  itself, and no workflow file is added (`VER-002`).
- **SSC-026** Static security analysis appropriate to the language MUST run
  on every pull request that changes code or dependencies, as part of the
  mandatory core of the local change-risk verification gate (`VER-019`),
  and its result is recorded in the pull request.
- **SSC-027** Maintainers MUST follow the security advisories of the
  languages, frameworks, runtimes, and base images in their stack.
- **SSC-028** A known vulnerability in released or deployed code MUST be
  fixed or mitigated within these deadlines, counted from the day it
  becomes known (settings `security.fix_days.<severity>`):

  | Severity | Deadline |
  |---|---|
  | critical | 7 days |
  | high | 30 days |
  | medium | 90 days |
  | low | 180 days; it SHOULD ship in the next planned release |

  Where that is not possible, the owner records an `accepted` disposition
  (`SEC-023`) before the deadline; at its expiry the finding is fixed,
  mitigated, or re-accepted.

- **SSC-036** Severity says how bad a vulnerability is, not whether it is used in
  attacks. For each known vulnerability in released or deployed code, the owner SHOULD
  look up whether it is exploited, for example in the
  [catalog of known exploited vulnerabilities](https://www.cisa.gov/known-exploited-vulnerabilities-catalog)
  (KEV), and look again while it is open. An exploited one SHOULD be fixed or mitigated
  within 3 days where attackers can reach the affected system from outside, and within
  14 days otherwise, or earlier where `SSC-028` is shorter. If the source cannot be
  reached, the answer is "unknown", never "not exploited". For products sold in the EU, see
  also the reporting duty in the [EU checklist](eu-obligations.md).
- **SSC-029** Repositories MAY tighten these deadlines in `standards.toml`
  and MUST NOT loosen them without an exception to `SSC-028`
  ([layered settings](application-profiles.md#layered-settings), `PRF-040`).

## Retired rules

- SSC-005: retired in v3.0.0; see `VER-020`

## Agent briefing

> Every direct dependency has a purpose; applications commit a lockfile, libraries declare ranges;
> test upgrades. New versions wait 7 days, security fixes do not. Look up a new package in its
> registry before installing it. Check licences, also of embedded content, against the table. Alerts
> are host settings; static security analysis runs locally; no CI. Artifacts ship an SBOM, checksums,
> and signatures; verify them once published. Fix vulnerabilities in time, exploited ones first
> (`SSC-036`).
