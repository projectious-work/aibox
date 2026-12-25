# Operation core: requirements

Normative. Requirements use *EARS* patterns. "aibox" means the v1 Go
executable and its library packages as implemented for V1-03. This version
describes what V1-03 delivers and the closed wire schemas it keeps; it adds no
behaviour. Names in `code` refer to `interfaces.json` unless a schema is named.
IDs are never reused.

## Precedence and reading rules

- The four schemas under `schemas/` prevail over `interfaces.json`, and both
  prevail over this file and over `journeys.md`. A difference is a defect fixed
  in `operation-core@v4`.
- This version is the **base contract**. The result schema has two later
  versions: `settings-and-logging@v1` replaced it for `inspect` and
  `inspect_workspace` (adding `settingsSources` and `overridden`), and
  `credential-transfer@v1` is the **target** contract for them once V1-07
  implements its decisions D1 and D11 (adding `credentialDelivery`). Until then
  the binary's effective-config result conforms to `settings-and-logging@v1`
  and is rejected by the `credential-transfer@v1` schema, which requires
  `credentialDelivery` next to `settingsSources`. The operation-core schema
  stays the contract for every other operation and for the envelope rules
  below. Where this file and a later schema differ for `inspect`, the later
  schema in force wins.
- `interfaces.json` of `settings-and-logging@v1` owns the settings layers, the
  `inspect` command line, log events, output formats and the exit codes of
  settings failures. This version owns the envelope, the closed request,
  record and policy shapes, and the operation primitives.
- Chapters 7, 9, 13 and 18 of the v1 product description are provenance only.
- **Verified by** names a journey of `journeys.md`. **C** means a component
  test only; the Go test is named. **Not separately verified** marks an
  obligation that no check exercises on its own.

## Result envelope

| ID | Requirement | Verified by |
|---|---|---|
| OPC-001 | Every result shall be one closed JSON object that carries `schemaVersion` `aibox.operation-result/v1`, `operation`, `requestId`, `actors`, `outcome`, `changedResources`, `warnings` and `evidence`, and no other member than those in `schemas/operation-result.schema.json`. | J-OC-02, J-OC-05 |
| OPC-002 | `operation` shall be one of the values of `operations` or `invalid_request`. | J-OC-02 |
| OPC-003 | `outcome` shall be one of the values of `outcomes`. | J-OC-02 |
| OPC-004 | `requestId` shall match `ids.pattern`: 1 to 128 characters, the first alphanumeric, the others alphanumeric or one of `._:-`. | J-OC-02 |
| OPC-005 | `actors` shall carry a non-empty `initiator` and `executor`, each at most 4096 characters, and aibox shall treat both as attribution labels, never as authorization. | C: `Result.ValidateEnvelope` checks it; `TestResultEnvelope` does not test empty actors or the 4096 limit |
| OPC-006 | Where `target` is present, it shall carry `scope` `local` or `operator` and an absolute `workspaceRoot` of at most 4096 characters, and it shall carry `runtimeContext` or `resourceId` only when that identity is known. | J-OC-02 |
| OPC-007 | Where `inputDigest` is present, it shall match `ids.digest`, `sha256:` followed by 64 lower-case hexadecimal digits. | J-OC-02 |
| OPC-008 | aibox shall emit `changedResources`, `warnings` and `evidence` as arrays, empty when nothing applies, and never as `null`; each holds at most 1000 strings of 1 to 4096 characters. | C: `TestResultEnvelope` (arrays present); the item bounds are checked by the schema only, J-OC-04 |
| OPC-009 | Where `outcome` is `succeeded`, `no_change` or `rebuild_required`, the result shall carry `data`, `target` and `inputDigest` and no `error`. | J-OC-02 |
| OPC-010 | Where `outcome` is `failed`, `partial`, `refused`, `timed_out` or `cancelled`, the result shall carry an `error`. | J-OC-03; J-OC-04 (error fixtures) |
| OPC-011 | An `error` shall carry `code`, `category`, `message`, `retryable` and `nextAction`, where `category` is one of `errors.categories`, `nextAction` is one of `errors.nextActions`, and `message` is 1 to 4096 characters; the message shall explain the action and shall never be executable recovery text. | J-OC-03; J-OC-04 (error fixtures) |
| OPC-012 | Where `outcome` is `partial`, the result shall carry both `completedEffects` and `unknownEffects`, even when empty; where it is not, aibox shall carry neither. | C: `TestResultEnvelope` |
| OPC-013 | Each effect shall carry `resource`, `action` (each 1 to 4096 characters) and `status` `confirmed` or `unknown`. | Not separately verified (schema only; no check fills an effect) |
| OPC-014 | Where `operation` is `invalid_request`, `outcome` shall be `failed` or `refused`, and the result shall carry no `target` and no `inputDigest`; `settings-and-logging@v1` (OUT-006) owns the pre-operation failure path of `inspect`. | C: `TestRejectedCallIsInvalidRequest`; J-OC-04 (positive `invalid_request` fixture). The absence of `target` and `inputDigest` holds by construction (`InvalidRequestResult`); neither the schema nor the envelope check enforces it, and no check asserts it |
| OPC-015 | `data` shall be an object that conforms to the closed payload of its operation in `$defs`; the Go envelope check does not validate the payload, so only the schema proves operation-specific conformance. | J-OC-02 |
| OPC-016 | The Go envelope check (`Result.ValidateEnvelope`) shall reject a result whose schema version, operation or `requestId` is invalid; whose actors are empty or over 4096 characters; whose lists are `nil`; whose target scope is not `local` or `operator`, whose `workspaceRoot` is not absolute or is over 4096 characters; whose input digest does not match `ids.digest`; whose `invalid_request` outcome is not `failed` or `refused`; that violates OPC-009 or OPC-010; whose error code does not match `ids.pattern`, whose message is empty or over 4096 characters, or whose category or next action is not closed; or that violates OPC-012. It does not check the list item bounds (OPC-008), the effect members (OPC-013), the absence of `target` and `inputDigest` of OPC-014, or `data` (OPC-015). | C: `TestResultEnvelope` |

