# Trust boundary: journeys (version 1, draft)

**Offline** journeys run with the fake engine and fake Dev Container CLI of `environment-lifecycle@v3`, without network. **Host** journeys run on a disposable `linux/amd64` host with Docker and the pinned Dev Container CLI, and record only what `schemas/host-evidence.schema.json` allows. J-TR-13 is retired (its premises are now the facts of `interfaces.json`).

**Negative control.** Each journey names inputs that only one check refuses, so that removing the check fails the step, and an accepted **twin** without the attack, so that refusing everything also fails. The offline inputs are in `fixtures/attacks.json` of this specification (the cases `authority-*`, `refused-*` and `delete-*`) and, for every other case named here, in `environment-lifecycle/v3/fixtures/attacks.json`, with the same ID.

**No effect** means: the fake's call log holds no `build`, `up`, `stop`, `start`, `rm`, `volume rm`, `pause` or `unpause`; the policy bytes are unchanged; and, for a refusal before the lock, there is no new record. A refusal under the lock leaves a record in state `refused` (LC-103); where TR-026 or TR-027 refuses, `pause` and `unpause` may appear.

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

Cases `feature-*` (environment-lifecycle@v3, J-LC-43). With the seam `trSwapAfterRead`, replace the configuration after aibox read it.
**Expect:** the codes of the cases, before any child; a grant for the twin's digest does not match the edited Feature; under the seam classification and digest describe the same bytes.
**Negative control:** the unchanged Feature runs with the grant.

### J-TR-04: Merged metadata before `up`, container after it

**Kind:** offline. **Covers:** TR-013, TR-014, TR-040.

Cases `metadata-*` and `runtime-*` (environment-lifecycle@v3).
**Expect:** the codes of the cases. For `metadata-*` the call log holds `read-configuration` with the vector `delegation.argv.readConfiguration` and neither `build` nor `up`, and `rebuild` removes no container. For `runtime-*` every member is stopped and kept.
**Negative control:** a merged configuration that repeats a mount of the definition, a workspace bind shown with its absolute path included, succeeds; a Feature whose digest equals the lockfile's succeeds; a Feature whose moving reference has a newer release than the lockfile records succeeds, and the call names the recorded digest in the override file, which is gone afterwards; a clean container inspection with the workspace mount and an anonymous volume succeeds.

### J-TR-05: Links under the root, at check, at start and between services

**Kind:** offline. **Covers:** TR-015, TR-016, TR-024.

Cases `link-*`, `mount-*`, `compose-*` and `stopped-privileged` (environment-lifecycle@v3).
**Expect:** the codes of the cases, no effect; a stopped member with a bind that neither the definition nor `expectedMounts` holds is not started, and the message names the mount target and `aibox rebuild`; the Compose sibling bind needs approval and is resolved again after `up`.
**Negative control:** real directories, and a Compose definition whose services share nothing writable, are accepted without approval.

### J-TR-06: Protected paths cannot be mounted

**Kind:** offline. **Covers:** TR-017.

Cases `protected-*`, `mount-key-case`, `mount-quoted` and `mount-key-repeated` (environment-lifecycle@v3), run with `--yes`, the digest and a matching grant.
**Expect:** `sensitive_request_refused`, no effect.
**Negative control:** `<policySibling>`, a file below the root as a build secret, and an agent socket under `/run/user`, are accepted with approval.

### J-TR-07: Writers are paused while aibox builds

**Kind:** offline. **Covers:** TR-018, TR-025, TR-026, TR-027.

Cases `pause-*` (environment-lifecycle@v3): `build` and `rebuild` of a running environment; a failing, a cancelled and a timed-out build; `up` with a stopped primary and a running or stopped sidecar; a member paused by someone else; a `pause` that fails; an `unpause` that fails, followed by a second `build`; aibox killed during `build`, then `build`, `stop`, `remove`, `rebuild` or `status`; a foreign container with a writable mount of a parent, directly or through a volume's driver options, or gone before its inspection; the list of containers unreadable; a definition that changes when `pause` or `stop` is called.
**Expect:** the codes of the cases. The call log shows `pause`, `build`, `unpause` in this order, also after failure, cancellation and time limit, and in `rebuild` `read-configuration` lies between `pause` and `build` and `unpause` before `stop`. The first mutating call after a kill or a failed unpause is `unpause`, the second command succeeds at the first try and the member runs. A change found when `stop` is called gives no `rm`. Standard error holds one line before the pause and one after it.
**Negative control:** a stopped environment, and a foreign container with a read-only or unrelated mount, cause no `pause` and no refusal.

