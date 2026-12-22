# Credential transfer: overview (version 3)

This file is not normative. The contract is `requirements.md`,
`interfaces.json`, `journeys.md`, the schemas and the fixtures. This version is
a **draft** for roadmap phase V1-21. It is not reviewed, not approved and not
frozen.

## Version 3

This version supersedes `credential-transfer@v2` (frozen; see `CHANGES.md`). It
is v2 plus the changes that `trust-boundary@v1` lists under
`credential-transfer@v3` (TR-022, TR-023), so that the one classifier refuses or
asks about requests that v2 let pass without an entry or as unrecognized. Making
it a new version of this specification is a delegated decision of the
integration owner (D6 of `trust-boundary@v1`), not an answer of the owner.

| Change | Why |
|---|---|
| `build.options` flags outside `--secret`, `--ssh`, `--build-arg`, `--progress`, `--pull`, `--no-cache` give a `privileged` entry, and so does every other or non-string element. | A build flag can name a host file, path or command (TR-022). |
| A `cacheFrom` value that is not an image reference gives a `privileged` entry. | The long form of a cache source names a host path (TR-022). |
| A `runArgs` namespace value that starts with `container:` or holds `${` is `host_namespace`. | It joins another container, or its value is not known from the file (TR-023). |
| A `runArgs` element in flag position with `${` before `=` is `privileged`. | The flag is not known from the file (TR-023). |
| A `--restart` value other than `no` is `unrecognized`. | The engine could start the container without aibox (TR-023). |

The `privileged` entries are refused and the restart entry needs approval under
the rules `environment-lifecycle` already has for those kinds.

A `${` in `build.cacheFrom` passes the image reference test of this version;
TR-028 (a) refuses it in `environment-lifecycle`.

V1-07 host evidence was recorded against v2. The four examples classify the
same under this version.

## Open points of version 3

- `harness-state@v2` embeds the entry schema of v2 in the result schema in force
  for `inspect`. A `privileged` entry with a new target does not validate
  against it. A new `harness-state` version, or another statement of which
  schema holds, is needed before the implementation.
- A joined short `runArgs` flag whose value holds a variable and no `=` before
  it (`-v${localWorkspaceFolder}:/w`) is now `privileged`, because the text
  before the first `=` is the whole element. The spaced form and `--volume=`
  are not affected. One case of `wrong-types.json` changed for this reason.
- The target values of `privileged` entries are widened in both schemas, which
  the change list of `trust-boundary@v1` does not name.
- No implementation exists; the Go classifier follows v2. The goldens come from
  the reference classifier, which is not a contract.

## Version 2

This version supersedes `credential-transfer@v1` (frozen; see `CHANGES.md`).
On 2026-12-04 the owner decided to fix, through a new version before V1-07
closes, the contract gaps that the independent verification of V1-07 found
(`SD-1`, `SD-2`, `SD-3`, `B-1`, `B-2` and `H-4` of that review). Nothing else
changed. The decisions, all by the owner on that day:

| # | Decision | Effect |
|---|---|---|
| D15 (SD-1, B-1, review V2-B1, V2-B2) | A mount whose target contains `${`, that holds a `${...}` span with a comma anywhere, whose object-form string member contains a comma or whose object-form `type`, `source` or `target` is not a string, or whose string repeats a key or holds two aliases of one field, or that has a `${` in any value other than `source` and `target`, or a volume source with a `${` other than `${devcontainerId}`, or both `readOnly` and `readonly`, is `unrecognized`, `sensitive` (rule 1), never `ordinary`. Docker takes the last value of a repeated key, so a later key could hide a host path. | CT-105, `mountRules`, `mountGrammar`, `fixtures/classification`. |
| D16 (B-2) | A scope member that is itself in scope (`privileged`, `workspaceMount`) with the wrong type is `unrecognized`, `sensitive`. A container of the wrong type gives no entry; a wrong-typed element gives `unrecognized` where v1 says so. | CT-106, `wrongTypes`, `fixtures/classification/wrong-types.json`. |
| D17 (SD-2) | CLI and MCP equivalence is `data` identical after removing `observedAt` and the `output.format` configuration entry, with the same log flags on both sides. | CT-090, CT-093, `inspection.equivalence`. |
| D18 (H-4) | For `buildkit`, the environment of the process that invokes the build is an allowed location when the secret source is `env=`. | `modes.buildkit.allowedLocationConditions`, CT-070. |
| D19 (SD-3) | A record-only `read-configuration --include-merged-configuration` probe of each example and fixture in J-CT-16. No requirement depends on it. | CT-107, `fixtures/type-probe`, `evidence.readConfigurationProbe`. |
| D20 | The result schema is copied unchanged apart from `$id` and title; v2 replaces v1 for `inspect`. `roadmap.yaml` V1-07 `specs` names `credential-transfer@v2`. | `schemas/`, precedence bullet of `requirements.md`. |

