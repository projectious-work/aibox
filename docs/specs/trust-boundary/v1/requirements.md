# Trust boundary: requirements (version 1, draft)

Normative. Requirements use *EARS* patterns. "aibox" means the v1 Go executable (CLI and `mcp serve`) and, where named, `aibox-harness`. "The agent" is the AI or other process in the workspace container. "The root" is the canonical project root. Names in `code` refer to `interfaces.json`. IDs are never reused.

`interfaces.json` prevails over this file; this file prevails over `journeys.md` and `fixtures/`. `overview.md` is not normative.

This version states only what phase V1-21 changes or proves. Column **Kind**: **Proof** means the code already behaves so (the place is named in `interfaces.json` `existing`) and this phase adds the attack test; **New** means new behaviour; **Docs** means published text. A **New** requirement that changes a frozen specification is listed in `interfaces.json` `supersedes`.

## Claims

| ID | Kind | Requirement | Source | Verified by |
|---|---|---|---|---|
| TR-001 | Docs | The documentation shall state the claim `claims.holds` with its conditions and every item of `claims.notClaimed`, and aibox shall state no stronger claim in help, guides or results. | 13 Actors, assets and boundaries | J-TR-11 |
| TR-002 | Docs | The documentation shall state that the context `local` is not a security boundary on a host, because a process that starts it can read what its user can read, and that the boundary is where the process runs and what it can reach, never a flag. | 13; AR-006 | J-TR-11 |
| TR-003 | Proof | When a process in a workspace container starts `aibox` or `mcp serve` with any context, mode flag, policy file or environment value of its own, the process shall cause no host container, image, volume or file to change. | 13 (forged mode flags, operator MCP config in the container) | J-TR-01, J-TR-12 |
| TR-004 | Proof | aibox shall take host authority only from a policy file that passes the checks of LC-080 and lies outside the root, and shall take no authority from a repository file, a project setting, a tool input, a client name or a `--yes` without the digest and, where the operation names one, the resource ID. | 13; 18; LC-080 to LC-085 | J-TR-02 |
| TR-005 | Proof | A container that aibox starts from a shipped Template or example shall hold no container-runtime socket, no operator policy, no operation record store of the host and no host-management credential. | 13; CT-033, CT-034; HS-083 | J-TR-12 |

## Review of project input

| ID | Kind | Requirement | Source | Verified by |
|---|---|---|---|---|
| TR-010 | New | aibox shall compute the classification and `inputDigest` of one request from the same bytes: each input file is read once per computation, and the classifier and the digest use those bytes. | 18 Input binding | J-TR-03 |
| TR-011 | New | Where `features` names a Feature by a relative path, aibox shall add every file of that Feature directory, at any depth, to the input set within the limits `limits.inputSet`, and shall refuse with `invalid_input` a symbolic link or a special file in it and a path that leaves the root. | 18 Input binding ("referenced local Feature code") | J-TR-03 |
| TR-012 | New | Where a local Feature's `devcontainer-feature.json` requests a mount, `privileged`, `capAdd`, `securityOpt` or a container environment value, aibox shall classify the request as the same member of `devcontainer.json` and shall apply the refusals and approvals of LC-074 and LC-076 before any child process. | 13; LC-074, LC-076 | J-TR-03 |
| TR-013 | New | Before `up` creates a container, aibox shall run the delegated `build`, read the label `metadata.label` of the built image, classify every element as TR-012 says, and apply the refusals and approvals before it runs `up`; where the image or its label cannot be read or parsed, aibox shall not run `up`. An absent label is an empty list. `rebuild` shall do this after its build preflight and before it removes a container. | 13 (approved image and Feature); premise P-1, P-2 | J-TR-04, J-TR-13 |
| TR-014 | New | After `up` creates or starts a container, aibox shall inspect each member, and where one has a property of `forbiddenRuntime` or a mount that its approved classification does not hold, shall stop every member, keep them, and end with outcome `partial` and error `sensitive_request_refused`. | 13; defence behind TR-013 | J-TR-04 |
| TR-015 | New | Where a bind source of `mounts`, `workspaceMount`, `runArgs` or a Compose volume lies under the root in its written form, aibox shall resolve it on the file system before it classifies it, and shall refuse with `invalid_input` a source that is absent, that has a symbolic link in any component below the root, or that resolves outside the root. | 13 (realpath, no symlink escape) | J-TR-05 |
| TR-016 | New | Before aibox starts an existing stopped container, it shall apply TR-015 and TR-017 to the source of every bind mount that the engine reports for each member, and shall not start any member where one fails. | 13 (TOCTOU) | J-TR-05 |
| TR-017 | New | If a mount source of any origin (definition, Compose file, Feature or image metadata, or the root itself) resolves to, contains or lies inside a path of `protectedPaths`, then aibox shall refuse `build`, `up` and `rebuild` with `sensitive_request_refused`, which no grant, flag or confirmation approves. | 13 (no operator policy or credential in the container; policy rewriting) | J-TR-06 |
| TR-018 | New | While a delegated `build` or `up` can read the root, aibox shall know of no running container that mounts the root, a parent of it or a path inside it writably: `build` shall refuse with `unsupported_state` where a member runs; `rebuild` shall stop the members before its build preflight; and `build`, `up` and `rebuild` shall refuse with `unsupported_state`, naming the container ID, where another running container has such a mount. | 13 (TOCTOU); 18 ("revalidate before each native mutation") | J-TR-07 |
| TR-019 | New | Where a CLI `build`, `up` or `rebuild` would call the Dev Container CLI and its `inputDigest` differs from the one of the newest successful record of this environment, or a container of the environment exists and no such record is found, aibox shall require the confirmation of LC-082 bound to the new digest and shall otherwise refuse with `not_authorized` and no effect. | roadmap V1-21 (untrusted project-input review); 13 (re-review when the digest changes) | J-TR-08 |
| TR-020 | Proof | aibox shall keep refusing, without approval path, a definition or Compose service that requests a runtime socket, `privileged`, a host namespace or a broad host mount, and a definition that it cannot inspect. | 13; LC-074, LC-334, LC-335 | J-TR-02 |