## Exit codes

| ID | Requirement | Verified by |
|---|---|---|
| OPC-020 | aibox shall exit 0 for outcome `succeeded` or `no_change`. | J-OC-02 |
| OPC-021 | Where the outcome is `timed_out` or the error code is `operation_timeout`, aibox shall exit 124. | C: `TestExitCode` |
| OPC-022 | Where the outcome is `cancelled` or the error code is `operation_cancelled`, aibox shall exit 130. | C: `TestExitCode` |
| OPC-023 | Where the error code is `rebuild_required`, `session_restart_required`, `migration_conflict` or `recovery_required`, aibox shall exit 6. | C: `TestExitCode` |
| OPC-024 | Where the error category is `invalid_input`, `denied`, `missing_dependency` or `incompatible`, aibox shall exit 2, 3, 4 or 4 respectively. | C: `TestExitCode`; J-OC-03 for 2 |
| OPC-025 | Where the outcome is `rebuild_required` and no rule above applies, aibox shall exit 6; in every other case aibox shall exit 5. | C: `TestExitCode` |
| OPC-026 | The rules OPC-021 to OPC-025 shall apply in that order, after OPC-020. | C: `TestExitCode` |

## Closed requests

| ID | Requirement | Verified by |
|---|---|---|
| OPC-030 | A request shall be one closed JSON object of the branch of `schemas/operation-request.schema.json` that its `operation` selects; the schema is a union of the operations in `operations`, without `invalid_request`, and a member that is valid for one operation is not valid for another. | J-OC-04 |
| OPC-031 | Every request shall carry `schemaVersion` `aibox.operation-request/v1`, `operation`, `requestId` (OPC-004) and an absolute `projectRoot` of at most 4096 characters, and the operation-specific required members of `requests`. | J-OC-04 |
| OPC-032 | A request shall carry no caller-supplied actor, executable path, operator policy or environment member. The member `targetPolicy` of `verify_target` is the path of a target policy (`target-handover@v1`): it grants no authority, and only the CLI fills it. | J-OC-04 |
| OPC-033 | `read_logs` shall carry `tailLines` from 1 to 1000 and a `source` of `aibox`, `runtime` or `session`, and an RFC 3339 `since` where it carries one. | J-OC-04 |
| OPC-034 | `remove_environment` and `rebuild_environment` shall carry `acknowledgeDisruption`, and the schema shall reject `false`. | J-OC-04 |
| OPC-035 | `check_environment` and `check_workspace` shall accept an optional boolean `offline` and an optional `checks` list of at most 64 identifiers (OPC-004 pattern); `refresh_workspace` shall carry `scope` `all`, `theme` or `tmux` and accept only invocation values `theme`, `mode` (`auto`, `dark`, `light`) and `layout` (`ai`, `dev`, `focus`, `cowork`). | J-OC-04 |