Residual: `${containerWorkspaceFolder}` and `${containerEnv:...}` take their
values from the project, so after substitution a span of either could add
mount keys; v2 therefore makes a mount unrecognized when a `${` occurs in any
value other than `source` and `target`, and when a volume source holds a `${`
other than `${devcontainerId}`. A bind source or target holding a span stays
as before: the target is rule 1, and a bind source is sensitive under rules 3
to 5 and 7. A comma in a `${localWorkspaceFolder}` or `${localEnv:...}` value
is set by the operator, not the project, and is out of scope. An unclosed `${`
is not a span: its commas are seen by the key checks. Matching of keys and the
`type` value is case-sensitive although Docker lowercases them; an unknown
spelling is `unrecognized`, which is the secure side.

## Goal

Give a user who wants a Dev Container workspace to use a credential (an
SSH key, a provider token, a build-time secret) a documented, tested, opt-in
way to do so with the native tools, in which:

- a workspace starts and works with no credential and no host authority;
- the user, not a project file, decides what is delivered, in what form, to
  what target and for how long, after seeing the exact request;
- a canary credential is found only where the chosen mode puts it, never in
  an image, Git, a log, an aibox output, a document or the persistent home
  that the mode did not write it to; and
- stop, failure and removal leave a state that the recipe predicts, with
  rotation and revocation owned by a named person.

Roadmap item V1-07, depending on V1-04 (native starters) and V1-06 (settings
and logging). Chapter 17 of the v1 product description is the source; this
version makes it testable. The owner's stated reason for the item is the
roadmap `demo`: "A disposable opt-in credential-transfer example works
without exposing a canary secret or granting host authority."

## What V1-07 makes observable

Today the v1 Go binary only inspects (`inspect`, MCP `inspect_workspace`).
`build`, `up` and `exec` are the upstream Dev Container CLI until V1-08. So
V1-07 cannot "implement" credential delivery in aibox, and chapter 17 says
aibox must not (no cryptography, no provider API, no broker). What the phase
delivers and what a test can observe:

| Observable | Where | Checked by |
|---|---|---|
| Eight recipe pages (one per mode), with risk, cleanup and rotation on the page, a review card each, and an index with per-mode status | `docs-site/content/docs/credentials/` | Offline (J-CT-04) |
| Four disposable examples (file bind, agent socket, env, SOPS/age) with placeholders only, plus a BuildKit fixture and a negative fixture | `examples/credential-*`, `docs/specs/credential-transfer/v3/fixtures/` | Offline (J-CT-02), host (J-CT-10 to J-CT-16) |
| `inspect` and `inspect_workspace` on those examples and on the negative fixture never carry a canary and take no side effect | the built binary | Offline (J-CT-05, J-CT-06) |
| A read-only `data.credentialDelivery` list under `--effective-config` that classifies each credential-bearing request of the selected `devcontainer.json` as `sensitive` or `ordinary`, without a value, source path or secret id; CLI and MCP | the built binary | Offline (J-CT-05, J-CT-06) |
| Canary absence per mode over the scan locations, failure behaviour and cleanup, on `linux/amd64` with Docker | native tools in a disposable container | **Host** (J-CT-10 to J-CT-14, J-CT-16 to J-CT-21, J-CT-23 or J-CT-24) |