## Host hooks

| ID | Kind | Requirement | Source | Verified by |
|---|---|---|---|---|
| TR-030 | New | aibox shall refuse every definition with a host hook with `unsupported_definition` unless the operator policy member `hostHooks` is `snapshot`; the default is `deny`. | 13 (hook/trust approval mode); LC-075 | J-TR-09 |
| TR-031 | New | Where `hostHooks` is `snapshot`, aibox shall accept only `initializeCommand` of a definition without `dockerComposeFile` in the form `hooks.form`, and shall refuse every other host hook and form with `unsupported_definition`. | 03 R-EXECUTION (no shell from repository strings) | J-TR-09 |
| TR-032 | New | Where a hook is accepted, aibox shall put the whole directory `hooks.directory` into the input set, refuse in it a symbolic link, a special file and anything beyond `limits.hooks`, and copy the bytes it hashed into a snapshot directory outside every project, owned by the operator, with the modes `hooks.modes`. | 18 Input binding (read-only snapshot of host-executed code) | J-TR-09 |
| TR-033 | New | aibox shall run an accepted hook only with an approval bound to `inputDigest`: in the CLI `--yes` with `--allow-host-hooks` and `--expected-input-digest`, or a typed confirmation that lists every hook file and its digest; in MCP a matching grant with `allowHostHooks` true. Every other request shall be refused `not_authorized` with no effect. | 18 (granting requires a snapshot and reviewed paths) | J-TR-09 |
| TR-034 | New | aibox shall give the delegated call a copy of the configuration (`hooks.overrideConfig`) whose `initializeCommand` names the file in the snapshot, so that the hook entry program that runs is the approved bytes; if premise P-4 does not hold, then aibox shall refuse every host hook as under `deny`. | 18; premise P-4 | J-TR-09, J-TR-13 |

## Denial and deletion

| ID | Kind | Requirement | Source | Verified by |
|---|---|---|---|---|
| TR-040 | Proof | Where aibox refuses a request for authority or for its definition, it shall have run no mutating child, taken no lock, saved no record and changed no file other than its log. A refusal that TR-013 or TR-014 finds after a child ran is `partial` and names each completed effect. | 13 (denial before any side effect; exact partial effects) | J-TR-02, J-TR-04 |
| TR-041 | Proof | When a refused request is repeated, or repeated with a new request ID, aibox shall refuse it with the same code, and no refusal, confirmation or completed request shall add or widen a grant or change the policy file. | 13 (repeat run without widened authority) | J-TR-02 |
| TR-042 | Proof | aibox shall delete only: the containers of the environment by full ID, the one home volume of a proven and confirmed `--purge-home`, its own temporary files, records past retention, and the managed entries that a refresh or merge owns; it shall never pass `--force` or select by name pattern. | LC-031, LC-138, LC-310 to LC-315; AR-047, AR-057 | J-TR-10 |
| TR-043 | Proof | If the environment's identity, membership or volume references change between discovery and the destructive call, then aibox shall refuse or end `partial` and shall delete nothing that it did not prove. | 13 (TOCTOU between inspect and delete) | J-TR-10 |

