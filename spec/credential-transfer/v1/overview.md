# Credential transfer: overview

This file is not normative. The contract is `requirements.md`,
`interfaces.json`, `journeys.md`, the schema and the fixtures. This version
is a **draft** that has the owner's decisions of 2026-12-04 applied (see
"Owner decisions"). It is not reviewed and not frozen.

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

- **A. Recipe pages plus one example directory per mode** (chosen). One place
  per mode, risk and cleanup beside the snippet, nothing to uncomment.
- **B. One annotated `customized`-style file with commented credential
  blocks** (not chosen). One uncomment turns a secret path into a committed
  request, and the warnings sit far from the lines.
- **C. Review card first, driven by `inspect`** (chosen as an addition to A).
  The operator sees what the project requests before acting:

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

Decided by the owner on 2026-12-04, in session with the integration owner
(claude-opus-5-5), on the eight questions of the first draft (`36bd38a0`).
The questions file was folded into this section.

| # | Decision | Effect |
|---|---|---|
| D1 (OQ-1) | **Option B.** A read-only classification `data.credentialDelivery` under `--effective-config`, on CLI and MCP, never a value. The roadmap demo command becomes `inspect` on `examples/credential-file-bind` with `--effective-config`. | CT-090 to CT-094, `schemas/`, J-CT-05, J-CT-06; `roadmap.yaml` demo changed. **Specification change** to the `inspect_workspace` result of `settings-and-logging@v1`. |
| D2 (OQ-2) | **Option A plus C's inspect table.** | CT-010 to CT-012, CT-030, CT-092. |
| D3 (OQ-3) | **Option A.** Human review card. Digest binding and denial are V1-08 and V1-09 work. | CT-030 to CT-032. "Changed input digest" and denial before side effects are not verified here. |
| D4 (OQ-4) | **Option A.** Broker is a manual workflow marked `manual`; nothing is shipped. | CT-055, CT-056 retired; CT-064; J-CT-15 retired. |
| D5 (OQ-5) | **Option A.** Manual SOPS steps and manual cleanup; no wrapper script. | CT-051, CT-054, J-CT-14. |
| D6 (OQ-6) | **Conditional.** Branch A (`build.options` secret) if the host probe shows CLI 0.89.0 passes build secrets; otherwise branch B (`docker buildx build --secret`, then `image`). The first host run decides. | CT-057, CT-061 to CT-063; J-CT-16 (probe), J-CT-23 (A), J-CT-24 (B). Only the selected branch applies. |
| D7 (OQ-7) | **Option C, not the draft recommendation.** `linux/amd64` with Docker only. macOS arm64, Podman, remote daemon and `linux/arm64` are untested or manual until V1-22; the agent-socket path is qualified for `linux/amd64` Docker only. | CT-046, CT-060; J-CT-22 retired; `targets`. |
| D8 (OQ-8) | **Option A.** Document only. Backup handling is owned by V1-20. | CT-041, CT-076, J-CT-19. |

Readings R1 to R8 were accepted as drafted, subject to D1, D3 and D4.

Items the owner decision does not settle are in "Remaining open points".

## Remaining open points

- The BuildKit branch (D6) is open until the first host run; both branches
  are written, only one will apply.
- The `${localEnv:...}` metadata-label premise (premise 1) can make some
  `envVariants` `not_recommended`; the recipes follow the evidence.
- The classification rules of `inspection.credentialDelivery` (for example,
  that a `${localEnv:...}` value or a secret-looking name makes an env entry
  `sensitive`) were drafted by the author and are for the reviewer to check.

## Review

Not yet reviewed. The draft was written without running any journey; no host
evidence exists.