The roadmap demo ran `aibox inspect ... --project examples/customized`, an
example that delivers no credential. That cannot show "an opt-in
credential-transfer example", so the demo command changes to
`aibox inspect --context local --project examples/credential-file-bind --effective-config --format json`
(decision D1; `roadmap.yaml` is changed with this version, as D15 did for V1-06).

What V1-07 deliberately does not do:

- aibox does not approve, mediate, decrypt, mount or clean up anything. The
  "explicit host approval" of the roadmap summary is, in V1-07, a human's
  review of a card against the checked-in configuration (CT-030 to CT-032).
  Digest-bound authorization, expiry and denial before side effects need the
  operator mode of V1-08 and V1-09 (D3).
- `doctor` statuses (`missing`, `not_authorized`, `unknown`) belong to V1-16
  (CT-095).
- Attack-style escalation tests belong to V1-21. V1-07 checks the static
  absence of host authority in the running container (CT-033, CT-034).

## Scope of version 1

In scope: the eight modes of `interfaces.json` `modes` (no-secret,
persistent home, file bind, agent socket, environment, SOPS/age, broker,
BuildKit), their recipes, four examples, the fixtures, the canary scan
method, the `inspect` classification and its behaviour with canaries, and
per-mode evidence for `linux/amd64` with Docker. The broker mode is a manual
workflow (D4); the BuildKit invocation is decided by the first host run (D6).

Out of scope, with the phase that takes it:

| Topic | Taken by | Why not here |
|---|---|---|
| Aibox-run build, start, stop, remove with credential delivery | V1-08 | No lifecycle in the binary. |
| Operator policy classification, digest-bound approval and denial (D3) | V1-08, V1-09 | No operator mode. |
| `doctor` credential findings and in-container local doctor | V1-16 | `doctor` does not exist. |
| Forged-mode, symlink-race and policy-rewrite attacks from inside the container | V1-21 | Trust-boundary hardening. |
| macOS arm64, Docker Desktop, Podman, `linux/arm64`, remote daemon | V1-22 | Target qualification (D7). Untested until then. |
| Backup of the persistent home, migration of a host auth directory | V1-20 | No backup operation exists before it (D8). |
| Migration of v0 credentials and personal state | V1-20 | Migration. |
| Kubernetes Secrets Store CSI, KBS/Trustee | none | Outside the v1 Dev Container target (chapter 17). |

## Boundaries

- Credentials never enter `customizations.aibox`, the settings of
  `settings-and-logging@v1`, an operation record, a log, an image or a
  document (CT-006, CT-072).
- The persistent home is sensitive. The spec never claims it has no secrets
  (CT-014, CT-076).
- A native tool invoked directly by a human is outside aibox enforcement; the
  docs say so (CT-032).

## Unverified premises (to be settled by the first host run)

These are facts about the native tools that this draft does not assume.
Each has a journey that decides it; a surprise is a baseline change.

1. Whether `containerEnv`/`remoteEnv` with `${localEnv:NAME}` leaves the
   value in the `devcontainer.metadata` image or container label. J-CT-13
   decides which `envVariants` are `recommended`. CT-048 makes the recipe
   follow the evidence.
2. Whether the pinned Dev Container CLI (0.89.0) passes build secrets
   (`build.options`). J-CT-16 decides the BuildKit branch (D6).
3. The exact agent socket mount on `linux/amd64` with Docker. CT-046
   requires it; other targets are untested.
4. Whether the `readOnly` object form of a mount is accepted by the pinned
   CLI; otherwise the string form with `readonly` is the only syntax
   (`modes.file-bind.syntax`).
5. A 0600 host file and the agent socket are readable in the container only if
   the UIDs match (`updateRemoteUserUID` on Linux). The evidence records the
   host and container UIDs and whether the engine is rootful or rootless.