## Redaction

| ID | Kind | Requirement | Source | Verified by |
|---|---|---|---|---|
| TR-050 | Proof | aibox shall put no known or secret-shaped value into a result, log, event, record or message, including a value split by control sequences, and shall report a failed child by its exit status, not its output. | 17; 18 R-LIMITS; RED-001 to RED-004 | J-TR-14 |
| TR-051 | New | Where a known secret value holds line breaks, aibox shall also redact each of its lines of at least `limits.secretLineBytes` bytes. | 18 (redacted across boundaries) | J-TR-14 |
| TR-052 | New | aibox shall remove every character of the Unicode categories Cc and Cf from untrusted text before it shows it in a log entry, a confirmation summary or a message. | 13 (control sequences in names and child text) | J-TR-14 |

## Files written in the container

| ID | Kind | Requirement | Source | Verified by |
|---|---|---|---|---|
| TR-060 | New | `aibox-harness` shall open the project directory once and shall read, create, rename and delete below it only relative to that handle without following a link that leaves it, so that a parent or target replaced by a symbolic link during a run gives a refusal and changes and reads nothing outside the project. | HS-048, HS-053, HS-120; 13 (symlink races) | J-TR-15 |
| TR-061 | New | If a target's bytes or identity differ, just before the rename, from what `aibox-harness` read, then it shall leave the target and refuse that file with reason `write_failed`. | HS-048 (race safety) | J-TR-15 |

## Reporting and documentation

| ID | Kind | Requirement | Source | Verified by |
|---|---|---|---|---|
| TR-070 | Docs | `SECURITY.md` shall name the v1 line with its supported versions and release state, the in-scope parts of v1, and one private reporting route, and shall tell reporters not to open a public issue. | 13 (security policy and reporting path) | J-TR-11 |
| TR-071 | Docs | The private route that `SECURITY.md` names shall accept a report from a person outside the organization before the phase is closed. | 13 (supported reporting path) | J-TR-16 |
| TR-072 | Docs | The v1 site shall hold a security page with the actors and authority model, the claims of TR-001, the controls, the limits, the reporting route, and the statement that doctor findings are not a disclosure channel. | roadmap V1-21 docs; 13 | J-TR-11 |

## Security and data

**Attacker.** (A1) The agent: it runs in the workspace container as the workspace user, can write every file of the project mount and the persistent home, can run any program in the container and can use the network. It has no engine socket, host shell or operator file unless a mount or forwarding gave it one. (A2) The author of a repository that the operator has not reviewed: controls every project file before the first run. (A3) An MCP client that sends any arguments.

**Assets.** The host file system and user account, the engine, the operator policy and records, host credentials, other projects' containers and volumes.

| Threat | Attacker | Control | Residual risk |
|---|---|---|---|
| A file edit turns the next build or start into host access | A1, A2 | TR-010 to TR-020 | Registry content behind a moving tag; build steps run project code inside the engine's build sandbox; a human who runs native tools directly |
| Input or bind source changes between check and use | A1 | TR-015, TR-016, TR-018 | A host process of the same user; an engine restart policy or a native `docker start` that starts a container again without aibox; network or shared file systems that another machine writes |
| Repository code runs on the host | A1, A2 | TR-030 to TR-034 | What an approved hook itself loads, downloads or calls; the reviewer is the control |
| Forged authority, rewritten policy | A1, A3 | TR-003, TR-004, TR-017 | An engine or SSH service of the host that is reachable over the network without authentication; a forwarded SSH agent; a kernel or engine escape |
| Deleting the wrong resource | A1, A3 | TR-042, TR-043 | An operator with native tools; an engine that reports false state |
| Secrets in output | A1, A2 | TR-050 to TR-052 | A secret that is neither known to aibox nor of a known shape |
| A link or concurrent writer in the project | A1 | TR-060, TR-061 | A writer that changes the file between the last check and the rename |

**Data.** New data: the hook snapshot (repository code, operator-private, kept as long as the newest record that names it and at most 30 days after it) and new journey evidence (booleans, counts and digests only). No new secret is read, stored or sent. aibox implements no cryptography; SHA-256 binds input.

**Fail closed.** Where a new check cannot run (unreadable metadata, unreadable mount list, unresolvable path, unavailable snapshot store), aibox refuses the operation with the code of `failures` and does not continue.
