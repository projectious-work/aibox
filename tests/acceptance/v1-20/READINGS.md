# V1-20 acceptance: ambiguities of the frozen specification and the reading that each test uses

The suite is written from `docs/specs/v0-migration/v1` (frozen, `Spec: v0-migration@v1`) and `operator-interface@v5` only. Where the
text allows two readings, the test uses the reading below and says so in its evidence (`readings`). A failure that rests on one of
these readings has to be classified by the spec owner (reading wrong, product wrong, or spec to be clarified). Nothing here changes
the frozen specification.

| id | requirement | ambiguity | reading tested |
|---|---|---|---|
| AM-01 | MG-011, MG-040 | what `manifest.json` in the state directory holds | the plan document itself (compared with the golden plan after the root is put back, digest recomputed) |
| AM-02 | MG-010, MG-012 | the golden plans hold `source.root: "/ROOT"` (symbolic), so their digests cannot be reproduced from a real directory | the suite recomputes the digest independently over the golden with the real root substituted and compares it with the product's; the golden digest itself is checked as pure arithmetic over the golden (unit control) |
| AM-03 | MG-141 | the exact value forms of the seams (`_KINDS`, `_OWNERS`, `_SIZES`, `_UNREADABLE` lists, relative paths, owner uid) | comma-separated `path=value`, project-relative paths; an owner seam names a uid that is not the caller's; `_ENDPOINT` is `sha256:<64 hex>`, empty means unreachable (interfaces.json) |
| AM-04 | MG-051 | `journeys.md` J-MG-04 step 2 says c03 gives no processkit finding; the reviewed `results/summary.json` lists `processkit_recommendation` for c03, and MG-051 asks for it where `[context]` is set | the reviewed result and MG-051 (the finding is present) |
| AM-05 | MG-051 | the acknowledgement "names the v0 source and version"; the reviewed finding holds only the source (`v0:aibox.toml`) | the source is named and starts with `v0:`; a missing version is noted, not failed |
| AM-06 | MG-040, MG-140 | the shape of the coverage data in the plan | `coverage.rows[]` with `id`/`disposition`, `catalogRows`, `presentRows`, `byDisposition` as in the golden plans |
| AM-07 | MG-083 | where the backup's permission bits are recorded | in the journal `backup` event member `mode` (octal string) |
| AM-08 | MG-012 | whether every finding carries `observedAt` | yes (the golden envelope has it; it is not part of the digest) |
| AM-09 | MG-011, MG-062 | the form of the "digest of key names" of the local files | not asserted (only that no value reaches the plan, an output or the state outside `private/`) |
| AM-10 | MG-022 | `journeys.md` J-MG-11 names three settings; the reviewed result counts 2 blockers for c10 | at least two `conflicting_alias` findings, each naming two source paths and no value |
| AM-11 | MG-046, MG-140 | "93 convert to a Feature": distinct Feature ids or tools | distinct ids are at most 93 (several tools share a Feature) and at least 80; 5 are `tool_removed` |
| AM-12 | MG-141, J-MG-25 | the number of durable effects (46 in `interrupts.json`) | discovered by running (smallest `crash_after` that completes); the reviewed count is only a hint and a difference is noted, never failed |
| AM-13 | MG-113 | directory modes of the state | files 0600; no state directory writable by group or others; `private/` 0700 (MG-063) |
| AM-14 | MG-002 | how to observe that `up`, `doctor`, `refresh` read no v0 file | a FIFO in the place of a v0 file would block a reader; `doctor` and `help` have to return |
| AM-15 | MG-113 | where the operation record of a migration is readable (`inspect_operation`) | `inspect_operation` of the operator context with the request ID of the apply returns the record (OI-036) |
| AM-16 | MG-084, MG-101 | the scenarios swap a parent link or create a user file *during* the apply (hook); a black box can only do it while the process is down, and a resume may already see the changed source | `migration_conflict` (exit 6) or `input_changed` (exit 2) is accepted; in both cases nothing is written or removed through the link and the user file stays |
| AM-17 | MG-141 | what the shipped binary does with an `AIBOX_TEST_*` variable | it refuses (exit not 0, no success) and changes nothing |
| AM-18 | MG-029, OI | `--format`: the interface file says `text|json`, operator-interface@v5 says `human|json|yaml` | `human`, `json` and `yaml` are accepted; `xml` is a usage error |
| AM-19 | MG-080 | a wrong digest with a plan id that is current | `input_changed`, exit 2 (as in `scenarios.json`); the plan id is that of the preview |
| AM-20 | MG-086 | how a crash is seen from outside | the process ends by a signal (the seam kills it) or prints no valid envelope |
| AM-21 | MG-080, MG-082, MG-089, MG-103, MG-104, MG-113 | "change nothing" against the lock and the operation record that the same version requires | after an apply or a rollback, new private directories, empty lock files and the one record of that request, whose state equals the outcome, are bookkeeping of operation-core@v1 and no change; everything else in the state directory is; a preview is excused nothing (MG-003), and `busy` and `dependency_missing` leave no lock file and no record |
| AM-22 | MG-081, MG-029 | whether a usage error prints an envelope | as grammar g09 to g14 of operator-interface@v5: with `--format json` the `invalid_request` envelope, without it nothing on stdout (g40) |
| AM-23 | MG-110 | the three envelopes in `fixtures/results/` hold `actors.executor` `operator`; every other frozen result of a CLI call (environment-lifecycle@v2, operator-interface@v5) holds `aibox` | `aibox`: defect of the reference model (`migration_reference.py`), for the next version of the specification; the rest of the envelope is compared as it stands |
| AM-24 | MG-060, MG-062 (round 1, F1) | what a path setting of the versioned `aibox.toml` that names a private source gives | `input_not_read` on the setting for `dockerfile_local` and `docker_compose_override` (decision of the integration owner of 2026-12-22), by cleaned path, without regard to case (the test uses a second file of the other spelling, which a case-sensitive file system keeps apart) and by file identity (hard link, also to a file below the home); no value and no sha256 of the content in any output or in the state outside `private/` and `backup/`. For `docker_compose`, the post-create command and `local_env`, which the migration does not read, only the leak is checked |
| AM-25 | MG-061 (round 1, minor 4) | which `.gitignore` lines ignore the env file | a line that Git does not honour for the file does not count (a directory-only pattern, a leading space). An escaped line that Git honours (`\.aibox-local.env`) is not asserted |
| AM-26 | MG-105 (round 1, F3) | rollback without `aibox.toml` and without `devcontainer.json` | refused without a change; the message names one of the two files. Code and outcome are not asserted |
| AM-27 | MG-063, MG-100 (round 1, F4) | rollback where the state of an earlier run lies inside the project | stays possible (decision of the integration owner); apply is `failed`/`invalid_input` |
| AM-28 | MG-111 (round 1, minor 6) | the code where the operation record cannot be written | `io_error` (decision of the integration owner); shown with a regular file where the record directory belongs, because the gate runs as root and a mode does not stop it |
| AM-29 | MG-065, MG-130 | a decisions file that is a symbolic link | not followed: `decisions_invalid` or `invalid_input` |
| AM-30 | MG-130, MG-082 (round 1, minor 8) | a CLI operator policy inside the project | its runtime is never started; whether the apply then ends with a refusal or uses another source is not asserted |
| AM-31 | MG-100, MG-113 (round 1, F5) | where a rollback that stops midway lists its completed effects | in `changedResources`, in `completed <action> <path>` evidence lines and in the operation record. Not in `completedEffects` of the result: operation-core@v1 OPC-012 allows that field only with the outcome `partial`, and the frozen scenario asks for `refused` |

## Not shown from outside

- Round 1, finding 2 (a file or parent swapped between the last read and the removal of the rollback, and before a creation): a race inside one
  process with no seam at that point. No journey claims it; only a Go test that changes the tree between those two calls can show it.
- Round 1, F5 for an apply that stops with `changed_during_apply` after it activated files in the same run: from outside a change can only be made
  while the process is down, and the resume sees it before it activates anything.
- J-MG-29-MCP-AUTH and the reduced-start and MCP journeys have no negative control: the fake does not serve MCP.