6. `sops decrypt --output` does not enforce a mode of the output directory.
   The recipe's precheck does (CT-052, J-CT-14).

## Readings applied (the owner confirms at the freeze)

Chapter 17 reads two ways in a few places. The owner accepted these readings
on 2026-12-04, unless a decision below changes one (R5, R7 and R8 follow D1, D3
and D4).

| # | Question | Draft reading |
|---|---|---|
| R1 | "Examples must use placeholders, never test credentials" and "Exercise each path with canary credentials". | Committed material holds placeholders only. Canaries are random per run, created by the host harness, and never committed (CT-019, `canary`). |
| R2 | "Assert no canary in ... CLI/MCP stdout/stderr, logs" next to "Native environment variable ... may be visible to other container processes, runtime inspection". | The canary is absent everywhere except the locations the mode names as allowed (`modes.<mode>.allowedLocations`). For `env-var` that includes the container environment and runtime inspection, as the docs warn (CT-049, CT-070). |
| R3 | "Treat the entire volume as sensitive" and "Never claim these stores contain no secrets" against "no canary in ... diagnostics". | The home volume is excluded from the absence scan except for the items of J-CT-19 (CT-076). |
| R4 | "Examples for a single read-only SSH configuration/key file ... a private provider env file". | One file-bind example and one env example. SSH is the sample provider of the file-bind and agent examples; no key type is mandated. |
| R5 | "Aibox may document/integrate a standard Feature/Compose fragment after qualification". | The broker mode is `manual`; no fragment is shipped (D4). |
| R6 | "doctor reports ... missing/not_authorized/unknown" in a chapter that V1-07 implements. | `doctor` is V1-16. V1-07 reserves the statuses and produces none (CT-095). |
| R7 | The roadmap demo expects "A disposable opt-in credential-transfer example works without exposing a canary" but runs `inspect` on `examples/customized`. | The demo command names a credential example (D1). |
| R8 | The AC list names "changed input digest" and "malicious project-requested broad mount/hook" as tests. | The first is deferred with V1-08/V1-09; the second is tested as `inspect` classification and a negative fixture, not as an aibox denial (J-CT-06, D3). |

## User-facing behaviour and chosen alternative

The feature adds a new way for a user to reach credential delivery (a new
mental model: "review, then deliver"). The baseline standard asks for at
least three alternatives with mockups. They were put to the owner and are
kept here as the record:

- **A. Recipe pages plus one example directory per mode** (chosen). Mockup:

  ```text
  docs > Credentials
    Mode          Status     Risk                      Example
    no-secret     qualified  none                      templates/minimal
    file-bind     qualified  file visible to the user  examples/credential-file-bind
    agent-socket  qualified  acts as you, connected    examples/credential-agent
    broker        manual     lease bound               -
  page: file-bind -> when to use | risk | review card | config | cleanup | rotation
  ```

  Makes easy: one place per mode, risk and cleanup beside the snippet, nothing
  to uncomment, a runnable copy. Costs: several example directories to
  maintain. Wins when users pick one mode and want a copy that runs.
- **B. One annotated `customized`-style file with commented credential
  blocks** (not chosen). Mockup:

  ```jsonc
  // "mounts": ["type=bind,source=<HOST_FILE>,target=/run/secrets/<NAME>,readonly"],
  // "remoteEnv": {"TOKEN": "${localEnv:TOKEN}"},
  ```

  Makes easy: matches the existing commented option catalogs; one file.
  Costs: one uncomment turns a secret path into a committed request, which
  chapter 17 warns against, and the warnings sit far from the lines. Wins only
  for experienced users who already know the risks.
- **C. Review card first, driven by `inspect`** (chosen as an addition to A).
  The operator sees what the project requests before acting. Makes easy:
  reviewing an untrusted repository; costs: it needs the `inspect` change (D1)
  and still needs recipes for the delivery steps; wins for untrusted projects.

