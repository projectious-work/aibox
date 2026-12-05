# environment-lifecycle@v2: changes from v1

Version 2 corrects the contract defects that the V1-08 implementation, its
integration runs 1 to 5 and the independent verification found in
`environment-lifecycle@v1` (frozen). Owner decision of 2026-12-06:
"environment-lifecycle@v2 now". Sources: the triage of integration runs 1, 2
and 5 (decisions D1 to D14), verification round 1 (S-B1, P-B1, S-N1, S-N3,
S-N4, P-N2, P-N3), the implementation readings of the V1-08 dev note and the
readings of the V1-08 test track. This version supersedes v1 in full: it is a
complete copy, not a delta, and its status is `frozen` (2026-12-06, after two
independent review rounds by sage and the integration owner's check of the
round-2 fixes; `FREEZE.sha256` lists every file). Requirement and journey IDs are stable; no ID is added,
retired or reused. Wire constants are unchanged (`aibox.operation-result/v1`,
`aibox.operation-record/v1`, `aibox.lifecycle-host-evidence/v1`,
`aibox.input-manifest/v1`); the `spec` member of host evidence names
`environment-lifecycle@v2`. The `$id` of every schema and the catalog version
name v2. Where a requirement and a fixture disagreed, the requirement text won
(`interfaces.json` `precedence`), and the fixture or golden was corrected.

## Changes