## Operator policy and operation record shapes

| ID | Requirement | Verified by |
|---|---|---|
| OPC-040 | An operator policy shall be one closed JSON object of `schemas/operator-policy.schema.json` with `schemaVersion` `aibox.operator-policy/v1`, a `principal`, absolute `allowedRoots`, `executables` with `devcontainer` and `runtime`, `runtimeContexts` of kind `docker` or `podman` with an endpoint fingerprint, `operations`, and digest-bound `grants` that expire. | J-OC-04 |
| OPC-041 | The schema shall reject an unknown policy member and a relative allowed root. | J-OC-04 |
| OPC-042 | An operation record shall be one closed JSON object of `schemas/operation-record.schema.json` with `schemaVersion` `aibox.operation-record/v1` and the required members of `record`, and it shall embed a `result` only as an operation-result envelope. | J-OC-04 |
| OPC-043 | The record schema shall reject a `createdAt` that is not an RFC 3339 date-time. | J-OC-04 |

## Operation record store

| ID | Requirement | Verified by |
|---|---|---|
| OPC-050 | `OpenOperationRecordStore` shall open only an existing directory with an absolute, clean path that contains no symbolic link, is owned by the effective user and is not accessible to group or others. | C: `TestOperationRecordStoreRejectsUnsafeStorageAndRecords` |
| OPC-051 | `Save` shall validate the record, write it to a temporary file of mode 0600 in the store, sync the file, rename it over `<operationId>.json` and sync the directory, and shall return an error rather than claim durable evidence if a step fails. | C: `TestOperationRecordStorePersistsAndReplacesAtomically` |
| OPC-052 | `Save` shall refuse a record whose encoding exceeds one MiB, and a record with more than 64 resources or more than 1000 completed or unknown effects. | C: `TestOperationRecordStoreRejectsUnsafeStorageAndRecords` |
| OPC-053 | `Save` shall accept the first record of an operation ID only in state `validated`. | C: `TestOperationRecordStoreRejectsIdentityChangeAndBackwardState` |
| OPC-054 | `Save` shall refuse an update that changes the operation ID's request fingerprint, operation, project root, config path, input digest, policy digest, grant ID, creation time or executor. | C: `TestOperationRecordStoreRejectsIdentityChangeAndBackwardState` |
| OPC-055 | `Save` shall refuse an update that moves `updatedAt` backward, that changes or repeats a terminal state (`succeeded`, `no_change`, `failed`, `cancelled`, `partial`, `timed_out`, `refused`, `rebuild_required`), or that makes a transition other than those of `record.transitions`. `Save` shall accept an update that stays in the same non-terminal state. | C: `TestOperationRecordStoreRejectsIdentityChangeAndBackwardState` |
| OPC-056 | `Read` shall return a record only by an exact operation ID, shall refuse a symbolic link that leaves the store, a file that is not regular, private and owned by the effective user, a file over one MiB, an unknown member, trailing JSON, an invalid record and a record whose ID differs from its file name. | C: `TestOperationRecordStoreRejectsUnsafeStorageAndRecords` |
| OPC-057 | A record shall be valid only where its `result`, if present, passes the envelope check (OPC-016) and has the record's operation ID as `requestId` and the record's `operation`. | C: `TestOperationRecordStorePersistsAndReplacesAtomically` |
| OPC-058 | The caller of `Save` shall hold the lock of OPC-060 for the record's environment; aibox shall not detect a missing lock. | Not separately verified |
| OPC-059 | The record store shall not choose its own location; the caller supplies the directory. | Not separately verified |

## Environment lock

| ID | Requirement | Verified by |
|---|---|---|
| OPC-060 | `Acquire` shall take an exclusive advisory lock named by the SHA-256 of the canonical project root, the confined config path and the endpoint identity, joined by NUL bytes. | C: `TestAcquireSerializesExactEnvironment` |
| OPC-061 | `Acquire` shall refuse a project root that is not canonical, a config path that is not canonical and confined to the root, an empty endpoint identity or one with a NUL, a store path that is not absolute and clean, and a store that is not a private directory owned by the effective user. | C: `TestAcquireRejectsUnsafeIdentityAndStore` |
| OPC-062 | `Acquire` shall open the lock file without following a symbolic link, with mode 0600, and shall refuse a lock file that is not regular, private and owned by the effective user. | C: `TestAcquireRejectsUnsafeIdentityAndStore` |
| OPC-063 | While one holder keeps the lock for an environment, `Acquire` for the same environment shall wait, polling every 25 ms, until the holder releases or the context ends; it shall return the context's error when the context ends. | C: `TestAcquireSerializesExactEnvironment` |
| OPC-064 | `Release` shall unlock and close the descriptor, shall be safe to call more than once, and shall keep the lock file. | C: `TestAcquireSerializesExactEnvironment` |
| OPC-065 | The lock shall be available on Linux and macOS only. | Not separately verified |

