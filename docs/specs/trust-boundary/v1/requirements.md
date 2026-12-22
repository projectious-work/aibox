# Trust boundary: requirements (version 1, draft)

Normative. Requirements use *EARS* patterns. "aibox" means the v1 Go executable (CLI and `mcp serve`) and, where named, `aibox-harness`. "The agent" is the AI or other process in the workspace container. "The root" is the canonical project root. A "member" is a container of the environment (LC-006, LC-337). Names in `code` refer to `interfaces.json`. IDs are never reused; TR-031 to TR-034 and TR-061 are retired.

`interfaces.json` prevails over this file; this file prevails over `journeys.md` and `fixtures/`. `overview.md` is not normative.

This version states only what phase V1-21 changes or proves. Column **Kind**: **Proof** means the code already behaves so (`interfaces.json` `existing`) and this phase adds the test; **New** means new behaviour; **Docs** means published text. New behaviour that changes a frozen specification is listed in `interfaces.json` `supersedes`.

## Claims

| ID | Kind | Requirement | Source | Verified by |
|---|---|---|---|---|
| TR-001 | Docs | The documentation shall state the claim `claims.holds` with its conditions and every item of `claims.notClaimed`, and aibox shall state no stronger claim in help, guides or results. | 13 Actors, assets and boundaries | J-TR-11 |
| TR-002 | Docs | The documentation shall state that the context `local` is not a security boundary on a host, and that the boundary is where a process runs and what it can reach, never a flag. | 13; AR-006 | J-TR-11 |
| TR-003 | Proof | When a process in a workspace container starts `aibox` or `mcp serve` with any context, mode flag, policy file or environment value of its own, the process shall cause no host container, image, volume or file to change. | 13 (forged mode flags, operator MCP config in the container) | J-TR-01, J-TR-12 |
| TR-004 | Proof | aibox shall take host authority only from a policy file that passes the checks of LC-080 and lies outside the root, and shall take no authority from a repository file, a project setting, a tool input, a client name or a `--yes` without the digest and, where the operation names one, the resource ID. | 13; 18; LC-080 to LC-085 | J-TR-02 |
| TR-005 | Proof | A container that aibox starts from a shipped Template or example shall hold no container-runtime socket, no operator policy, no operation record store of the host and no host-management credential. | 13; CT-033, CT-034; HS-083 | J-TR-12 |

## Review of project input

