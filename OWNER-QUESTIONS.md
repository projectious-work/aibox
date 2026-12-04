# V1-07 credential transfer: questions for the product owner

Draft: `spec/credential-transfer/v1` on branch `spec/v1-07-credential-transfer`.
Eight questions, ordered by how much they block. Each names the requirements
that cannot be frozen without an answer. "Rec" is the draft's choice; the
draft currently follows it.

## OQ-1. What does V1-07 change in the binary, and what is the demo?

**Why it matters.** Blocks CT-090 to CT-094, the `inspect` schema, J-CT-05,
J-CT-06 and the roadmap demo. The roadmap demo runs `inspect` on
`examples/customized`, which delivers no credential, but expects "a
disposable opt-in credential-transfer example". The binary only inspects
today; chapter 17 also says `doctor` reports credential status, and `doctor`
is V1-16.

| Option | What changes | Consequence |
|---|---|---|
| A. Nothing in the binary | Demo becomes `inspect --project examples/credential-file-bind --format json`; the result is unchanged. | Smallest. Demo proves only that inspect is safe and leaks no canary; it shows nothing about delivery. |
| B. Read-only classification (Rec) | `inspect --effective-config` adds `data.credentialDelivery` (kind, class `sensitive`/`ordinary`, source form, target, access, input), never a value. Demo becomes `inspect --project examples/credential-file-bind --effective-config --format json`. | Adds a result-schema field (a specification change, like D3 of settings-and-logging) for CLI and MCP. Operators see what a project asks for before running native tools. Moderate code. |
| C. B plus credential status | Also reports `missing`/`not_authorized`/`unknown` by checking that sources exist. | Pulls V1-16 forward and makes `inspect` touch host files, which CT-091 forbids. Not advised. |

**Rec: B.** It is the only option that lets the demo show a credential
request being classified and still showing no canary.

## OQ-2. How does a user reach and approve credential delivery? (UX alternatives)

**Why it matters.** The standard requires three alternatives for a new mental
model and an owner choice. Blocks CT-010 to CT-012, CT-030, CT-031, and the
layout of the recipes and examples.

**A. Recipe pages plus one example directory per mode (Rec).**

```text
docs > Credentials
  Mode            Status     Risk                     Example
  no-secret       qualified  none                     templates/minimal
  file-bind       qualified  file visible to user     examples/credential-file-bind
  agent-socket    qualified  acts as you, connected   examples/credential-agent
  ...
page: file-bind -> when to use | risk | review card | config | cleanup | rotation
```
Easy: one place, risk and cleanup beside the snippet, nothing to uncomment.
Costs: several example directories to maintain. Wins when users pick one mode
and want a runnable copy.

**B. One annotated `customized`-style file with commented credential blocks.**

```jsonc
// "mounts": ["type=bind,source=<HOST_FILE>,target=/run/secrets/<NAME>,readonly"],
// "remoteEnv": {"TOKEN": "${localEnv:TOKEN}"},
```
Easy: matches the existing commented option catalogs; single file. Costs: one
uncomment turns a secret path into a committed request, which chapter 17
warns against; warnings sit far from the lines. Wins only for experienced
users.

**C. Review-card first, driven by `inspect`.**

```text
$ aibox inspect --project . --effective-config
credentialDelivery:
  SENSITIVE bind_mount  <HOST_FILE> -> /run/secrets/NAME  read_only
  ordinary  named_volume_mount aibox-home -> /home/aibox
Approve only the SENSITIVE rows you recognise. Run the native tools yourself.
```
Easy: the operator sees exactly what the project requests before acting;
fits the "review exact request" rule. Costs: depends on OQ-1 option B, and
still needs recipes for the delivery steps. Wins for untrusted repositories.

**Rec: A, with C's inspect table when OQ-1 is B.** A gives the lowest risk of
accidental commits; C supplies the review step.

## OQ-3. What is "explicit host approval" before the operator mode exists?

**Why it matters.** Blocks CT-030 to CT-032 and the drop of the "changed input
digest" and "denied before side effects" tests (R-SECRETS, AC-SECRETS).
Chapter 17 binds authorization to the input digest; chapter 13 puts that in
operator policy, which arrives with V1-08 and V1-09. Before then aibox cannot
mediate anything.

| Option | What V1-07 does | Consequence |
|---|---|---|
| A. Human review card (Rec) | A card per recipe; the person who runs the native tools signs it off in the host evidence; digest binding and denial are stated as V1-08/V1-09 work. | Honest and cheap. Two AC items (digest, denial) are not verified in V1-07. |
| B. A + digest helper | A small script prints a SHA-256 of the canonical card inputs so a re-review is detectable. | Tests the "changed digest" idea early, but the digest rule would differ from the operator one and may need replacing. |
| C. Defer approval to V1-08 | V1-07 documents recipes only, no card. | Weakens the demo; loses the human step the roadmap names. |