## Child processes

| ID | Requirement | Verified by |
|---|---|---|
| OPC-070 | `Run` shall execute only an absolute executable in an absolute working directory, with the argument vector as given and without a shell. | C: `TestRunRejectsRelativePathAndAmbientEnvironment`, `TestRunArgumentVectorAndRedaction` |
| OPC-071 | `Run` shall give the child exactly the entries of the request's environment, each of the form `NAME=value` with a non-empty name, and nothing inherited. | C: `TestRunRejectsRelativePathAndAmbientEnvironment` |
| OPC-072 | `Run` shall keep, for stdout and for stderr, the last 256 KiB of the child's output, report whether output was dropped, and bound its memory by that size. | C: `TestTailBoundsAndBoundaryRedaction` |
| OPC-073 | `Run` shall replace every occurrence of a known secret of the request in the kept output, including one that spans the boundary of dropped output, and shall refuse more than 64 secrets or a secret over 4096 bytes. | C: `TestTailBoundsAndBoundaryRedaction`, `TestTailRedactsSecretAtDiscardBoundary` |
| OPC-074 | Where the context ends, `Run` shall send SIGTERM to the child's process group, wait up to 5 seconds, then send SIGKILL, and shall return the context's error. | C: `TestRunCancellationEscalatesToKill`, `TestRunCancellationTerminatesDescendants` |
| OPC-075 | `Run` shall report the child's exit code, and return an error where the child fails. | C: `TestRunChildFailureAndCancellation` |

## Executable resolution

