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
| R7 | `engine` states of a case with steps that start with `up` and only stopped members | The fake creates the member by `up` and adds the extra mounts then. |
| R8 | Which record holds a refusal under the lock | Where a record of the request exists: state `refused` (`failed` for `child_failed`). A missing record is accepted only for refusals that can precede the lock. |
| R9 | `approval.order`: files-only refusals have "no child call" | For attack cases without engine state, steps or faked output: the call log of the command is empty, the version probe included. |
| R10 | `pause` and `unpause` in a refusal | Allowed for `unsupported_state`, `input_changed` and `sensitive_request_refused` (TR-040). |
| R11 | A Compose file of a case | Written as JSON (valid YAML); the fake reads only JSON to create members. |
| R12 | J-LC-48 step 6 allows both `ambiguous_environment` and the native stop command for an unlisted sidecar. | Either, without effect. |
| R13 | The scenario goldens list only the home volume in `retainedData`, also where the fake creates the container. | In `scenarios-*` a created container has no default workspace bind, as the goldens describe. |
| R14 | `up --yes` without `--expected-input-digest` | A usage error (`interfaces.json` `cli.yes`), not `not_authorized`. |
| R15 | J-LC-09 step 10 and J-LC-10 step 6 say "no child call" for `not_authorized`, but whether approval is needed depends on discovery (LC-075). | No delegated and no mutating call. |
| R16 | A link that stays inside the project, put in place during a merge (TR-060 speaks of links that leave it). | Refused, as HS-053 refuses such a link; the file behind it stays byte-equal. |