**Rec: A.**

## OQ-4. Is the broker (OpenBao) qualified in V1-07 or a manual workflow?

**Why it matters.** Blocks CT-055, CT-056, J-CT-15 and the broker status in
`interfaces.json`. Chapter 17: aibox "may document/integrate a Feature/Compose
fragment after qualification"; "unqualified modes are documented as
manual/native workflows". The roadmap says "optional broker integration".

| Option | Consequence |
|---|---|
| A. Manual (Rec) | Recipe documents the pattern against OpenBao's own docs, marked `manual`, with what was not tested. No fragment shipped. Smallest; no Compose or OpenBao to maintain. |
| B. Qualified with a disposable OpenBao dev server | Ships a Compose fragment and tests expiry, rotation, outage (J-CT-15) on the host targets. Highest value; adds an image dependency to review (digest, SBOM, licence) and a long-running test. |
| C. Qualified for outage/expiry only, no rotation | Middle cost; leaves a documented gap in AC-SECRETS ("expiry/rotation/outage"). |

**Rec: A for V1-07.** B is a good follow-up once the other modes are
evidenced.

## OQ-5. How does the SOPS/age step run and who cleans up the plaintext?

**Why it matters.** Blocks CT-051, CT-054, J-CT-14. Chapter 17 says decrypt
"only after operator authorization", never "silently on `up`", and "clean up
host plaintext on failure/stop according to an explicit lifecycle plan". The
upstream CLI has no host stop hook, and chapter 13 treats
`initializeCommand` as a sensitive host hook.

| Option | Consequence |
|---|---|
| A. Manual steps (Rec) | Recipe lists the exact `sops decrypt --output`, the start, and a cleanup command, plus a failed-start cleanup. No automation, no script of ours on the host. Easy to forget cleanup; recipe states the check. |
| B. A reviewable wrapper script in the example | Decrypt, run, `trap` cleanup in one script that the operator reads. Cleanup on failure is reliable; but it is aibox-authored host code that decrypts, which the chapter wants to avoid. |
| C. `initializeCommand` | Automatic, but a checked-in host hook that decrypts is the pattern chapters 13 and 17 deny. Not advised. |

**Rec: A.** B can be offered later as a documented snippet, not a product feature.

## OQ-6. How is a BuildKit secret passed with the upstream CLI?

**Why it matters.** Blocks CT-057, CT-058, J-CT-16. Chapter 17 says "native
Dockerfile/BuildKit and approved build invocation". It is not known whether
the pinned Dev Container CLI 0.89.0 passes build secrets (premise 2 of
`overview.md`).

| Option | Consequence |
|---|---|
| A. `build.options` in `devcontainer.json` with `--secret id=<SECRET_NAME>,env=<NAME>` (Rec if it works) | One native flow; the file names a variable, not a path or value. Needs a host probe; engine-dependent (Podman differs). |
| B. Documented `docker buildx build --secret ...`, then `image` in the Dev Container | Works without CLI support; two steps and an image to name; the image is outside CLI build. |
| C. Manual, unqualified | Recipe only. Fails the "BuildKit layer scan" item of AC-SECRETS. |

**Rec: A if a one-hour host probe passes, otherwise B.**

## OQ-7. Which targets must V1-07 run on?

**Why it matters.** Blocks the host-run claims, CT-046 (socket path per
target), CT-060, J-CT-22. V1-22 owns the full matrix; AC-SECRETS says "on
supported targets" and lists a remote-daemon bind path test.

| Option | Consequence |
|---|---|
| A. linux/amd64 Docker and macOS arm64 Docker Desktop (Rec) | The targets that V1-04 and V1-05 evidence used. Agent-socket differences are visible. Remote daemon, Podman and linux/arm64 are documented `manual` or untested. |
| B. A plus Podman and a remote daemon | Covers more AC items; needs a second host and a Podman rootless setup. |
| C. linux/amd64 only | Cheapest; the macOS socket path stays undocumented. |

**Rec: A.**

## OQ-8. Persistent home: migration and backups, in or out?

**Why it matters.** Blocks CT-041, CT-076, J-CT-19. Chapter 17 requires "an
explicit, scoped migration" to move a host auth directory into the home and
asks to test "encrypted backup handling and consent". v1 has no backup
operation before V1-20, and chapter 17 says not to seed the home from a host home by default.

| Option | Consequence |
|---|---|
| A. Document only (Rec) | State the sensitivity and the no-default seeding; document a single-file copy recipe as `manual`; test only permissions, persistence and exclusion from aibox outputs. Encrypted backup handling stays untested here. |
| B. Ship and test a scoped single-file copy into the home | Adds a tested recipe with a canary; still no backup test. |
| C. Defer migration and backup wholly to V1-20/V1-21 | Leaves the persistent-home recipe thin; chapter 17's backup items have no home. |

**Rec: A,** and record the backup items as owned by V1-20.