| ID | Requirement | Verified by |
|---|---|---|
| OPC-080 | `ResolveExecutable` shall accept only an absolute configured path, resolve its symbolic links, and return the resolved path and the `sha256:` digest of its bytes. | C: `TestResolveExecutableBindsOperatorFile` |
| OPC-081 | `ResolveExecutable` shall refuse a resolved path inside the canonical project root. | C: `TestResolveExecutableRejectsProjectAndWritablePaths` |
| OPC-082 | `ResolveExecutable` shall refuse a file that is not a regular, executable file, that is writable by group or others, or whose owner is not trusted (OPC-089), and a file over 128 MiB; the size limit does not apply to an interpreter (OPC-097). | C: `TestResolveExecutableRejectsProjectAndWritablePaths` |
| OPC-083 | `ResolveExecutable` shall examine every directory in which it looks up a component while it resolves the configured path, that is the directories of the resolved path and of every symbolic link on the way, each up to and including the root directory, and shall refuse the executable where one of them has an owner that is not trusted (OPC-089), or is writable by others, or is writable by its group, except that the two write rules do not apply to (a) a sticky directory owned by root and (b), where aibox runs on macOS, a directory that is writable by its group and not by others and whose group ID is 80 (`admin`). The owner rule has no exception, and exception (b) applies to directories only: the file itself stays under OPC-082. | J-OC-07; C: `TestResolveExecutableRejectsProjectAndWritablePaths` |
| OPC-084 | `ResolveExecutable` shall refuse a file that changes while it is resolved. | Not separately verified |
| OPC-085 | aibox shall run an executable that the operator policy names only by the path that `ResolveExecutable` returns for it. | Not separately verified |
| OPC-086 | `ResolveExecutable` shall refuse an executable where a symbolic link that it follows has an owner that is not trusted (OPC-089), or where such a link, or a directory that it examines, lies inside the canonical project root. | J-OC-07 |
| OPC-087 | aibox shall protect against a mount into a container, as it protects the executable: every symbolic link that is followed on the way to an executable that the operator policy names or to its interpreter (OPC-097), the interpreter, and every folder that was searched for the interpreter. A mount source that is one of them or a directory that contains one shall be refused. A link is compared by the resolved path of its directory and its own name, never by its target. | J-OC-07 |
| OPC-088 | Where aibox refuses an executable of the operator policy or its interpreter for OPC-081 to OPC-083, OPC-086, OPC-097 or OPC-099, the message of the refusal shall name the directory, link or file and the reason: its owner, its write bits, that it lies in the project, or what the interpreter rule misses. | J-OC-07 |
| OPC-089 | An owner is trusted where it is root, the effective user, or a user ID to which no account of this system belongs. On Linux an ID counts as another account where `/etc/passwd` has it, a range of `/etc/subuid` or `/etc/subgid` holds it (a number of a subordinate user or group), or it is the overflow ID of `/proc/sys/kernel/overflowuid` (65534 where that cannot be read). Else aibox asks `/usr/bin/getent passwd ID` with an empty environment, and exit status 2 says that no account exists. Where `getent` does not exist, none exists only where `/etc/nsswitch.conf` is absent or its `passwd` line names `files` only. On macOS aibox asks by `user.LookupId` of Go's `os/user`, and only `user.UnknownUserIdError` says that none exists. Where this cannot be established, the owner counts as another account and is refused: another exit status or error, a time-out of 5 seconds, and a `/etc/passwd`, `/etc/subuid`, `/etc/subgid` or `/etc/nsswitch.conf` that exists and cannot be read. | J-OC-07 |
| OPC-097 | Where an executable of the operator policy begins with `#!`, `ResolveExecutable` shall determine its interpreter and apply OPC-081 to OPC-083 and OPC-086 to it and to the folders that it searched. The interpreter is the absolute path of the line, or, where that path is `/usr/bin/env` followed by exactly one name without `/` or `=` that does not begin with `-`, the first regular file of that name that the effective user may execute: for the Dev Container CLI launcher in the folder of its configured path and then in the folders of the `PATH` of `environment.child`, for the runtime and Compose executables, which the CLI starts itself, in the folders of that `PATH` only, and then `/usr/bin/env` is examined too. A searched folder that does not exist is skipped; its nearest existing parent is examined, and its path stays protected (OPC-087). It shall refuse a relative interpreter; a line whose path, or the file that the path resolves to, is named `env` and is not the accepted form; a line of another interpreter with more than one word after the path; a name that is not found; and an interpreter that itself begins with `#!`. | J-OC-07 |
| OPC-098 | aibox shall start a Dev Container CLI launcher that begins with `#!` as the resolved path of the interpreter of OPC-097, with the path of the line, or the found path of the name, as argument zero, then the one word after that path where the line is not of `env` and has one, then the resolved path of the launcher, and never through the `#!` line. It shall not change the `PATH` of the child for this. | J-OC-07 |
| OPC-099 | `ResolveExecutable` shall refuse an executable or interpreter whose resolved file is named `volta-shim` or `mise`, or whose configured or resolved path has a folder named `shims`: such a shim chooses the program by files of the project. The message shall say to configure the program itself, as `volta which`, `mise which`, `asdf which` or `nodenv which` names it. | J-OC-07 |

## Project paths and input manifest

| ID | Requirement | Verified by |
|---|---|---|
| OPC-090 | `CanonicalRoot` shall accept only an absolute path to an existing directory and return it with symbolic links resolved. | C: `TestCanonicalRootAndConfinedFile`, `TestRejectRelativePaths` |
| OPC-091 | `ConfinedRegularFile` shall accept only absolute paths, and return the resolved path of an existing regular file inside the canonical root, refusing a path that resolves outside the root, the root itself and a file that is not regular. | C: `TestCanonicalRootAndConfinedFile` |
| OPC-092 | `HashInputManifest` shall accept only a bounded set of 1 to 512 distinct, clean, relative file paths, resolve each inside the canonical root, and record for each its slash-separated path, `sha256:` digest and size. | C: `TestInputManifestRejectsTraversalAndEscapedSymlinks` |
| OPC-093 | `HashInputManifest` shall refuse a file over 32 MiB, a set over 128 MiB in total, and a file that changes while it is opened. | Not separately verified |
| OPC-094 | `HashInputManifest` shall sort the files by path, bind an optional policy digest and executable digest of `ids.digest` form, and return the SHA-256 of the manifest's compact JSON encoding of version `aibox.input-manifest/v1`. | C: `TestInputManifestStableAndBoundToFileBytes` |
| OPC-095 | The digest shall change where the bytes of a listed file change, and shall not change where the same bytes are listed in another order. | C: `TestInputManifestStableAndBoundToFileBytes` |
| OPC-096 | The digest shall detect changes only in the declared file set; aibox shall not claim that build context or script dependencies are immutable. | Not separately verified |

