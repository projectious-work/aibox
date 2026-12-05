# Readings of environment-lifecycle@v1 by the V1-08 tests track

Each entry names the requirement (or journey step), the reading and the reason. Where two parts of the
frozen spec disagree, the integration owner's decision applies: the requirement text wins over a fixture
or golden. A reading that a product track may dispute is marked DISPUTABLE.

## Decisions of the integration owner (fixture against requirement text)

| Requirement | Fixture | Decision applied in the tests |
|---|---|---|
| LC-075 and LC-332 | `fixtures/definitions/compose-parent-bind` has a duplicate `volumes:` key under `app` | Real Compose rejects duplicate keys, so `status`/`build` expect `unsupported_definition` (exit 4, no child call), not the golden's two entries and `not_authorized` (J-LC-29, `override_expected`). |
| LC-075 | `compose-host-hook` expects `hostHooks: []` | The hook must be listed in `declared.hostHooks` (J-LC-29). |
| LC-141 | `results/r03`, `r06`, `r08` `retainedData` | Which results list `image:` entries follows LC-141; `retainedData` is removed from golden comparisons (`scenarios.canon_golden`). |
| LC-145, LC-332 | `results/r29` unsorted `inputFiles`, empty `configuration` | The requirements win: `inputFiles` is compared sorted and `configuration` is not compared; J-LC-24 asserts the sorted order itself. |
| LC-075 | scenario s22 expects probe calls before a refusal | Definition-file refusals happen before any call: `expectCalls` of s22 is read as empty (`scenarios.compare_step`). |
| LC-332 | classification order in `definitions/expected.json` is inconsistent | Classification lists are compared sorted (service, then kind, then target). |
| LC-332, credential-transfer@v2 | `definitions/compose`: `compose.local.yaml` sets `POSTGRES_HOST_AUTH_METHOD`, which matches the `AUTH` name rule | `db/container_env:sensitive` is classified; `build` without `--yes` or a grant is `not_authorized` (exit 3, no child call); with `--yes` and the digest it succeeds. |
| LC-075 | `compose-workspace-bind` has the same duplicate `volumes:` key as `compose-parent-bind` | Refused with `unsupported_definition`. |
| LC-332 | `compose-merge-key`: `aibox-home-lc` is only a top-level volume and `app` does not mount it | The classification is empty; no `app/named_volume_mount` entry is expected. |
| LC-332 | Refused-always goldens (`compose-sensitive`, `-privileged`, `-host-network`, `-devices`, `-host-hook`) list only the refusing entry | The golden is compared as a subset of the full classification. |
| LC-332 | Status classification lists | Each distinct `<svc>/<kind>:<class>` string appears once; lists are compared as sets (`compose-env-secret` has one `container_env:sensitive`). |

## Readings of mine