```text
$ aibox inspect --project . --effective-config
credentialDelivery:
  SENSITIVE bind_mount  -> /run/secrets/NAME   read_only   /mounts/1
  ordinary  named_volume_mount -> /home/aibox  read_write  /mounts/0
```

Requirements: CT-010 to CT-012 and CT-030 (A), CT-092 to CT-094 (C). The
human rendering of the table is not a contract; the JSON field is.

## Sources

- v1 product description chapters 1, 13 and 17, and acceptance group
  AC-SECRETS in chapter 5 (`docs/product/v1/`).
- Roadmap item V1-07 and its `demos` entry.
- `settings-and-logging@v1` (redaction, logging, the `inspect` result),
  `native-starters@v1` (examples and the pinned Dev Container CLI).
- Company standards in `.standards/`: specification layout and lifecycle,
  spec-driven development cycle, security and software supply chain.

## Owner decisions

D1 to D8 were decided by the owner on 2026-12-04, in session with the
integration owner (claude-opus-5-5), on the eight questions of the first draft
(`36bd38a0`); the questions file was folded into this section. D9 is the
owner's decision of the same day on review point N9. D10 to D14 are decisions
of the integration owner on points of review round 1 (the review file
`v107-spec-r1`), on the same day.

| # | Decision | Effect |
|---|---|---|
| D1 (OQ-1) | **Option B.** A read-only classification `data.credentialDelivery` under `--effective-config`, on CLI and MCP, never a value (rules refined by D14). The roadmap demo command becomes `inspect` on `examples/credential-file-bind` with `--effective-config`. | CT-090 to CT-094, `schemas/`, J-CT-05, J-CT-06; `roadmap.yaml` demo changed. **Specification change** to the `inspect_workspace` result of `settings-and-logging@v1`. |
| D2 (OQ-2) | **Option A plus C's inspect table.** | CT-010 to CT-012, CT-030, CT-092. |
| D3 (OQ-3) | **Option A.** Human review card. Digest binding and denial are V1-08 and V1-09 work. | CT-030 to CT-032. "Changed input digest" and denial before side effects are not verified here. |
| D4 (OQ-4) | **Option A.** Broker is a manual workflow marked `manual`; nothing is shipped. | CT-055, CT-056 retired; CT-064; J-CT-15 retired. |
| D5 (OQ-5) | **Option A.** Manual SOPS steps and manual cleanup; no wrapper script. | CT-051, CT-054, J-CT-14. |
| D6 (OQ-6) | **Conditional.** Branch A (`build.options` secret) if the host probe shows CLI 0.89.0 passes build secrets; otherwise branch B (`docker buildx build --secret`, then `image`). The first host run decides. | CT-057, CT-061 to CT-063; J-CT-16 (probe), J-CT-23 (A), J-CT-24 (B). Only the selected branch applies. |
| D7 (OQ-7) | **Option C, not the draft recommendation.** `linux/amd64` with Docker only. macOS arm64, Podman, remote daemon and `linux/arm64` are untested or manual until V1-22; the agent-socket path is qualified for `linux/amd64` Docker only. | CT-046, CT-060; J-CT-22 retired; `targets`. |
| D8 (OQ-8) | **Option A.** Document only. Backup handling is owned by V1-20. | CT-041, CT-076, J-CT-19. |
| D9 (owner, N9) | If J-CT-13 marks no `env-var` variant `recommended`, the `env-var` mode becomes `manual`; the recipe lists the exact leak locations and points to `file-bind` or `agent-socket` as preferred. | CT-102, `modes.env-var.statusRule`. |
| D10 (integration owner, B12) | Documentation plus observation: the recipe states the owner and mode of `$HOME` and of a provider-written credential file as observed in J-CT-19. No change to the starters' home mode; `native-starters@v1` stays as frozen. | CT-042, J-CT-19. |
| D11 (integration owner, B13) | No `settings-and-logging@v2`. For `inspect` and `inspect_workspace`, this version's result schema replaces that of `settings-and-logging@v1`, as D3 of that version did. Re-pointed: the V1-06 acceptance suite (`tests/acceptance/v1-06`, `contract.py` `result_schema`), `internal/contract` and `scripts/verify-v1-03.sh`. V1-06 journeys keep their steps and expected values. | Precedence bullet of `requirements.md`; `schemas/operation-result.schema.json`. |
| D12 (integration owner, B9) | The BuildKit probe is not run before the freeze. `modes.buildkit.selectedBranch` is the fixed value `recorded_in_evidence`; CT-061/J-CT-23 or CT-062/J-CT-24 apply by `buildkit-probe.json` of the first host run alone. No frozen file is edited. The probe criterion is `required=true`, "fails and produces no image", and the failing step is recorded. | CT-063, J-CT-16, `fixtures/buildkit-project`. |
| D13 (integration owner, B4a) | No canary in the project path; the exception for `target.workspaceRoot` of `settings-and-logging@v1` D10 is stated. | CT-072, J-CT-05. |
| D14 (integration owner, B1, B2) | The reviewer's secure-by-default design for `credentialDelivery`: default `sensitive`, kinds `unrecognized` and `not_inspected` and the new kinds, the `runArgs` tokenizer, first-match precedence, the `sourceForm` table, the overflow rule with `credentialDeliveryTruncated`, input redaction and escaping, and golden fixtures including expected outputs per example. | CT-092, CT-096 to CT-099, `inspection`, `fixtures/`, the schemas. |

