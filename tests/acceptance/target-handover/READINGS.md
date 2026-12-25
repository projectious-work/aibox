# Readings, contract defects and gaps

Written from the contract only (SDD-035), without a look at the implementation. Where the implementation reads a sentence differently, the contract has to
decide, not this suite.

## Readings

- **R-CLOCK** (journeys.md, second paragraph). The contract sets the clock to 2026-12-24T21:00:00Z and names no way to do it. The suite sets no clock and invents no
  switch. The handover of ainfra was completed at 2026-12-24T20:09:00Z and its policies allow 999999 hours (or one minute, or a signer that ended at 20:08), so every
  `[[case]]` has the same expected answer with the real clock from 20:11 of that day on, for more than a hundred years. The policies are therefore used unchanged. Before that
  time the cases are skipped. Everything about age uses forged handovers with times relative to the present.
- **R-SIGNER-TIME** (TH-027, "the time is within `notBefore` and `notAfter`"). This is either the present or `completedAt`. The two differ in security: with `completedAt`, whoever
  holds an expired key can date a handover back. The case `expired-signer` agrees with both. The suite requires that exactly one of two periods is accepted, one with only
  `completedAt` and one with only the present, and notes in the summary which. "Both included" is checked only with `completedAt`: the present cannot be hit to the second from outside.
- **R-DIGEST** (TH-007). The lines are `<hex>  <name>\n` with the bare names of `interfaces.json`, and the policy has the name `policy`, whatever its path. An absent envelope has no line.
- **R-DIGEST-REFUSED** (TH-007). Every refusal except `handover_invalid` must have `inputDigest`. For `handover_invalid` it is not clear whether aibox "has read" both; there it may be
  absent, and must be right where it can be computed and is given.
- **R-TEXT** (TH-006). "In the message" is applied to the whole answer, standard error included, because the events of `operator-interface@v6` OI-251 hold no content of a file either.
- **R-ABSENT** (TH-021, TH-040). A directory or policy path that names nothing, or a file as the directory, has no code of its own. `handover_invalid` and `invalid_input` are both
  accepted. "A missing directory" in TH-001 is read as a missing argument.
- **R-URI** (TH-026). The sentence does not name `uri` of `target.json`. A URI that contradicts the deployment or the run must be refused, with `handover_untrusted` or
  `handover_invalid`.
- **R-POLICY-TIME** (TH-022, TH-042). TH-022 speaks of a document of the handover. A time of the policy that does not exist cannot be compared as TH-042 requires, so it is read as
  `handover_invalid`.
- **R-SIGNERS**. The order of `signers` is not given and not checked. With more valid signers than `threshold` needs, any non-empty part of them is accepted.
- **R-CAPABILITIES** (TH-029, "no target offers a capability that the policy requires"). Each required capability needs some target; they need not be at the same target.
- **R-FUTURE** (TH-029). A time more than 5 minutes in the future is `handover_stale`, from the table of checks (age) and the meaning of AINFRA-E7012. "5 minutes and 1 second" is
  forged as 303 seconds and counts only if more than 300 are left when the command ends.
- **R-SINGLE-CAUSE**. Two refusals cannot have one cause: a policy inside the handover directory is also an additional file there (TH-021, TH-040), and a policy that expands to more
  than 20000 values also breaks its schema. Both causes have the same code; a product that lacks one of the two rules is not found.
- **R-SECRETS** (TH-025). Checked for the names and texts of targets. Two shapes contain spaces, which no field of a target allows (`-----BEGIN ... PRIVATE KEY-----`, `bearer ...`), so
  the schema refuses them first; they are left out.
- **R-FLAGS** (TH-001, "exactly the flags"). `--context local` is refused, although `operation.contexts` has `local`: `command` does not list the flag. A usage error is seen without
  `--format json`, as the diagnostic of `settings-and-logging@v2` OUT-007; with it, the envelope of OUT-006 has `invalid_input` and the word `usage_error` does not appear.
- **R-DOCS** (TH-008). The wording is not given, so the three statements are searched as groups of words within a sentence. One page below `docs-site` that names `target verify` must have
  all three. The journey names only the help and the human output; the requirement names the documentation too.
- **R-MCP** (TH-043). Names of tools and members of their input are searched. The operator context starts with a policy that does not exist (OI-032).

## Contract defects

1. No way to set the clock is named (R-CLOCK). Proposal: say that the cases hold for every later clock, or drop the sentence.
2. TH-027 does not say which time it means (R-SIGNER-TIME). This decides about trust and should be settled before the freeze.
3. TH-007 does not say which name the policy has in its line, whether the names carry the directory, what an absent envelope gives, or when "read" is reached (R-DIGEST).
4. The error table has `usage_error` nowhere, and J-TH-02 does not say that `--format json` changes its form (R-FLAGS).
5. The code of a path that names nothing is open; the result schema allows `invalid_input` without a stated trigger (R-ABSENT).
6. TH-026 does not name `uri` (R-URI), and TH-022 does not cover the times of the policy (R-POLICY-TIME).
7. The limit of 20000 values cannot be the only cause of a refusal (R-SINGLE-CAUSE), so no black-box test shows it.
8. `operator-interface@v6` OI-211 and OI-212 forbid a command that is not in `cli.commands`; until version 7 exists, `aibox target verify` contradicts a frozen contract. The overview says so.
9. Open, and not tested: whether a directory path that is itself a link is allowed; an envelope whose payload differs while the policy has no signers; a `threshold` above 1 in a policy
   without signers; a payload that is no valid Base64 although the schema accepts it; an unquoted YAML time in the policy; a byte order mark; whether text in `hosts` of `result.json`
   counts for TH-025; whether the project needs a `devcontainer.json`.

## Not covered

- J-TH-05: the lifecycle with a container engine or the fake engine, and an engine that only the operator policy names. The suites of the environment lifecycle and of the operator
  interface run them, with no handover on the machine; TH-009 needs these suites to pass unchanged. Here: `inspect`, `doctor` and `status` without an engine, before and after a verification.
- `--timeout` in effect, SIGINT, and the codes `operation_timeout`, `operation_cancelled` and `internal_error`. A pipe must be refused with `handover_invalid` within the limit of the harness.
- A file that changes during the verification. J-TH-04 shows with strace that each file is read once (TH-061), which leaves no second read to disagree.
- macOS. Without `strace`, the checks of system calls are skipped; unchanged files and the digest are still checked.
- The sentence "The documentation shall not claim support" for the features of "Not supported in this version".

## Integration loop, 2026-12-25

The suite was written from the contract at `519c23b6`. The first run against the product gave 368 of 370 checks.

| Check | Class | Result |
|---|---|---|
| J-TH-02 help, flags missing in the help, `--policy` named | implementation defect | The help lists exactly the flags of `command`. |
| J-TH-02 help, `--context` in the help | test defect | `operator-interface@v6` OI-212 lets every help open with examples of other commands. The check reads the flags from "Usage:" on. Corrected by the integration owner. |
| Defects 1 to 6 above | contract defect | Settled in the draft: the cases hold at every later time; TH-027 means the time of the verification; TH-007 names the lines; TH-021 and TH-040 give a path that names nothing `handover_invalid`; TH-026 names `uri`; TH-042 names impossible times. |

The checks still accept both readings where a reading above says so; the tests inside the package pin the settled one.
