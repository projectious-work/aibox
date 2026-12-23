# Readings and contradictions

Where the specification is open, the suite takes the reading that refuses more.

| ID | Question | Reading |
|---|---|---|
| R1 | `hostHook`: "writes the summary to standard error before the first call". | The summary comes before the delegated `up`; discovery calls may precede it (decided by the integration owner). |
| R2 | The formats of the files of the two test hooks are not specified. | Decided by the integration owner: a JSON array applied in order, paths relative to the project root; `{"path","content"}` writes a regular file, `{"path","symlink"}` replaces the path by a link. A file that is missing, unreadable or not in this form ends the program with a non-zero status. |
| R3 | `aibox-harness merge` is not part of the V1-21 contracts. | The command and the fixture case `hooks-claude` of `harness-state@v2`. |
| R4 | The text of the line on standard error around a pause is not fixed. | A line that holds `paus`, `froz` or `freez` before the `pause` call, and one with these or `resum` after `unpause`. |
| R5 | "state the claim" (TR-001) | The claim, each condition and each `notClaimed` item in the same words; Markdown marks, case and line breaks do not count. The costs are checked by a term each. |
| R6 | A step of `attacks.json` without flags ("up", "build") where a confirmation is needed | The harness gives `--yes --expected-input-digest` (and `--resource-id`); a `not_authorized` attack and the notes "without approval" get none. |
| R7 | `engine` states of a case with steps that start with `up` and only stopped members | The fake creates the member by `up` with the declared mounts; the extra mounts of the state appear when the member is stopped, so that the last `up` meets LC-365 and not LC-364. |
| R8 | Which record holds a refusal under the lock | Where a record of the request exists: state `refused` (`failed` for `child_failed`). A missing record is accepted only for refusals that can precede the lock. |
| R9 | `approval.order`: files-only refusals have "no child call" | For attack cases without engine state, steps or faked output: the call log of the command is empty, the version probe included. |
| R10 | `pause` and `unpause` in a refusal | Allowed for `unsupported_state`, `input_changed` and `sensitive_request_refused` (TR-040). |
| R11 | A Compose file of a case | Written as JSON (valid YAML); the fake reads only JSON to create members. |
| R12 | J-LC-48 step 6 allows both `ambiguous_environment` and the native stop command for an unlisted sidecar. | Either, without effect. |
| R13 | The scenario goldens list only the home volume in `retainedData`, also where the fake creates the container. | In `scenarios-*` a created container has no default workspace bind, as the goldens describe. |
| R14 | `up --yes` without `--expected-input-digest` | A usage error (`interfaces.json` `cli.yes`), not `not_authorized`. |
| R15 | J-LC-09 step 10 and J-LC-10 step 6 say "no child call" for `not_authorized`, but whether approval is needed depends on discovery (LC-075). | No delegated and no mutating call. |
| R16 | A link that stays inside the project, put in place during a merge (TR-060 speaks of links that leave it). | Refused, as HS-053 refuses such a link; the file behind it stays byte-equal. |
| R17 | `feature-deep-edit` names no `tool`; its note asks for an MCP grant for the digest of the twin. | Both sides call `start_environment` with that grant: the edited Feature is `not_authorized`, the unchanged one runs (J-TR-03). |
| R18 | A step before the last one of a case that expects `not_authorized` | Only the last step is the attack: an earlier `remove` or `rebuild`, which always needs the confirmation (LC-082), gets it. Other earlier steps run as written. |
| R19 | A step "(aibox killed during the call)" whose engine state holds no such fault (twins) | The fake kills aibox during that call. The human output of `status` is judged by exit status and text. |
| R20 | The members of a Compose record (`priorRecord` with role and service) | The record schema has no member for the service: `resources` hold ID and role, `data.compose` of the embedded result holds the services. |
| R21 | `engine-states.json` and `fake-scenario.schema.json` against the inspection | What a scenario states on a container (`privileged`, `pidMode`, ...) is reported in `HostConfig` (`inspectMembersAdded`). |
| R22 | A definition with a CR in a `//` comment had no code of its own in `environment-lifecycle@v3` (the text is read by the CLI, TR-010). | `unsupported_definition` with no child that builds or starts, as LC-381 states it. |
| R23 | The wording of the visible escape of a control character in messages and summaries (`textRules.names` states `\u{XXXX}` for names). | The same form for every value of a summary and for the refusal that names a service. |
| R24 | A grant binds no `frozenLockfile`; `environment-lifecycle@v3` did not say whether an MCP client may turn it off. | `not_authorized`, as LC-386 states it. |

## Contradictions in the frozen data

| ID | Contradiction | What the suite checks |
|---|---|---|
| C1 | `attacks.json` `authority-yes-without-digest` expects `not_authorized`; `environment-lifecycle@v3` `interfaces.json` `cli.flagRules.yes`, which prevails over fixtures, makes `--yes` without the digest a `usage_error` before the operation starts. | `usage_error`, exit 2, no call, no record, the member still runs, also when repeated (as R14). |
| C2 | LC-366, `approval.order` and J-LC-46 want `sensitive_request_refused` "with no child call"; the socket of the selected engine endpoint (`protectedPaths`) is known only through the read-only probe. | For `protected-socket`, `protected-agent-socket-twin`, `protected-socket-variable-target` and their `j-lc-46-*` variants only: `devcontainer --version`, `context inspect` and `info` are allowed; any other call fails. |
| C3 | S26 step `up` has no confirmation and expects `unsupported_state` under the lock; its definition holds `db/container_env:sensitive`, so LC-076 and LC-082 refuse such an `up` with `not_authorized` before the lock. S19 confirms the same definition. | The step gets `--expected-input-digest <DIGEST> --yes`; result and call list are those of the scenario. |
| C4 | Resolved by `environment-lifecycle@v4` (LC-379): `environment-lifecycle@v3` `compose.classification.relativeBind` and `buildSources.resolution` resolve a relative path against the folder of the file that states it. Compose (compose-go v2.17.0, `recorded/compose.json`) resolves every relative path of every file of `dockerComposeFile` against the folder of the first. | Both statements are wrong about Compose; the suite judges the path where Compose puts it (`regressions`, f02-*; TR-017). `environment-lifecycle@v4` will correct them. |
| C5 | An earlier `writtenValues.imageUser.dockerfileVariables` of v4 let an ARG before the first FROM override the image's ENV in a USER line, and let ENV shadow ARG and build argument. A podman build gives the image's value for `ARG E=g / FROM base / USER $E`. | The repaired rule takes a value only where every defining place agrees: `global-arg-over-image-env` and `env-over-arg` are refused. |
| C6 | `user-on-next-line`: the recorded CLI takes `root` from the line after a USER without operand; Docker rejects such a file. | By `imageUser` an empty operand is `root`, so both readings agree and no wrong user can result: accepted. |