Readings R1 to R8 were accepted as drafted, subject to D1, D3 and D4.

Items the owner decision does not settle are in "Remaining open points".

## Remaining open points

- The BuildKit branch is open until the first host run (D6, D12); both
  branches are written and only one will apply.
- Whether `env-var` is `qualified` or `manual` is open until J-CT-13 (D9).
- The classification rules are drafted by the author and the reviewer
  (round 1); the reference classifier
  `scripts/spec/credential_delivery_reference.py` produces the goldens. The Go
  implementation is checked against the same fixtures.
- `inspect` reports a literal secret under a harmless name with no known shape
  as `ordinary` (`inspection.limits`); it is a review aid.

## Review

- Round 1, 2026-12-04: independent review of commit `aeaad586`: freeze after
  fixes, 14 blocking (B1 to B14) and 14 non-blocking (N1 to N14) findings, all
  applied in the following commit. Round 2 is still to come; it should re-check
  B1, B2, B6 and B7 closely. The reviewer ran the two validators and no journey.
- Version 2, round 1, 2026-12-04: independent review of commit `9a7458c3`: freeze after fixes (V2-B1 to V2-B3, six non-blocking), applied in the following commit.
- Version 2, round 2, 2026-12-04: freeze after fixes (R2-B1: a variable the project controls, such as `${containerWorkspaceFolder}`, could add keys after substitution; the `-v` no-colon case; the `readOnly`/`readonly` pair), applied in the following commit.
- Round 2 of v1, 2026-12-04: independent review of commit `ae03db5d`: freeze after
  fixes, 3 blocking (R2-B1 to R2-B3: no `AIBOX_` host variable names, no host
  argv for `env-var`, defined recipe-page markup) and 9 non-blocking findings,
  all applied in the following commit.
- No journey has been run and no host evidence exists.

## Approval

Version 3 is not reviewed and not approved. What follows is the record of the
earlier versions.

- Independent review by `sage` (`claude-opus-5-5`, Anthropic), two rounds:
  round 1 on `aeaad586` (freeze after fixes, 14 blocking), round 2 on
  `ae03db5d` (freeze after fixes, 3 blocking). The integration owner
  (`claude-opus-5-5`) checked the round-2 fixes in `60fbd3cb` against the
  review; the review budget allows no third round.
- Owner decisions D1–D9 of 2026-12-04, given in session. Freeze and merge
  under the owner's delegated approval of 2026-12-04 (one batch of owner
  questions per phase; freeze by the integration owner; owner veto
  afterwards).