1. **Placeholders.** `<ROOT>`, `<CONFIG>`, `<POLICY>`, `<DIGEST>`, `<RUNTIME>`, `<DEVCONTAINER>` in scenario files are replaced by the sandbox's canonical paths; the home volume of the golden is replaced by the volume computed for the sandbox root (LC-312(f)). Normalization of results (root to `/ROOT`, digest to zeros, `observedAt`) follows `results.normalization`.
2. **Digest source (J-LC-*).** The `inputDigest` a journey passes to `--expected-input-digest` is read from `aibox status` of the same sandbox (the digest is the product's to compute, LC-086). A product with no `status` fails every journey that needs a digest, with the reason.
3. **Crash points (J-LC-13, LC-109, LC-353).** Each crash point of `index.crashPoints` is realized as a kill of `aibox` triggered by a call of the fake: before the call, after the effect, or after the response. `after_validated` and `after_authorized` are indistinguishable from the outside (both are "before the first child call") and use the same trigger; `after_rm_confirmed_before_terminal` is racy (a delayed kill after the confirming `ps`) and is accepted when the record is already terminal. DISPUTABLE.
4. **Reconciled state.** A reconciled record becomes `failed` when it was `validated` or `authorized`, `partial` otherwise (J-LC-13). J-LC-07 and `partialMatrix` do not agree on `failed` versus `partial` in one row; the matrix is used.
5. **Replay (LC-106, LC-107).** `requestFingerprint` is recomputed as the SHA-256 of the canonical JSON of the normalized request (sorted keys, no white space, no `requestId`, defaults filled). The member set `schemaVersion, operation, projectRoot, configPath, expectedInputDigest, runtimeContext, frozenLockfile, noCache` is my reading of "normalized request"; a product that adds fields fails J-LC-12 step 2. DISPUTABLE.
6. **Lock file (LC-100 to LC-102).** The environment lock is `<state>/aibox/locks/<hex>.lock`; the hold in J-LC-11/13 takes an `flock` on that file and falls back to a held lock of the same name when the product derives the name differently (the name is `sha256(root NUL config NUL fingerprint)` as the spec states). A product that locks otherwise is reported as busy-test failure, not as an infrastructure error.
7. **Lock wait.** `AIBOX_EXECUTION__LOCK_WAIT_SECONDS` is set to shorten the default wait for `busy`; the name follows the settings-and-logging convention (`AIBOX_<SECTION>__<KEY>`).
8. **Cancellation (LC-181 to LC-183).** SIGTERM then SIGKILL after 5 s is only bounded (4 s to 17 s overall), not timed exactly, to tolerate CI noise.
9. **Compose project name.** Fixtures declare the project through a name derived at run time; the sandbox injects `name: lcproj` into `compose.yaml` of the scenarios s17 to s22 so the golden project name holds.
10. **Typed confirmation (LC-082).** The typed text is the first 12 characters of the container ID for a plain remove and the volume name for a purge; the prompt is recognized by a `:` on stderr. DISPUTABLE: the spec fixes the content of the summary but not the prompt's final character.
11. **Logging matrix (issue 530).** Each row of `requiredSinkMatrix` is driven by `AIBOX_LOGGING__LEVEL`, `AIBOX_LOGGING__REQUIRED` and `--log-file` pointing into a writable or non-writable directory. The file sink "absent" means no `--log-file`.
12. **Exit code of the unparseable call (J-LC-20 step 3).** Exit 2; an envelope, where written, is `invalid_request` without `target` and `inputDigest`.
13. **Offline subset of J-LC-26.** Step 4 (site build with the gate image) needs the image and is left to the integration owner's host phase. Pages are checked for level-2 headings with the anchors of `docs.sections`.
14. **Host harness flags.** Besides the flags of `hostHarness.flags` I added `--aibox PATH` (the binary under test), `--operator-is-human` (the evidence field `operatorIsHuman`, recorded only when a human passes it) and `--selftest-case` / `--emit-evidence` (selftest only).
15. **Selftest.** `--selftest` runs the harness machinery (proof-based cleanup with decoys and a swap, the recorder shim, the evidence writer) against a fake runtime; it never touches a real engine. The fake's `aibox` is recognized by `V108_FAKE_AIBOX=1`, which `clean_env` never forwards in a real run.
16. **By-aibox classification.** The recorder shim treats a call as made by `aibox` when `/proc/<ppid>/exe` is the aibox binary. Calls made by the Dev Container CLI (a node process) are recorded but are not "by aibox"; forbidden-call rules are applied to direct calls only.
17. **Evidence on failure.** `host-evidence.schema.json` fixes `aiboxForbiddenCalls`, `leftovers` and similar as constants 0, so a failing run cannot produce valid evidence: the harness writes no evidence file and prints the reasons (J-LC-25 step 5).
18. **Premises.** The host harness records P1 to P6 and P9 as observations of J-LC-30; P7 and P8 are recorded as `false`/`true` placeholders there because P7 comes from J-LC-31 and P8 needs the compose definition; the evidence `premises` array is filled by the integration owner from those observations. DISPUTABLE.
19. **Fingerprint of the host context.** `sha256("docker\n" + engineId + "\n")` with `engineId` from `docker info --format {{.ID}}`, as LC-046 states.
20. **Pinned host tools.** `host-tools.lock` holds Node and Docker Compose with the checksum `UNPINNED`; `run-host.sh` refuses to install an unpinned tool. I could not fetch the publishers' checksums offline and did not invent any.

## Not testable offline or as an ordinary user

- Policy file owned by another user (LC-072 variant): needs root.
- The 3600 s default timeout and `internal_error`: component tests; no input reaches them.
- The real 5 s SIGKILL timing: bounded only.
- `after_rm_confirmed_before_terminal`: racy.
- Host journeys J-LC-30 to J-LC-42 were written without access to a Docker engine and have run only through `--selftest` (J-LC-25) and syntax checks; the first real run may expose harness defects.
