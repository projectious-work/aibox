# Target handover of ainfra

Consumer side of phase 13 of ainfra. Contract: `docs/specs/target-handover/v1`,
for roadmap phase V1-24. It is frozen with the merge of pull request 624.

## 2026-12-25 Trace

| Requirement | Code | Test |
|---|---|---|
| TH-001, TH-002, TH-008, TH-043 | `cmd/aibox/targetcmd.go`, `internal/output/local.go` | `TestTargetVerifyGrammar` |
| TH-003 to TH-006 | `internal/usecase/verifytarget.go` | `TestTargetVerifyGivesTheDecisionOfEveryCase` |
| TH-007, TH-061 | `internal/handover/files.go` | `TestTargetVerifyChangesNothingAndBindsItsInput` |
| TH-020, TH-026 to TH-029 | `internal/handover/verify.go` | `TestEveryCaseOfAinfraGivesItsDecision`, `TestAForgedHandoverIsAcceptedOnlyWhenItIsRight`, `TestTheTimeLimitsAreExact` |
| TH-021 | `internal/handover/files.go` | `TestOnlyTheFilesOfAHandoverAreRead`, `TestAPipeIsNoHandoverDirectory` |
| TH-022, TH-023 | `internal/handover/document.go` | `TestDocumentsAreReadStrictly`, `TestInvalidResultsAreRefusedEvenWhenSigned` |
| TH-024, TH-025 | `internal/handover/references.go` | `TestInvalidResultsAreRefusedEvenWhenSigned`, `TestSecretShapedTargetsAreRefusedWithoutAnEcho` |
| TH-040 | `internal/handover/files.go` | `TestThePolicyFileMustBeControlledByItsUser` |
| TH-041, TH-042 | `internal/handover/policy.go` | `TestInvalidPoliciesAreRefused` |
| TH-009 | no other operation imports `internal/handover` | the existing suites |
| TH-060 | the package starts no process and has no network code | `TestTargetVerifyChangesNothingAndBindsItsInput` for the files; the rest by reading |

## 2026-12-25 Decisions

- The published schemas of ainfra are embedded unchanged and decide about the
  form. Go cannot compile one pattern of `deployment-provenance` (it looks
  ahead), so `validInputPath` applies that rule.
- The implementation is written from the specification. The tests forge
  handovers with correct digests and signatures, so that each refusal has one
  cause.

## 2026-12-25 Questions to ainfra

For the next version of its specification:

- The shapes of "secret-shaped text" (`THO-013`) are only in its source code. A
  consumer cannot apply `THO-052` in the same way. aibox uses its own list.
- The specification does not say which check refuses a `uri` that contradicts
  the other members of `target.json`, or a statement that names a stage twice.
  ainfra gives `AINFRA-E7010` for both. aibox gives the code of `AINFRA-E7011`
  for the first and does not refuse the second.
- The look-ahead in the pattern of `inputs[].path` excludes validators that
  use RE2.

## 2026-12-25 Check against ainfra

ainfra `v1.x-dev` at `3080f7e` exported signed handovers in its test
`TestSignedExport` (keys from the environment and from the simulated OpenBao;
simulated OpenTofu). The built aibox accepted each with the right policy and
refused each with the key of somebody else as `handover_untrusted`. This was
run by hand and is not part of a test suite.

## 2026-12-25 Independent review and acceptance suite

Both were done by fresh agent sessions without the reasoning of the author
(R-REVIEW, SDD-035). Model of both: Claude Opus 5.6 (`claude-opus-5-6`).
`standards.toml` names `claude-opus-5-5` for reviews; this session could not
select it. The suite was written from the contract at `519c23b6`, the review
covers `586014d2`. The implementation existed before the contract was
approved, so the order of the cycle (freeze, then both tracks) was not kept.

The review found no way to get a forged, altered or stale handover accepted.

| Finding | Result |
|---|---|
| M1 Rules for targets were not applied to `target.json` before the comparison | fixed, `TestTheTargetsOfBothFilesAreChecked` |
| M2 Rules without a test that notices their loss | tests in `rules_test.go` and exact facts in `targetcmd_test.go`. Of 20 repeated mutants, 19 are found; the last one (provider name not searched) changes nothing, because the same name is searched at the credential. |
| M3 Contract not test-ready | draft clarified: TH-001, TH-007, TH-021, TH-024 to TH-027, TH-040, TH-042, `journeys.md` |
| M4 `task-runner-production-east` was refused as an API key | TH-025 and code: `sk-` counts only at the start of a word. The human output still shows such a name as redacted, because the redaction of `settings-and-logging@v2` is frozen; `--format json` is right. |
| L1 A pipe as the directory blocked until the time limit | fixed |
| L2, L4 Documentation of `unsigned: allow`, the SSH user in the human output | fixed |
| L3 Port `22.0` and Base64 without padding are valid in the schema and refused | open, fails closed |
| Contract review, rounds 1 and 2 | both for the three versions together. Code followed: run ID and deployment name are searched for secrets, a refusal has the event `operation.refused`. |
| L6 A 16 MiB file can take about 690 MiB of memory | open |

The acceptance suite is `tests/acceptance/target-handover`; its `READINGS.md`
has the classes of the failures.

## 2026-12-25 Open

- Phase V1-24 is not `done` in `roadmap.yaml`: evidence under `evidence/v1/` and
  the documentation build of the merged state are missing.
- Not covered by the suite: the environment lifecycle with an engine (part of
  J-TH-05), interruption, macOS.
- No handover of a real provider or of real servers was read.
- `ainfra@v2` asks for more in its phase 13: an environment result of aibox next
  to the ainfra result, and use of an independently configured existing target.
  aibox reports only a verification, and `environment-lifecycle@v5` LC-047 refuses
  every endpoint that is not `unix://`. The overview of `target-handover@v1`
  says "any existing engine"; read it with that limit.

## 2026-12-31 Phase V1-24 done

`scripts/verify-v1-24.sh` is the offline gate of the phase. It passed at
`f7ca209f` on linux/amd64 with Go 1.27.5. As an ordinary user the suite skips
the two checks that need root; a separate run as root with the same executable
passed all 370. Both results are in `evidence/v1/V1-24-f7ca209f/`. The other
points of the entry "Open" above still hold.
