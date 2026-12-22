# Readings and contradictions

Where the specification is open, the suite takes the reading that refuses more.

| ID | Question | Reading |
|---|---|---|
| R1 | `hostHook`: "writes the summary to standard error before the first call", J-LC-54 says "before the first child call". The summary holds the container state and IDs (`approval.summary`), which need runtime calls. | Checked: before the delegated `up`, not before the discovery calls. **Contradiction to report.** |
| R2 | The formats of the files of `AIBOX_TEST_TR_SWAP_AFTER_READ` and `AIBOX_TEST_TR_BEFORE_WRITE` are not specified. | Swap: a JSON object of relative path to new content. `BEFORE_WRITE` is not used; `j-tr-15-links` uses links that exist before the run, so **the race itself of TR-060 is not tested**. **Gap to report.** |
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
