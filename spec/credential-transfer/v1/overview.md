# Credential transfer: overview

This file is not normative. The contract is `requirements.md`,
`interfaces.json`, `journeys.md`, the schema and the fixtures. This version
is a **draft**: requirements marked **Open** depend on the owner questions in
`OWNER-QUESTIONS.md` (repository root of the draft branch), and it must not
be frozen before they are answered.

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
| Four disposable examples (file bind, agent socket, env, SOPS/age) with placeholders only, plus a BuildKit fixture and a negative fixture | `examples/credential-*`, `spec/credential-transfer/v1/fixtures/` | Offline (J-CT-02), host (J-CT-10 to J-CT-16) |
| `inspect` and `inspect_workspace` on those examples and on the negative fixture never carry a canary and take no side effect | the built binary | Offline (J-CT-05, J-CT-06) |
| *Proposed (OQ-1):* a read-only `data.credentialDelivery` list that classifies each credential-bearing request of the selected `devcontainer.json` as `sensitive` or `ordinary`, without a value | the built binary | Offline (J-CT-05, J-CT-06) |
| Canary absence per mode over the scan locations, failure behaviour and cleanup | native tools in a disposable container | **Host** (J-CT-10 to J-CT-22) |

The roadmap demo runs `aibox inspect ... --project examples/customized`, an
example that delivers no credential. That cannot show "an opt-in
credential-transfer example". OQ-1 asks the owner to approve the change of
the demo command (as D15 did for V1-06).

What V1-07 deliberately does not do:

- aibox does not approve, mediate, decrypt, mount or clean up anything. The
  "explicit host approval" of the roadmap summary is, in V1-07, a human's
  review of a card against the checked-in configuration (CT-030 to CT-032).
  Digest-bound authorization, expiry and denial before side effects need the
  operator mode of V1-08 and V1-09 (OQ-3).
- `doctor` statuses (`missing`, `not_authorized`, `unknown`) belong to V1-16
  (CT-095).
- Attack-style escalation tests belong to V1-21. V1-07 checks the static
  absence of host authority in the running container (CT-033, CT-034).

## Scope of version 1

In scope: the eight modes of `interfaces.json` `modes` (no-secret,
persistent home, file bind, agent socket, environment, SOPS/age, broker,
BuildKit), their recipes, four examples, two fixtures, the canary scan
method, the `inspect` behaviour with canaries, and per-mode evidence for the
targets of `targets.hostRuns`.

Out of scope, with the phase that takes it:

| Topic | Taken by | Why not here |
|---|---|---|
| Aibox-run build, start, stop, remove with credential delivery | V1-08 | No lifecycle in the binary. |
| Operator policy classification, digest-bound approval and denial | V1-08, V1-09 | No operator mode. |
| `doctor` credential findings and in-container local doctor | V1-16 | `doctor` does not exist. |
| Forged-mode, symlink-race and policy-rewrite attacks from inside the container | V1-21 | Trust-boundary hardening. |
| Full host/runtime/architecture matrix, remote daemon, Podman, arm64 | V1-22 (unless OQ-7 pulls some in) | Target qualification. |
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
   (`build.options`). J-CT-16, OQ-6.
3. How the agent socket path differs between Linux Docker, Docker Desktop on
   macOS and Podman. CT-046 requires the path per target.
4. Whether the `readOnly` object form of a mount is accepted by the pinned
   CLI; otherwise the string form with `readonly` is the only syntax
   (`modes.file-bind.syntax`).

## Readings applied (the owner confirms at the freeze)

Chapter 17 reads two ways in a few places. These are the readings drafted; the
owner may reverse any of them without affecting the owner questions.

| # | Question | Draft reading |
|---|---|---|
| R1 | "Examples must use placeholders, never test credentials" and "Exercise each path with canary credentials". | Committed material holds placeholders only. Canaries are random per run, created by the host harness, and never committed (CT-019, `canary`). |
| R2 | "Assert no canary in ... CLI/MCP stdout/stderr, logs" next to "Native environment variable ... may be visible to other container processes, runtime inspection". | The canary is absent everywhere except the locations the mode names as allowed (`modes.<mode>.allowedLocations`). For `env-var` that includes the container environment and runtime inspection, as the docs warn (CT-049, CT-070). |
| R3 | "Treat the entire volume as sensitive" and "Never claim these stores contain no secrets" against "no canary in ... diagnostics". | The home volume is excluded from the absence scan except for the items of J-CT-19 (CT-076). |
| R4 | "Examples for a single read-only SSH configuration/key file ... a private provider env file". | One file-bind example and one env example. SSH is the sample provider of the file-bind and agent examples; no key type is mandated. |
| R5 | "Aibox may document/integrate a standard Feature/Compose fragment after qualification". | Until OQ-4 is answered the broker mode is `pending_owner_decision`; the draft requirements describe the qualified variant. |
| R6 | "doctor reports ... missing/not_authorized/unknown" in a chapter that V1-07 implements. | `doctor` is V1-16. V1-07 reserves the statuses and produces none (CT-095). |
| R7 | The roadmap demo expects "A disposable opt-in credential-transfer example works without exposing a canary" but runs `inspect` on `examples/customized`. | The demo command names a credential example (OQ-1). |
| R8 | The AC list names "changed input digest" and "malicious project-requested broad mount/hook" as tests. | The first is deferred with V1-08/V1-09; the second is tested as `inspect` classification and a negative fixture, not as an aibox denial (J-CT-06, OQ-3). |

## User-facing behaviour and alternatives

The feature adds a new way for a user to reach credential delivery (a new
mental model: "review, then deliver"). The baseline standard requires at
least three alternatives with mockups and an owner decision. They are in
`OWNER-QUESTIONS.md`, OQ-2. The requirements as drafted (CT-010 to CT-012,
CT-030, CT-092) follow the recommended alternative.

## Sources

- v1 product description chapters 1, 13 and 17, and acceptance group
  AC-SECRETS in chapter 5 (`docs/product/v1/`).
- Roadmap item V1-07 and its `demos` entry.
- `settings-and-logging@v1` (redaction, logging, the `inspect` result),
  `native-starters@v1` (examples and the pinned Dev Container CLI).
- Company standards in `.standards/`: specification layout and lifecycle,
  spec-driven development cycle, security and software supply chain.

## Review

Not yet reviewed. The draft was written without running any journey; no host
evidence exists.