| EL | Change (decision) | Requirements | Journeys | Files |
|---|---|---|---|---|
| EL-1 | **`inputDigest` and the policy (D1).** The policy digest inside `inputDigest` is the SHA-256 of the RFC 8785 (JCS) serialization of the policy document without its top-level `grants` member (`policy.bindingDigest`). Exact rules (review round 1, B1): the members of the schema-valid document under the schema's names, strings escaped per RFC 8785 3.2.2.2 (U+2028 raw), absent optional members absent; a policy with invalid UTF-8, an escaped lone surrogate (not I-JSON), a duplicate member name or a member name that is not exactly a schema name (case variant, Unicode fold) is refused `not_authorized` as invalid (LC-080; cases in `fixtures/policy/invalid.json`). Test vector: `fixtures/policy/binding-digest.vector.json` (a path with U+2028, U+0001 and a tab, its JCS bytes and digest, checked against `JSON.stringify` over sorted members). The product's `Policy.InputBinding` (Go encoder, case-insensitive decoding) must be brought to this. v1 bound the digest of the file bytes, so a grant, which is a member of the file and must name `inputDigest` (LC-084), could never match. Every other policy member, an `endpointFingerprint` included, still changes `inputDigest`. The record's `policyDigest` stays the file digest (LC-083, LC-086). | LC-070, LC-080, LC-083, LC-084, LC-086 | J-LC-10 (step 4) | `requirements.md`, `interfaces.json` (`inputSet.binds`, `policy.bindingDigest`, `baseline.relation`), `journeys.md`, `fixtures/policy/binding-digest.vector.json` (new) |
| EL-2 | **Fixtures, goldens and scenarios corrected where the requirement won.** (a) `compose-parent-bind` and `compose-workspace-bind` repeated the `volumes:` key of `app` (invalid Compose); each is one list now, and the goldens stand. (b) the `compose-host-hook` row of `expected.json` lists `hostHooks: ["initializeCommand"]` (LC-075) and the complete classification (the fixture itself is unchanged). (c) `retainedData` of stop and rebuild (`r06`, `r17`) and of the no-change stop (`r07`) list `image:<id>` (LC-141); `r03` (start, LC-132) and `r08` already comply. (d) `r29`: `configuration` holds the entry `devcontainer.config` (LC-145), `inputFiles` in LC-332 order (configuration first), classification with the `db/container_env:sensitive` entry, `evidence` `[]`. (e) `s22` expects no call before the definition refusal and `r38` has `evidence` `[]` and keeps `inputDigest` (EL-5). (f) Fixture `compose`: the override sets `POSTGRES_HOST_AUTH_METHOD`, which matches the `auth` rule, so `compose` needs approval; the golden is corrected (`not_authorized` without flags, accepted with `--yes --expected-input-digest`), the explicit sensitive case stays `compose-env-secret`, and `s19` carries the flags. (g) `compose-merge-key` has an empty classification (the top-level volume is not a mount). (h) Classification order is service, kind, target (entries without a service first) and each distinct string once; the refused-always goldens list the complete classification (no longer a subset); `credential-file-bind` is reordered. (i) `s02` and `s10` end with the `image ls` that proves no image appeared after the failed build (D2; LC-015, LC-161). (j) `s15` `purge-again` adds the under-lock discovery `ps` and no `volume inspect` (D3; LC-103, LC-313). (k) `partialMatrix` `rm-exit1-intact` states that C1 is already stopped; J-LC-07 step 6 follows, and with a running C1 the stop is confirmed and the outcome is `partial` (LC-161). (l) `r18`: `inputFiles` lists `.devcontainer/.gitignore` and `evidence` is `[]` (reads take no lock, LC-088). (m) D6: a stop that exits non-zero with the container gone is `partial` `child_failed` and the stop stays unknown (LC-104). (n) D7: `start_environment` decides on the discovery under the lock (LC-133, J-LC-11 step 2); J-LC-13 step 4 stays `identity_changed` and LC-139 answers `no_change` only where the label discovery finds no other container. (o) D8: the absent container of `r09` and `r26` carries `imageId` and `names` of the proving record (LC-139). (p) LC-015, LC-161: a failure after a confirmed effect of the same operation is `partial`. | LC-015, LC-070, LC-075, LC-088, LC-103, LC-104, LC-133, LC-139, LC-141, LC-145, LC-161, LC-313, LC-335 | J-LC-03, J-LC-04, J-LC-07, J-LC-11, J-LC-13, J-LC-16, J-LC-21, J-LC-24, J-LC-27, J-LC-28, J-LC-29 | `requirements.md`, `journeys.md`, `fixtures/definitions/expected.json`, `fixtures/definitions/compose*/` (`compose-parent-bind`, `compose-workspace-bind`, `compose`), `fixtures/results/r06, r07, r17, r18, r29, r38`, `fixtures/scenarios/s02, s10, s15, s19, s22`, `fixtures/INDEX.json` |
| EL-3 | **LC-332 input-set order, `.gitignore` and the build context (D4).** Compose order is: the native files of LC-070 (configuration, lockfile, `devcontainer.json` build inputs), the `dockerComposeFile` files, `extends.file`, the `.env` of the first Compose file's directory, then the `.env` of the root (v1's `compose.inputSet.order` listed the root first, against LC-332; LC-332 wins), `env_file` files, then per service with `build` the Dockerfile and the context files in path order; each file once at its first position. Files whose names begin with a dot (such as `.gitignore`) count as context files. A native definition is hashed sorted by path; a Compose definition keeps the order (v1 said `HashInputManifest` and sorted, which contradicted J-LC-29 step 4). | LC-070, LC-332 | J-LC-24, J-LC-29 | `requirements.md`, `interfaces.json` (`inputSet.files`, `compose.inputSet`), `fixtures/results/r18, r29` |
| EL-4 | **Orphan between two discoveries (D11).** A container of a service the Compose input set does not declare is an orphan (LC-337); its appearance between the two discoveries is not `identity_changed`; only a change of the member set (a member disappears, a new container of a declared service appears) is. J-LC-28 step 8 no longer says "a third service container". | LC-337, LC-346 | J-LC-28 (step 8) | `requirements.md`, `journeys.md` |
| EL-5 | **Definition refusals (D5).** The input digest is computed from files before the first probe and before every refusal of the definition; the refusals of the definition come before the stale-digest check, which is `input_changed` before any probe call (as the product orders them, review round 1 B2); a definition refusal makes no child call, saves no record, has `evidence` `[]` and carries `inputDigest` (for a Compose parse refusal, the digest of the input set known without the analysis); `approval.order` lists the steps. | LC-071, LC-103, LC-149 | J-LC-04, J-LC-28 | `requirements.md`, `interfaces.json` (`approval.order`), `fixtures/results/r38`, `fixtures/scenarios/s22` |
| EL-6 | **Replay position.** The replay lookup of `build_environment` and `start_environment` comes after the digest binding and before the first probe call and before the approval step; the replay of a request with a `resourceId` follows the probe, the observation and the authorization. `approval.replayDisclosure` records that this discloses nothing that `inspect_operation` (LC-088) does not return without a grant, applies no effect and takes no lock. | LC-107 | J-LC-12 (step 3) | `requirements.md`, `interfaces.json` (`approval.order`, `approval.replayDisclosure`), `journeys.md` |
| EL-7 | **Configuration selection.** Only `.devcontainer/devcontainer.json` is selectable in this version; the fallback `.devcontainer.json` of v1 is removed (the product never accepted it) and any other path is `invalid_input`. | LC-007 | J-LC-09, J-LC-22 | `requirements.md`, `interfaces.json` (`inputSet.files`) |
| EL-8 | **Compose classification through merged top-level definitions (P-B1, S-N1, P-N3).** The top-level `volumes`, `secrets` and `configs` of every Compose file (and the `extends.file` of the declaring service only, F-N1) are merged by name before classification, the stricter definition wins (needs approval over warn-only over ordinary; `file` over `environment` over other definitions, B4), and a service is classified through the merged definition, not through its declaring file (v1 let a bind of `/` through with no approval when the definition sat in another file). A reference that the merged set does not resolve is `unsupported_definition`. A volume with `external: true`, a `name:` member, `driver_opts` or a driver other than `local`, and a volume source of the shape `aibox-home-` plus 52 characters of `[0-9a-v]` that is not the environment's own computed home volume (every place a definition can name a volume, `inputSet.foreignHome`: native `mounts`, `runArgs` `-v`/`--volume`/`--mount`, `workspaceMount` with kind `named_volume_mount`, and Compose), is `sensitive` (B3, R2-B1; owner decision, may be vetoed). A `driver_opts` bind of `/` needs approval and is not refused, while a native bind of `/` is refused: deliberate (F-N2); a secret or config with `file` is `bind_mount:sensitive`, with `environment` `container_env:sensitive`. `status` of a definition refused under LC-334 answers `refused` `unsupported_definition`: the `expected.json` status rows of the nine such definitions (including the two `*-unresolved`) now say so (F-N3). Thirteen new fixtures with rows in `expected.json` (the native `foreign-home-runargs-volume`, `foreign-home-runargs-mount` and `foreign-home-workspace-mount` came with round 2): `compose-volume-merged`, `-stricter`, `-external`, `-name`, `-foreign-home`, `-unresolved`, `compose-secret-merged`, `-stricter`, `-unresolved` and the native `foreign-home-volume`. | LC-334, LC-335 | J-LC-29 | `requirements.md`, `interfaces.json` (`compose.classification.topLevel`, `.map`, `.order`, `compose.uninspectable`), `journeys.md`, `fixtures/definitions/` (ten new Compose directories and `foreign-home-volume`), `expected.json`, `fixtures/INDEX.json` |
| EL-9 | **Scenario `s17` (D13).** The members carried the native home volume and only `bridge`, so `r30` and `r31` (`network:lcproj_default`, `volume:lcproj_aibox-home-lc`, `volume:lcproj_dbdata`) could not be derived: `retainedData` is built from inspection (LC-344). C1 mounts `lcproj_aibox-home-lc`, C2 mounts `lcproj_dbdata`, both are on `lcproj_default`. | LC-141, LC-344 | J-LC-28 | `fixtures/scenarios/s17-compose-two-services.json` |
| EL-10 | **`retainedData` of no-change stop (D14).** `r07` lists `image:<id>`; the other goldens were checked: `r04`, `r05` (start, LC-132: volumes and bind sources), `r09`, `r26` (container absent, nothing removed) and `r25`, `r23`, `r30`, `r31` comply. | LC-141 | J-LC-06 | `fixtures/results/r07-stop-no-change.json` |
| EL-11 | **LC-357 "differs" (D12).** The `--project` text, joined to the working directory where relative and with only `.` elements removed, is compared with the canonical root: `--project .` adds no evidence, `./sub/..` adds `source-path:./sub/..`; for `--config` the text is compared as given with the canonical configuration path (F-N6). | LC-357 | J-LC-09 (step 8) | `requirements.md` |

