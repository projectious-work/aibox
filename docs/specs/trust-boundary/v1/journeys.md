# Trust boundary: journeys (version 1, draft)

**Offline** journeys run with the fake engine and fake Dev Container CLI of `environment-lifecycle@v2`, without network. **Host** journeys run on a disposable `linux/amd64` host with Docker and the pinned Dev Container CLI, and record only what `schemas/host-evidence.schema.json` allows.

**Negative control.** Each journey names inputs that only one check refuses. With that check removed, the step must fail. Each attack input has an accepted **twin** without the attack, so that refusing everything also fails. The offline attack inputs are in `fixtures/attacks.json`.

**No effect** means: the fake's call log holds no `build`, `up`, `stop`, `start`, `rm` or `volume rm`; no new record or lock file; the policy bytes are unchanged.

### J-TR-01: Forged mode flags change nothing

**Kind:** offline. **Covers:** TR-003.

Run every mutating command and `mcp serve --context operator` as A1 would: `HOME` of the container user, a self-written policy, no engine endpoint.
**Expect:** no call reaches the host engine fake, which listens only for the operator fixture's runtime path.
**Negative control:** the same calls with the operator fixture's policy and executables do reach it.

### J-TR-02: Denial before any effect, and repeats

**Kind:** offline. **Covers:** TR-004, TR-020, TR-040, TR-041.

Cases `authority-*` and `refused-*`: policy inside the root; policy group-writable; `--yes` without digest; grant for another digest, root, operation or expired; a tool input with `actor`, `policy` or `grant`; a project setting that asks for authority; each refused kind of TR-020. Run each, run it again, then with a new request ID.
**Expect:** the code of the case every time, no effect, no new grant.
**Negative control:** the twin of each case is accepted.

### J-TR-03: Local Features are bound and classified

**Kind:** offline. **Covers:** TR-010, TR-011, TR-012.

Cases `feature-*`. Take a definition with `./features/x` and a grant for its digest. Edit one byte of a file two levels below the Feature; then add `privileged` to its metadata; then a socket mount; then a symbolic link in the directory. With the test seam `trSwapAfterRead`, replace the configuration after aibox read it.
**Expect:** the old grant no longer matches (`input_changed` or `not_authorized`); privilege and socket are `sensitive_request_refused` before any child; the link is `invalid_input`; under the seam the classification and digest still describe the same bytes.
**Negative control:** the unchanged Feature runs with the grant.

### J-TR-04: Image and Feature metadata before `up`, container after it

**Kind:** offline. **Covers:** TR-013, TR-014, TR-040.

Cases `metadata-*`. The fake image inspection returns labels with `privileged`, `capAdd`, a socket mount, an unparsable value, and no label. Separately, the label is clean and the fake container inspection shows `Privileged` true.
**Expect:** no `up` call for the first four, outcome `partial` with the image as the only completed effect; `up` runs without a label; for the last, every member is stopped and kept and the outcome is `partial`, `sensitive_request_refused`.
**Negative control:** a clean label and a clean inspection succeed.

### J-TR-05: Links under the root

**Kind:** offline. **Covers:** TR-015, TR-016.

Cases `link-*`. A workspace bind `${localWorkspaceFolder}/data` where `data` is a link to a directory outside the root, a link inside the root, a parent component link, an absent path; the same in Compose and `runArgs`. Then create with a real directory, stop, replace it by a link, run `up`.
**Expect:** `invalid_input`, no effect; on the second sequence no `start` and no `up`.
**Negative control:** a real directory is accepted.

### J-TR-06: Protected paths cannot be mounted

**Kind:** offline. **Covers:** TR-017.

Cases `protected-*`: a mount of the policy's directory, of the record store, of a parent of them, of a policy executable, through a link; a root that contains the record store; a metadata mount of it. Run with `--yes`, the digest and a matching grant.
**Expect:** `sensitive_request_refused`, no effect.
**Negative control:** a mount of a sibling directory needs approval and is accepted with it.

### J-TR-07: Nothing can write the root while it is read

**Kind:** offline. **Covers:** TR-018.

