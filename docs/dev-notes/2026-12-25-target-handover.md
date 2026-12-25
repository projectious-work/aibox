# Target handover of ainfra

Consumer side of phase 13 of ainfra. Contract: `docs/specs/target-handover/v1`,
a **draft** that the owner has not approved.

## 2026-12-25 Trace

| Requirement | Code | Test |
|---|---|---|
| TH-001, TH-002, TH-008, TH-043 | `cmd/aibox/targetcmd.go`, `internal/output/local.go` | `TestTargetVerifyGrammar` |
| TH-003 to TH-006 | `internal/usecase/verifytarget.go` | `TestTargetVerifyGivesTheDecisionOfEveryCase` |
| TH-007, TH-061 | `internal/handover/files.go` | `TestTargetVerifyChangesNothingAndBindsItsInput` |
| TH-020, TH-026 to TH-029 | `internal/handover/verify.go` | `TestEveryCaseOfAinfraGivesItsDecision`, `TestAForgedHandoverIsAcceptedOnlyWhenItIsRight`, `TestTheTimeLimitsAreExact` |
| TH-021 | `internal/handover/files.go` | `TestOnlyTheFilesOfAHandoverAreRead` |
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

## 2026-12-25 Open

- Approval and freeze of the specification, with `operation-core@v3` and
  `operator-interface@v7` for the new operation and command.
- Independent review and a separate acceptance suite (R-REVIEW, R-CYCLE).
- No handover of a real provider or of real servers was read.