| ID | Kind | Requirement | Source | Verified by |
|---|---|---|---|---|
| TR-021 | New | aibox shall pass `--mount-workspace-git-root false` on every delegated command that accepts the option and computes the workspace mount or folder (`up`, `exec`), so that the workspace mount of a definition without `workspaceMount` is the root and no repository setting selects another directory. | 13 (explicit native mounts only); LC-081; fact F-5 | J-TR-17, J-TR-12 |
| TR-022 | New | aibox shall refuse with `sensitive_request_refused` every `build.options` flag that is not in `buildOptions.allowed`, and every `cacheFrom` or Compose `cache_from` value that is not an image reference. | 13 (arbitrary host command and path); LC-074 | J-TR-18 |
| TR-023 | New | aibox shall treat a `runArgs` namespace value `container:` as `host_namespace`, and a `runArgs` restart policy other than `no` as a sensitive entry that needs approval. | 13 (other projects' containers); LC-076 | J-TR-18 |
| TR-010 | New | aibox shall compute the classification and `inputDigest` of one computation from the same bytes: each input file is read once. | 18 Input binding | J-TR-03 |
| TR-011 | New | Where `features` or the relative `dependsOn` of a local Feature names a Feature by a relative path, aibox shall add every file of that directory, at any depth, to the input set within `limits.inputSet`, following `dependsOn` until no new directory appears, and shall refuse with `invalid_input` a symbolic link or special file in it and a path that leaves the root. | 18 ("referenced local Feature code") | J-TR-03 |
| TR-012 | New | aibox shall classify the members `metadata.membersRead` of every local Feature of TR-011 and shall refuse with `sensitive_request_refused`, before any child process, every sensitive entry that the classification of the definition does not already hold with the same kind, target and source. | 13; LC-074, LC-076 | J-TR-03 |
| TR-013 | New | Before `up` creates a container, aibox shall run the delegated `build`, read the label `metadata.label` of the built image and apply TR-012 to every element; where a sensitive entry is new, or the image or its label cannot be read or parsed, aibox shall not run `up` and shall end as `failures` says. An absent label is an empty list. `rebuild` shall do this after its build preflight and before it removes a container. | 13 (approved image and Feature); facts F-1, F-2 | J-TR-04 |
| TR-014 | New | After `up` creates or starts members, aibox shall inspect each, and where one holds a property of `forbiddenRuntime` or a bind mount outside `expectedMounts`, shall stop every member, keep them, and end `partial` with `postcondition_failed`, naming the property. | 13; defence behind TR-013 | J-TR-04 |
| TR-015 | New | Where a bind source (definition, `runArgs`, Compose, local Feature or image metadata), the Dockerfile or a build context or additional context lies under the root in its written form, aibox shall resolve it on the file system before it classifies it, and shall refuse with `invalid_input` one that is absent, has a symbolic link in a component below the root, or resolves outside the root. The message names the path relative to the root; for an absent bind source it says which directory to create. A source that holds a `${...}` that aibox cannot resolve keeps the class of the classifier and is never ordinary. | 13 (realpath, no symlink escape) | J-TR-05, J-TR-18 |
| TR-016 | New | Before aibox starts an existing stopped member, it shall apply TR-015 and TR-017 to the source of every bind mount that the engine reports for each member and compare it with `expectedMounts`, and shall not start any member where one fails. | 13 (TOCTOU) | J-TR-05 |
| TR-017 | New | If a mount source of any origin, resolved as the engine will receive it (variables as the pinned CLI substitutes them in `environment.child`, including default values), is refused by the rules of LC-074 or meets `protectedPathRule`, then aibox shall refuse `build`, `up` and `rebuild` with `sensitive_request_refused`, which no grant, flag or confirmation approves. | 13 (no operator policy or credential in the container; policy rewriting) | J-TR-06 |
| TR-024 | New | Where a Compose definition gives one service a writable mount of an ancestor of a bind source that another service mounts from below the root, aibox shall classify that bind source as sensitive, and after `up` shall apply TR-015 again to every member's sources and act as TR-014 says where one fails. | 13 (TOCTOU between members) | J-TR-05 |
| TR-019 | New | Where a CLI `build`, `up` or `rebuild` would run a delegated call and its `inputDigest` differs from that of the newest `succeeded` record of a `build`, `up` or `rebuild` of this environment whose delegated call ran, or a member exists and no such record is found, aibox shall require the confirmation of LC-082 bound to the new digest, naming the changed files as `changedFiles` says, and shall otherwise refuse with `not_authorized` and no effect. | roadmap V1-21 (untrusted project-input review); 13 (re-review when the digest changes) | J-TR-08 |
| TR-020 | Proof | aibox shall keep refusing, without approval path, a definition or Compose service that requests a runtime socket, `privileged`, a host namespace or a broad host mount, and a definition that it cannot inspect. | 13; LC-074, LC-334, LC-335 | J-TR-02 |

## Writers while the root is read

| ID | Kind | Requirement | Source | Verified by |
|---|---|---|---|---|
| TR-018 | New | Before every delegated `build` or `up`, including the build preflight of `rebuild` and the build before `up`, aibox shall pause every running member that has a writable mount of the root, of a parent of it or of a path inside it, and after the call ends, whatever its result, including cancellation and time limit, shall unpause exactly the containers that it paused. A member that was paused before stays paused. | 13 (TOCTOU); 09, 18 (the running environment is not stopped or replaced); fact F-6 | J-TR-07, J-TR-12 |
| TR-025 | New | aibox shall save the ID of a container in the record member `pausedContainers` before it pauses it and shall remove it only after inspection shows it unpaused. When a mutating operation reconciles a stale record that lists IDs, it shall first unpause each that still exists, is paused and carries the labels of this environment; where that fails it shall end `recovery_required`. Where a container cannot be unpaused at the end of an operation, the outcome shall be `partial` with `postcondition_failed` and the message shall name the ID and the native command that unpauses it. | 18 durable recovery | J-TR-07 |
| TR-026 | New | If a `pause` fails or the container is not paused afterwards, or a running container that is not a member has a writable mount as TR-018 names, or the list of running containers cannot be read, then aibox shall unpause what it paused and refuse with `unsupported_state`, naming the container, before the delegated call. | 13; fail closed | J-TR-07 |
| TR-027 | New | After the writers are paused or absent and before each delegated call, aibox shall compute the classification and `inputDigest` again and shall end as `failures` says where they differ from the approved ones. | 18 ("revalidate before each native mutation") | J-TR-07 |

## Host hooks

| ID | Kind | Requirement | Source | Verified by |
|---|---|---|---|---|
| TR-030 | Proof | aibox shall refuse `build`, `up` and `rebuild` of every definition and Compose service that has a host-executed hook with `unsupported_definition`, whatever flag, grant member or policy says; it shall provide no flag that allows one, and the grant member `allowHostHooks` shall have no effect. | 13; 18 (host hooks denied by default; chapter 18 allows granting only with a protected snapshot, which v1 does not provide, open question Q3); LC-075 | J-TR-09 |

## Denial and deletion

| ID | Kind | Requirement | Source | Verified by |
|---|---|---|---|---|
| TR-040 | Proof | Where aibox refuses a request for authority or for its definition before a delegated call, it shall have run no mutating child, saved no record and changed no file other than its log. A refusal after a child ran is `partial` and names each completed effect. | 13 (denial before any side effect; exact partial effects) | J-TR-02, J-TR-04 |
| TR-041 | Proof | When a refused request is repeated, or repeated with a new request ID, aibox shall refuse it with the same code, and no refusal, confirmation or completed request shall add or widen a grant or change the policy file. | 13 (repeat run without widened authority) | J-TR-02 |
| TR-042 | Proof | aibox shall delete only: members by full ID, the one home volume of a proven and confirmed `--purge-home`, its own temporary files, records past retention, and the managed entries that a refresh or merge owns; it shall never pass `--force` or select by name pattern. | LC-031, LC-138, LC-310 to LC-315; AR-047, AR-057 | J-TR-10 |
| TR-043 | Proof | If the environment's identity, membership or volume references change between discovery and the destructive call, then aibox shall refuse or end `partial` and shall delete nothing that it did not prove. | 13 (TOCTOU between inspect and delete) | J-TR-10 |

## Redaction

| ID | Kind | Requirement | Source | Verified by |
|---|---|---|---|---|
| TR-050 | Proof | aibox shall put no known or secret-shaped value into a result, record, message or `read_logs` entry, including a value split by escape sequences. Child output reaches a result or record only as the exit status; the log event field `stderrTail` of LC-203 is covered by TR-053. | 17; RED-001, RED-002; OI-108 | J-TR-14 |
| TR-053 | New | aibox shall process `stderrTail` in the order redact, remove escape sequences and control characters, redact again, before the length cut and after it. | 18 (redacted before a sink); OI-108 (same order) | J-TR-14 |
| TR-051 | New | Where a known secret value holds line breaks, aibox shall also redact each of its lines of at least `limits.secretLineBytes` bytes. | 18 (redacted across boundaries) | J-TR-14 |
| TR-052 | New | In log entries and child text aibox shall remove the Unicode categories Cc and Cf as `textRules` says, before the second redaction; in names and paths of a confirmation summary or message it shall show each such character as a visible escape. | 13 (control sequences in names and child text) | J-TR-14 |

## Files written in the container

| ID | Kind | Requirement | Source | Verified by |
|---|---|---|---|---|
| TR-060 | New | `aibox-harness` shall open the project directory once and shall read, create, rename and delete below it only relative to that handle without following a link that leaves it, so that a parent or target replaced by a symbolic link during a run gives a refusal and changes and reads nothing outside the project. This is robustness: the helper runs with the agent's own rights. | HS-048, HS-053, HS-120; 13 (symlink races) | J-TR-15 |

## Reporting and documentation

| ID | Kind | Requirement | Source | Verified by |
|---|---|---|---|---|
| TR-070 | Docs | `SECURITY.md` shall name the v1 line with its supported versions and release state, the in-scope parts of v1, and one private reporting route, and shall tell reporters not to open a public issue. | 13 (security policy and reporting path) | J-TR-11 |
| TR-071 | Docs | The private route that `SECURITY.md` names shall accept a report from a person outside the organization before the phase is closed. | 13 (supported reporting path) | J-TR-16 |
| TR-072 | Docs | The v1 site shall hold a security page with the sections `docs.securityPageSections`, which state the authority model, the claims of TR-001, the controls, the limits and costs `docs.costs`, the reporting route, and that doctor findings are not a disclosure channel. | roadmap V1-21 docs; 13 | J-TR-11 |

## Security and data

**Attacker.** (A1) The agent: it runs in the workspace container as the workspace user, can write every file of the project mount and the persistent home, can run any program in the container and can use the network. It has no engine socket, host shell or operator file unless a mount or forwarding gave it one. (A2) The author of a repository that the operator has not reviewed. (A3) An MCP client that sends any arguments.

**Assets.** The host file system and user account, the engine, the operator policy and records, host credentials, other projects' containers and volumes.

| Threat | Attacker | Control | Residual risk |
|---|---|---|---|
| A project file or repository setting turns the next build or start into host access | A1, A2 | TR-010 to TR-017, TR-019 to TR-023 | Registry content behind a moving tag, also between the build and the `up` that builds again; build steps run project code inside the engine's build sandbox; a human who runs native tools directly |
| Input or a bind source changes between check and use | A1 | TR-015, TR-016, TR-018, TR-024 to TR-027 | A host process of the same user; a container started after the check, by the delegated call itself or by a restart policy; between two members of a Compose environment at start; `attach`, which reads the configuration while the agent runs (it runs no host command); shared file systems that another machine writes |
| Repository code runs on the host | A1, A2 | TR-030 | A native tool that a human runs directly |
| Forged authority, rewritten policy | A1, A3 | TR-003, TR-004, TR-017 | A host engine or SSH service reachable over the network without authentication; a forwarded SSH agent; a kernel or engine escape; a CLI package outside the launcher's directory |
| Deleting the wrong resource | A1, A3 | TR-042, TR-043 | An operator with native tools; an engine that reports false state |
| Secrets or terminal control in output | A1, A2 | TR-050 to TR-053 | A secret that aibox neither knows nor recognizes by shape; `attach` passes container output to the terminal unfiltered |
| A link in the project redirects a helper write | A1 | TR-060 | None beyond the agent's own rights |

**Data.** New record members: per-file SHA-256 digests (`inputFiles`, never for a secret-bearing file), the flag `delegatedCall` and paused container IDs; retention as for records. Evidence holds booleans, counts, versions and digests only. No new secret is read, stored or sent. aibox implements no cryptography; SHA-256 binds input.

**Fail closed.** Where a new check cannot run (unreadable metadata, container list or path; a pause that does not work), aibox refuses with the code of `failures` and does not continue.