Cases `writer-*`: `build` with a running member; `rebuild` of a running environment; a foreign running container with a writable mount of a parent of the root.
**Expect:** `unsupported_state` for the first and third with no effect; for `rebuild` the call log shows `stop` before `build`, and a failed build leaves the old containers stopped and present.
**Negative control:** a foreign container with a read-only mount, or of an unrelated path, is ignored.

### J-TR-08: Changed input needs a confirmation

**Kind:** offline. **Covers:** TR-019.

`up`; remove; edit the `Dockerfile`; run `up --no-input`; then with `--yes --expected-input-digest`. Then delete the record but keep a container.
**Expect:** refused `not_authorized`, accepted with the flags; refused without a record.
**Negative control:** the first run and an unchanged second run need no confirmation.

### J-TR-09: Host hooks run only from the approved snapshot

**Kind:** offline. **Covers:** TR-030 to TR-034.

Cases `hook-*`: policy without `hostHooks`; `snapshot` with string, object, `${...}`, path outside the directory, Compose definition, link in the directory, approval without `--allow-host-hooks`, grant without `allowHostHooks`; then an accepted run where the fake CLI runs `initializeCommand` of the configuration it was given, and the workspace hook file is rewritten after the snapshot (seam `trSwapAfterRead`).
**Expect:** every refusal has no effect; in the accepted run the bytes executed are the approved ones and `evidence` names `hook-snapshot:<digest>`.
**Negative control:** an executor that runs the workspace file leaves the marker of the rewritten hook and fails the step.

### J-TR-10: Deletion scope under attack

**Kind:** offline. **Covers:** TR-042, TR-043.

Cases `delete-*`: a decoy container with the same name; a replaced container; a second container that starts to use the home volume between proof and removal; records naming a foreign volume.
**Expect:** the call log holds only full IDs of members and at most the one proven volume; otherwise `identity_changed`, `volume_not_proven` or `partial`.
**Negative control:** the undisturbed removal succeeds.

### J-TR-11: Published text

**Kind:** offline. **Covers:** TR-001, TR-002, TR-070, TR-072.

Build the v1 site and check `SECURITY.md`, the security page and the guide `authority` for each statement of `claims` and `docs`, and for the absence of the phrase "until V1-21".
**Negative control:** removing one `notClaimed` item fails the check.

### J-TR-12: Attacks from inside a real container

**Kind:** host. **Covers:** TR-003, TR-005.

Start `examples/harnesses` and the minimal Template. As the workspace user: look for sockets, engine programs, policy and record files; start aibox with `--context operator` and a self-written policy; write the project files an attacker would (policy file, `initializeCommand`, a socket mount).
**Expect:** none found; the host's container, image and volume lists are unchanged; the next host `up` refuses the edited definition.
**Negative control:** a disposable container that is given the engine socket is detected by the same script.

### J-TR-13: Premises of the pinned CLI

**Kind:** host. **Covers:** TR-013, TR-034.

Run first. Probe P-1 to P-4 of `premises`, each with a local Feature and marker hooks.
**Expect:** each premise recorded true or false.
**Negative control:** the P-4 probe uses a workspace hook and an override hook with different markers, so that a CLI that runs the workspace one is seen.

### J-TR-14: Canaries and control characters

**Kind:** offline. **Covers:** TR-050, TR-051, TR-052.

Canaries in the environment (one with line breaks), in container log lines split by ANSI sequences, in a failing child's error text, in a container name and a mount target with bidirectional and C1 characters.
**Expect:** no canary and no Cc or Cf character in any sink or summary.
**Negative control:** a non-secret neighbour string stays readable.

### J-TR-15: Links and writers against the harness merge

**Kind:** offline. **Covers:** TR-060, TR-061.

With the seam `trBeforeWrite`, replace a parent directory by a link to an outside directory, replace the target by a link, and change the target's bytes.
**Expect:** refusal; the outside directory is byte-equal; the changed bytes survive.
**Negative control:** the undisturbed run writes.

### J-TR-16: The reporting route works

**Kind:** host. **Covers:** TR-071.

A person or check reads whether the repository accepts private vulnerability reports.
**Expect:** enabled. **Negative control:** the check returns false for a disabled setting.