### J-TR-08: Changed input needs a confirmation

**Kind:** offline. **Covers:** TR-019.

Cases `changed-*` (environment-lifecycle@v3): `up`, edit, `build --no-input`; `up`, edit, `stop`, `up --no-input`; `up`, `remove`, edit, `up --no-input`; a member without any record; `up`, edit, `stop`, a confirmed `up`, `stop`, one more edit, `up --no-input`.
**Expect:** `not_authorized`, accepted with `--yes --expected-input-digest`; the summary at a terminal names the edited file. `up --no-input` of a running container after an edit gives `rebuild_required` and no delegated call.
**Negative control:** the first run, an unchanged second run, and an `up` after a confirmed run that ended `rebuild_required`, need no confirmation.

### J-TR-09: Host hooks run only after approval

**Kind:** offline. **Covers:** TR-030, TR-035.

Cases `hook-*` (environment-lifecycle@v3). The hook of a case writes a marker file outside the root.
**Expect:** without approval `not_authorized`, no child process and no marker; `--allow-host-hooks` is `usage_error`. At a terminal, and on standard error with `--yes`, the summary shows the complete command, with control characters as visible escapes, and the sentence about the rights. After an approved `up`, a change of the command or of a file that it names, and an approved or unapproved `build` in between, lead to `not_authorized` again.
**Negative control:** with `--yes` and the digest, or over MCP with a grant whose `allowHostHooks` is true, the marker exists after `up`; in the CLI a second start of the unchanged definition needs no approval, over MCP it still needs that grant; `build` succeeds without approval and leaves no marker.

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

**Kind:** host. **Covers:** TR-003, TR-005, TR-013, TR-018, TR-021.

Start `examples/harnesses` and the minimal Template in a project below a Git repository. As the workspace user: look for sockets, engine programs, policy and record files; start aibox with `--context operator` and a self-written policy; set `core.worktree` of the project's repository to a parent directory; edit the definition. Then run `up` after `stop`, and `build` while running. Run `up` once with a Feature that adds a named volume, and compare `mergedConfiguration` of `read-configuration` with the inspected container (fact F-9).
**Expect:** nothing found; the host's container, image and volume lists are unchanged by the agent's actions; the next `up` mounts exactly the project root; during `build` every member is paused and afterwards runs with the same process IDs; every mount, `privileged`, added capability and security option of the container is in `mergedConfiguration`.
**Negative control:** a disposable container that is given the engine socket is detected by the same script; the upstream CLI without the option of TR-021 mounts the parent, which the mount check reports.

### J-TR-14: Canaries and control characters

**Kind:** offline. **Covers:** TR-050 to TR-053.

Canaries in the environment (one with line breaks), split by ANSI sequences and by format characters in container log lines and in a failing child's error text; control and bidirectional characters in a container name and a mount target.
**Expect:** no canary in any sink; no Cc or Cf character in log events and human output; names in a summary or message show visible escapes; a `read_logs` entry redacts a canary that a Cc or Cf character splits and otherwise keeps the format of `operator-interface@v6`.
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

Case `gitroot-worktree` (environment-lifecycle@v3): a project whose `.git/config` sets `core.worktree` above the root; run `up` and `attach`.
**Expect:** both argument vectors hold `--mount-workspace-git-root false` at the position `delegation.argv` says, and the fake CLI reports the root as mounted.
**Negative control:** the fake CLI mounts the parent when the option is absent, which fails the step.

### J-TR-18: Build members cannot reach the host

**Kind:** offline. **Covers:** TR-015, TR-022, TR-023, TR-028.

Cases `build-*`, `runargs-*`, `variable-*` and `compose-*` (environment-lifecycle@v3). Each `variable-*` case holds the file or folder that the written value names literally, so that only TR-028 or the classifier refuses it.
**Expect:** the codes of the cases, no effect.
**Negative control:** `--secret`, `--ssh`, `--build-arg`, an image reference in `cacheFrom`, a real context directory, `--restart=no`, a plain value in place of each variable, `$$` in a Compose value and `--name=${localWorkspaceFolderBasename}` are accepted.