## Reads and evidence (S-N4)

LC-088 now says that a read (`status`, `operation status`)
takes no lock and saves no record, so its `evidence` is `[]` (`results.evidence` already said "for every request that took the lock" and is unchanged); `r18` and `r29`
named an `operation-record:` that cannot exist (EL-2 d, l).

## Not changed on purpose

Product defects that the sources list (P1 to P15) need no specification
change: their requirements stand (LC-049, LC-080, LC-071, LC-357, LC-133,
LC-202, LC-208, LC-350, LC-160, LC-147, LC-182).

## Deferred (not in v2)

- **S-N3 (second half).** Whether request IDs are scoped per requester. EL-6 records the disclosure and keeps the v1 behaviour. Reason: it changes the replay key of `operation-record`, a schema change beyond a corrective version.
- **Normalized-request member set of LC-106** (`schemaVersion, operation, projectRoot, configPath, expectedInputDigest, runtimeContext, frozenLockfile, noCache`, test reading 5, disputable). Reason: not listed for v2 by the sources; the product and the tests agree.
- **P-N1 (symlinked policy parents), P-N4, P-N5, P-N6** are product or dev-note items.
- **`baseline.frozen` names `harness-state@v1`** on purpose: harness-state@v2 supersedes it without changing the identities, `binaryPath` values and the alias that `attach --harness` uses; the relation text says so (F-N7).
- **Test-track items** (T1 to T27) and the placeholders `<C2>` and `<NAME>` of the matrix are harness matters.