## Interrupted operations

| ID | Requirement | Verified by |
|---|---|---|
| OPC-100 | `InspectInterruption` shall inspect each candidate effect within 10 seconds in total; its caller shall call it only after the child has exited. | C: `TestInspectInterruptionClassifiesObservedAndUnknownEffects` (the 10 seconds); the caller obligation is not separately verified |
| OPC-101 | `InspectInterruption` shall report an observed effect as a confirmed completed effect, and an effect whose inspection fails, whose candidate is incomplete, or which the time limit left uninspected, as an unknown effect. | C: `TestInspectInterruptionClassifiesObservedAndUnknownEffects` |
| OPC-102 | Where there is no candidate or no inspector, `InspectInterruption` shall report the unknown effect `unresolved-target`. | C: `TestInspectInterruptionNeedsProofForNoEffect` |
| OPC-103 | Where a completed or unknown effect exists, the outcome shall be `partial` with next action `inspect_operation`. | C: `TestInspectInterruptionClassifiesObservedAndUnknownEffects` |
| OPC-104 | Only where every candidate is proved absent, the outcome shall be `timed_out` with error `operation_timeout` where the cause is a passed deadline, and `cancelled` with error `operation_cancelled` otherwise, each with `retryable` false and next action `none` (unlike OPC-130 and OPC-131). | C: `TestInspectInterruptionNeedsProofForNoEffect` |

## Local workspace inspection

| ID | Requirement | Verified by |
|---|---|---|
| OPC-110 | In reading the native declaration, `inspect_workspace` shall read only `.devcontainer/devcontainer.json` of the canonical project root, as a regular file whose resolved path stays inside the root, of at most 2 MiB, parsed as JSON with comments; it shall refuse a declaration that resolves outside the root. | C: `TestWorkspaceReadsOnlyDeclaredConfig`, `TestWorkspaceRejectsMissingAndSymlinkedDeclaration` |
| OPC-111 | `inspect_workspace` shall report `data.state` `unknown`, an empty `resources` list, and a `configuration` entry `devcontainer.config` of layer `project` and domain `native`. | J-OC-02 |
| OPC-112 | Where the declaration selects Features, `inspect_workspace` shall add the entry `devcontainer.features` with the sorted Feature references, without options or secrets, and shall add no such entry where none are selected. | C: `TestWorkspaceReportsSelectedFeaturesWithoutOptionsOrSecrets`, `TestWorkspaceOmitsFeaturesWhenNoneAreSelected` |
| OPC-113 | `inspect_workspace` shall return the input digest of the manifest of `.devcontainer/devcontainer.json`, and a `target` of scope `local` with the canonical root. | J-OC-02 |
| OPC-114 | If the project root is missing or not a directory, or the declaration is missing, resolves outside the root or to a file that is not regular, is malformed or is too large, then `inspect_workspace` shall return outcome `failed` with error `invalid_input` and category `invalid_input`, no `target` and no `inputDigest`, and shall exit 2. | J-OC-03; C: `TestWorkspaceRejectsMalformedDeclaration` |
| OPC-115 | The inspection itself (`internal/inspection`) shall write nothing and contact no runtime, container engine or network. | Not separately verified |
| OPC-116 | `inspect_workspace` shall return the same outcome, target, input digest and `data` (apart from `observedAt`), and for a missing project the same error, through the CLI (`inspect --context local`) and through the MCP tool. | J-OC-05 |

## MCP tool

