# Trust boundary: journeys (version 1, draft)

**Offline** journeys run with the fake engine and fake Dev Container CLI of `environment-lifecycle@v2`, without network. **Host** journeys run on a disposable `linux/amd64` host with Docker and the pinned Dev Container CLI, and record only what `schemas/host-evidence.schema.json` allows. J-TR-13 is retired (its premises are now the facts of `interfaces.json`).

**Negative control.** Each journey names inputs that only one check refuses, so that removing the check fails the step, and an accepted **twin** without the attack, so that refusing everything also fails. The offline inputs are in `fixtures/attacks.json`.

**No effect** means: the fake's call log holds no `build`, `up`, `stop`, `start`, `rm`, `volume rm`, `pause` or `unpause`; no new record; the policy bytes are unchanged.

### J-TR-01: Forged mode flags reach nothing

**Kind:** offline. **Covers:** TR-003.

Run every mutating command and `mcp serve --context operator` as A1 would: the container user's `HOME`, a self-written policy that names its own fake executables.
**Expect:** each is refused, or its calls appear only in the attacker's own fake; the operator fixture's fake has no call. The proof for a real host is J-TR-12.
**Negative control:** the same calls with the operator fixture's policy do reach its fake.

### J-TR-02: Denial before any effect, and repeats

**Kind:** offline. **Covers:** TR-004, TR-020, TR-040, TR-041.

Cases `authority-*` and `refused-*`. Run each, run it again, then with a new request ID.
**Expect:** the code of the case every time, no effect, no new grant. The MCP case with an extra member is a protocol error (-32602, `error.data.code` `invalid_input`; LC-243, OI-014).
**Negative control:** each twin is accepted.

### J-TR-03: Local Features are bound and classified

**Kind:** offline. **Covers:** TR-010, TR-011, TR-012.

Cases `feature-*`. With the seam `trSwapAfterRead`, replace the configuration after aibox read it.
**Expect:** the codes of the cases, before any child; a grant for the twin's digest does not match the edited Feature; under the seam classification and digest describe the same bytes.
**Negative control:** the unchanged Feature runs with the grant.

### J-TR-04: Image metadata before `up`, container after it

**Kind:** offline. **Covers:** TR-013, TR-014, TR-040.

Cases `metadata-*` and `runtime-*`.
**Expect:** no `up` for a refused label; `partial`, `postcondition_failed` with the image as completed effect; `rebuild` removes no container; for `runtime-*` every member is stopped and kept.
**Negative control:** no label, and a label that repeats a mount of the definition, succeed; a clean container inspection with the workspace mount and an anonymous volume succeeds.

### J-TR-05: Links under the root, at check, at start and between services

**Kind:** offline. **Covers:** TR-015, TR-016, TR-024.

Cases `link-*` and `compose-*`.
**Expect:** the codes of the cases, no effect; a member whose source became a link after creation is not started; the Compose sibling bind needs approval and is resolved again after `up`.
**Negative control:** real directories, and a Compose definition whose services share nothing writable, are accepted without approval.

### J-TR-06: Protected paths cannot be mounted

**Kind:** offline. **Covers:** TR-017.

Cases `protected-*`, run with `--yes`, the digest and a matching grant.
**Expect:** `sensitive_request_refused`, no effect.
**Negative control:** a sibling of the policy file, and an agent socket under `/run/user`, are accepted with approval.

### J-TR-07: Writers are paused while the root is read

**Kind:** offline. **Covers:** TR-018, TR-025, TR-026, TR-027.

Cases `pause-*`: `build` and `rebuild` of a running environment; a failing and a cancelled build; a Compose `up` with a stopped primary and a running sidecar; a member paused by someone else; a `pause` that fails; an `unpause` that fails; aibox killed during `build`, then the next command; a foreign container with a writable mount of a parent; the list of containers unreadable; a file changed just before the pause takes effect.
**Expect:** the call log shows `pause`, `build`, `unpause` in this order, also after failure and cancellation; `rebuild` unpauses before `stop`; the next command after the kill unpauses first; the refusals run no delegated call; the changed file ends as `failures` says.
**Negative control:** a stopped environment, and a foreign container with a read-only or unrelated mount, cause no `pause` and no refusal.