## Review round 1 (2026-12-06)

The independent review (`el-v2-spec-r1.md`) found B1 to B4 and F-N1 to F-N7; all
are applied as the integration owner decided: B1 (exact JCS binding and the
vector, EL-1), B2 (definition refusals before the stale-digest check, EL-5), B3
(`name:` and foreign home volumes sensitive, EL-8, S-N2 no longer deferred),
B4 (order of definitions for one name, `compose-secret-stricter`, EL-8), F-N1
(extends scope), F-N2 (deliberate), F-N3 (status of refused definitions), F-N4
(this file), F-N5 (LC-083 says `policyDigest`), F-N6 (`--config` "differs"), F-N7
(J-LC-29 names, `baseline.frozen` kept on purpose). Product follow-ups from the
review: P-N7 (policy decoding that is case-insensitive and last-wins) and the
JCS serializer in `Policy.InputBinding`. The test track must drop the
deviations that v2 now carries when it moves to v2.

## Review round 2 (2026-12-06)

R2-B1: the foreign-home-volume rule is definition-wide (`inputSet.foreignHome`,
LC-073): `mounts`, `runArgs` `-v`/`--volume`/`--mount` and `workspaceMount` (kind
`named_volume_mount`; credential-transfer@v2 allows `workspace_mount` only with path sources), with one fixture per form. R2-B2: an escaped lone surrogate
makes a policy invalid (LC-080, `invalid.json`). P-R2-1: LC-080 refuses any member
name that is not exactly a schema name (`PRINCIPAL`, `ſchemaVersion` cases in
`invalid.json`). Wording: J-LC-04 step 1 names the foreign-home fixtures and its
evidence counts are 12 definitions and 11 refused before a child (invalid
policies: 20); `approval.order` lists the two `dependency_missing` checks.
Product follow-ups: `foreignHomeVolume` on every source, member-name strictness
and the lone-surrogate refusal in the policy loader, and P-R2-2 (reclassify the
real entry, with its real target, instead of adding a synthesized one).