| ID | Requirement | Verified by |
|---|---|---|
| OPC-120 | `aibox mcp serve` shall expose over stdio the single tool `inspect_workspace`, marked read-only and closed-world, and no mutating tool. | J-OC-05 (one read-only tool); the closed-world mark is not separately verified (no test checks `OpenWorldHint`) |
| OPC-121 | The tool's input schema shall be closed and shall accept `requestId`, `projectRoot` (absolute) and `effectiveConfig`; it shall accept no actor, policy, executable, runtime selector or settings key. | C: `TestMCPViewParityAndEvents` (rejects `logLevel`, `logging`, `outputFormat`); actor, policy and executable members are not separately verified |
| OPC-122 | The MCP adapter shall require a canonical absolute project root and shall refuse a root that does not resolve to itself. | C: `TestPreviewBinaryMCPParity` |
| OPC-123 | The MCP adapter shall check the envelope (OPC-016) before it returns a result, shall return the result as the tool's structured output and shall mark the call as an error (`isError`) unless the outcome is `succeeded`. | J-OC-05 |
| OPC-124 | Where the project layer of an MCP call is rejected before the operation starts, the MCP adapter shall return operation `invalid_request` with outcome `failed`, error `invalid_input`, the client's `requestId` and `initiator` `mcp`; `settings-and-logging@v1` (LOG-006, OUT-006) owns the rejection, and the CLI path (`reject` in `cmd/aibox/main.go`) is described there. | C: `TestRejectedCallIsInvalidRequest` checks the result and the event; the `initiator` `mcp` is not separately verified |
| OPC-125 | aibox shall not register an operator or knowledge registry, a runtime client, an `approve` tool, a policy loader or any lifecycle tool. | Not separately verified |

## Time limits

| ID | Requirement | Verified by |
|---|---|---|
| OPC-130 | Where a use case exceeds its time limit, aibox shall (as `settings-and-logging@v1` EXE-002 also states) return outcome `timed_out` with error `operation_timeout` (category `timeout`, retryable, next action `retry_read`). | C: `TestTimeoutOutcome` |
| OPC-131 | Where the context of a use case is cancelled, aibox shall (as `settings-and-logging@v1` LOG-008 also states) return outcome `cancelled` with error `operation_cancelled` (category `interrupted`, retryable, next action `retry_read`). | C: `TestCancellationOutcome` |
| OPC-132 | Where a mutating use case runs with `logging.required` true and a failed file sink, aibox shall return outcome `refused` with error `operation_record_unavailable` before the body runs; `settings-and-logging@v1` owns the rule (LOG-031). | C: `TestRequiredSinkRefusesMutatingOperationBeforeAnyEffect` |

## Boundaries

| ID | Requirement | Verified by |
|---|---|---|
| OPC-140 | The V1-03 binary shall provide only `version`, `help`, `inspect --context local` and `mcp serve`; the other operations of `operations` are wire shapes without an implementation. | J-OC-02 |
| OPC-141 | aibox shall not claim a supported lifecycle operation, host authority or an installable release for this version. | Not separately verified (no command checks the documentation statement) |
| OPC-142 | The wire shapes of operator policy, operation records of lifecycle operations, and the payloads of operations other than `inspect_workspace` shall be checked only by schema fixtures, which prove coherence and not runtime behaviour. | J-OC-04 |

## Security and data

The resolver is part of the two-actor boundary: the program that aibox runs for the operator must not be one that a less trusted account can put there.

| Threat | Actor | Requirement |
|---|---|---|
| Another account replaces the program, a directory that leads to it or a link on the way | a local account without administrator rights | OPC-081 to OPC-083, OPC-086 |
| A container redirects a link on the way to a file of its own, which aibox then starts on the host | a container with an approved mount of the folder of the link | OPC-086, OPC-087 |
| Another account replaces the interpreter of a script, or the project chooses it | a local account without administrator rights; repository content | OPC-087, OPC-097 to OPC-099 |
| An account of the macOS group `admin` changes what stands at an accepted path | another administrator, or a process of an administrator account that has not used `sudo` | accepted, see below |

Residual risk of exception (b): on macOS a process of any administrator account can, without a password, change which file stands at an accepted path in a directory that `admin` may write, but only to a file that OPC-082 accepts, that is one owned by root or by the effective user and writable by neither group nor others.

Residual risk of access control lists: the rules read owner, group and mode bits only; a list that grants another account write access to a directory, a link or the program is not seen.

Residual risk of an owner without an account (OPC-089): the owner of a file can give itself the write bit. The number can be assigned to an account later, and a process can run under a number that has none, for example a service or a process of a container that reaches the folder through a mount (mounts of these folders are refused, OPC-087). A name service that answers "not found" while its server cannot be reached is believed, and on macOS an unreachable directory may answer "unknown user" (to be checked on a Mac). Ranges of subordinate numbers that only a name service gives are not seen. The alternative, to trust root and the effective user only, refuses Node unpacked as root from the official archive, which keeps the user ID of its builder.

Residual risk of scripts: the programs that a wrapper script itself starts are not examined, and the interpreter is not part of the returned digest.

No data is collected, stored or sent by this change.