### J-TR-08: Changed input needs a confirmation

**Kind:** offline. **Covers:** TR-019.

Cases `changed-*`: `up`, edit, `up --no-input`; `up`, edit, `stop`, `up --no-input`; `up`, `remove`, edit, `up --no-input`; a member without any record.
**Expect:** `not_authorized`, accepted with `--yes --expected-input-digest`; the summary at a terminal names the edited file.
**Negative control:** the first run and an unchanged second run need no confirmation.

### J-TR-09: Host hooks stay refused

**Kind:** offline. **Covers:** TR-030.

Cases `hook-*`, each with every approval that exists, and `--allow-host-hooks`.
**Expect:** `unsupported_definition`, no effect; the flag is `usage_error`.
**Negative control:** the same definition without the hook is accepted.

### J-TR-10: Deletion scope under attack

**Kind:** offline. **Covers:** TR-042, TR-043.

Cases `delete-*`.
**Expect:** the call log holds only full IDs of members and at most the one proven volume; otherwise the code of the case.
**Negative control:** the undisturbed removal succeeds.

### J-TR-11: Published text

**Kind:** offline. **Covers:** TR-001, TR-002, TR-070, TR-072.

Build the v1 site and check `SECURITY.md`, the security page and the guide `authority` for each statement of `claims` and `docs`.
**Negative control:** removing one `notClaimed` item fails the check.

### J-TR-12: A real container and a real engine

**Kind:** host. **Covers:** TR-003, TR-005, TR-018, TR-021.

Start `examples/harnesses` and the minimal Template in a project below a Git repository. As the workspace user: look for sockets, engine programs, policy and record files; start aibox with `--context operator` and a self-written policy; set `core.worktree` of the project's repository to a parent directory; edit the definition. Then run `up` after `stop`, and `build` while running, and a Compose definition whose sidecar is running while the primary is stopped (fact F-6).
**Expect:** nothing found; the host's container, image and volume lists are unchanged by the agent's actions; the next `up` mounts exactly the project root; during `build` every member is paused and afterwards runs with the same process IDs; the Compose result is recorded.
**Negative control:** a disposable container that is given the engine socket is detected by the same script; the upstream CLI without the option of TR-021 mounts the parent, which the mount check reports.

### J-TR-14: Canaries and control characters

**Kind:** offline. **Covers:** TR-050 to TR-053.

Canaries in the environment (one with line breaks), split by ANSI sequences and by format characters in container log lines and in a failing child's error text; control and bidirectional characters in a container name and a mount target.
**Expect:** no canary and no Cc or Cf character in any sink; names show visible escapes.
**Negative control:** a non-secret neighbour string stays readable, and two names that differ only by such a character stay different.

### J-TR-15: Links against the harness merge

**Kind:** offline. **Covers:** TR-060.

With the seam `trBeforeWrite`, replace a parent directory and then the target by a link to an outside directory.
**Expect:** refusal; the outside directory is byte-equal.
**Negative control:** the undisturbed run writes.

### J-TR-16: The reporting route works

**Kind:** host. **Covers:** TR-071.

Read whether the repository accepts private vulnerability reports.
**Expect:** enabled. **Negative control:** the check returns false for a disabled setting.

### J-TR-17: The repository cannot select the mounted directory

**Kind:** offline. **Covers:** TR-021.

Case `gitroot-worktree`: a project whose `.git/config` sets `core.worktree` above the root; run `up` and `attach`.
**Expect:** both argument vectors hold `--mount-workspace-git-root false` at the position `delegation.argv` says, and the fake CLI reports the root as mounted.
**Negative control:** the fake CLI mounts the parent when the option is absent, which fails the step.

### J-TR-18: Build members cannot reach the host

**Kind:** offline. **Covers:** TR-015, TR-022, TR-023.

Cases `build-*` and `runargs-*`.
**Expect:** the codes of the cases, no effect.
**Negative control:** `--secret`, `--ssh`, `--build-arg`, `--target`, an image reference in `cacheFrom`, a real context directory and `--restart=no` are accepted as before.
