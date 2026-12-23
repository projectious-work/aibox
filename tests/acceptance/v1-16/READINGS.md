# Readings of the V1-16 acceptance suite

Written from `docs/specs/doctor/v2`, `docs/specs/guidance/v2` and `docs/specs/operator-interface/v4` alone (requirements, interfaces, journeys, schemas, fixtures, and the
reference models and checkers in `scripts/spec`). The implementation of the phase was not read. Where the text leaves room the suite makes one reading and
names it here; where a requirement and a fixture or journey disagree the requirement wins. A SPEC DEFECT is for the owner of the spec to close.

Run: `tests/acceptance/v1-16/run.sh --aibox BIN --aibox-seams BIN_DRTEST --repo ROOT --evidence DIR [--journey ID ...] [--jobs N] [--uv UV] [--node NODE] [--go GO] [--strace STRACE]`.
`--aibox-seams` is the build with tag `drtest` (the doctor test seams); `--aibox` is the release build (it must refuse every `AIBOX_TEST_` name). A journey whose
input is missing fails with "missing input" (never a pass). Journeys that need tools of the gate image (hugo, go) fail in the developer image for that reason only.

## Spec defects (of doctor@v1 and guidance@v1; corrected by doctor@v2 and guidance@v2, see the second round below)

- **DR-S1 (J-DR-11 / c25 against DR-023).** `journeys.md` says the unchanged reference of c25 is "passed"; the golden of c25 holds one finding per *failing* subject (3 findings of
  `feature.lock-current`) and none for the unchanged reference. The suite follows the golden and checks that the fake registry saw the manifest request of the unchanged reference.
- **DR-S2 (c23).** The golden prints the path `~/.config/example/c` for the credential source whose state is `unknown`, but an `unknown` source is a `variable_reference`
  that a product cannot resolve to a path. The suite realises it with `${localEnv:...}` and compares code, status and reason only.
- **DR-S3 (c15, c16).** The harness findings of the cases come from `harnessFindings` inputs that the case file does not name, so a black-box run cannot produce them.
  `harness.*` is compared by shape only; the mirror property (a doctor `harness.*` finding is failed exactly where `aibox inspect` reports it) is checked in J-DR-15.
- **DR-S4 (drift).** The contract does not say which label or record carries the input digest of a built environment, so `environment.drift` cannot be set up offline.
  It is compared by shape in the operator cases and proved by the host journey J-DR-32.
- **DR-S5 (c11/c12/refresh-pending).** The file form of the terminal-workspace generation directory is not stated, so `workspace.refresh-pending` is compared by shape only.
- **DR-S6.** `docs/specs/doctor/v2/SPEC.toml` still carries a header comment "Draft ... Not frozen" although the spec is frozen (cosmetic).
- **GD-S1.** `guidance/v1/fixtures/evidence/host-evidence.example.json` shows `guideCount` 16 where J-GD-32 expects the 14 guides of the catalog.
- **GD-S2.** The front-matter member `examples` (GD-024: "the exit code of its front-matter `examples` entry") has no stated form. The suite accepts a list of `{command, exit}`
  or a map command to exit, and defaults to 0.
- **GD-S3.** The guide lint is not exposed by any command of the product, and the generator (`internal/knowledge/cmd/storegen`, flags `--source --root --out --check --product-version`)
  is not named by the contract. The suite uses `guidance_reference.lint` as the oracle on the real pages and builds storegen with `--go`.
- **GD-S4.** The URL pattern of the upstream archive that the host journey J-GD-30 must fetch is not stated; the script reads the first `releases/download` URL of the exemplar `install.sh`
  and substitutes `${version}`/`${arch}`; otherwise the journey names a gap. `--archive-dir` replaces the network (rehearsal only).
- **OI-S1.** The `--runtime-context` name for a real Docker engine is not stated (`fake` in the fixtures); the host script takes `--runtime-context NAME` (default `default`).
- **OI-S2.** `journeys.md` J-OI-02 says the local registry "lists `inspect_operation` and `refresh_workspace`" and `registry.absent` no longer holds `refresh_workspace`; the suite
  compares tool names with `fixtures/registry/<context>.json` (which also lists `check_workspace`).

## Readings

- **DR-R1.** The repository checkers need `uv` with jsonschema 4.23.0. Without `--uv` that part of J-DR-01/J-GD-01 is skipped (recorded, never passed). The checkers report problems
  about `origin/lts/v0` where the checkout has no such history; when those are the only problems the check is skipped with that reason.
- **DR-R2.** Timing. The contract says the local run takes at most 500 ms and the FIFO case under 1 s. The suite judges at 5 s and 15 s and records the real durations in the evidence
  (`notes`), so machine load decides nothing. Waiting checks poll up to a generous limit. Only processes and files of the journey itself are counted.
- **DR-R3.** `strace` is not in the developer image. Read-only is proved by a whole-tree snapshot (relative path, type, mode, size, mtime_ns, sha256; FIFOs and specials are never opened)
  of project, home and state before and after, twice per case, plus the child-argv log of the fake engine, and a canary scan. A file-access recorder is used when `--strace` is given (host script).
- **DR-R5.** `unreadable` needs a non-root user: when the suite runs as root the product runs as uid 65534 through `setpriv`.
- **DR-R6.** The grammar says `--policy`/`--runtime-context` are usage errors with `--context local` (exit 2). An operator run without `--policy` is accepted with exit 2 or 3.
  A duplicated `--check` is exit 2 with `usage_error` or `invalid_input`.
- **DR-R7.** The human projection closes with the exit class: the last lines contain the word exit and the number. A not-authorized `--online` run says that `--online` is meant for the operator context.
- **DR-R8.** The architecture rule of J-DR-08 is read as: only packages whose import path contains `mcp` import the MCP SDK, and no such package imports the CLI adapter. Needs `--go`.
- **DR-R9.** A drifted registry table is proved by the golden comparison of the page; rebuilding an altered copy of the site (a second full hugo build) is not done.
- **DR-R10.** The registry references that a case names but the fixture project does not hold are added to the definition and lock file of the box; the other feature checks are then compared by shape.
- **DR-R11.** More than 64 Feature references: the check that hit the bound is `unavailable` with reason `probe_failed` (DR-053), and the result stays within 765 findings.
- **DR-R12.** J-DR-14 uses a canary in the environment, in project files, in symlink targets outside the project, in credential sources and in FIFOs; no output, log or finding may hold it, and a
  symlink out of the project must not be followed.
- **GD-R1.** Retrieval: the 22 queries are ranked with `guidance_reference.rank` over the index the product serves (resource `aibox://guides/v1/index`).
- **GD-R2.** The literal recipe test applies R1 to R5 with the reference recipe to `fixtures/adapt/source` (byte equal to `adapted`), checks the normal form on the live exemplar with the version 99.0.0,
  checks that omitting R1 to R4 changes the result, and checks the step markers `(R1)` to `(R8)` and the required tokens in the guide. The install proof is
  `check-guidance-fixtures.py emit-live` plus `check-adaptation-install.mjs` (needs uv and node). The doctor part runs on the real binary with variants built from `recipe.golden.json`.
- **GD-R3.** Guide pages are checked for their six sections, size, steps, `taskFacts` (files, validate commands, actor, activation, doctor codes) and the lint reasons with the reference lint.
- **GD-R4.** The topic outside its product-version range needs a variant build; skipped here, proved by the Go store tests and the V1-09 suite re-pointed to v4.
- **GD-R5.** The drift cases of the generator (a changed body, digest, link, section, template, with and without regeneration) and the hostile samples need the generator and a copy of the checkout;
  proved by the V1-09 suite re-pointed to v4 and by the Go store tests. J-GD-05 here checks determinism (two runs byte-equal), that the committed store is current, the index digests and the tables.
- **GD-R6.** J-GD-31 checks that the guide `adapt-feature` holds a sentence about `dependsOn` with a local `./` key whose polarity equals the recorded result.
- **OI-R2.** V1-20 implements `operator-interface@v5` and `guidance@v3`, so the suite reads those two contracts, expects 15 guides and no longer treats `migration` as reserved. The registry goldens of v5 do not list the resource of the guide `migration` although `store.shipped` of v5 holds it; J-OI-02 expects the golden resources plus that one.
- **OI-R3.** V1-21 implements `operator-interface@v6`, whose `store.shipped.schemas` names files of version 6 (and of `environment-lifecycle/v3` for the operator policy). The suite read version 5 and
  compared the shipped schemas with superseded files (J-OI-07, J-OI-27). It now reads version 6, and `environment-lifecycle@v5` for the policy fixture. The self-test mutations of
  `unit/selftest.py` that changed files of version 4, which no journey read any more, change those of version 6. OI-R2 holds for v6 too: its registry goldens are those of v5. Older entries keep the version they were written for.
- **DR-R21.** (J-DR-05) Since `environment-lifecycle@v5` LC-011 aibox starts the interpreter of a launcher script with the script as its first argument. The strace reader took only a process that executes a
  file below the folder of the fakes for a fake, and judged the call log of the fake launcher as a write of the product. It now also knows the interpreter whose script lies there; every other process is judged as before.
- **OI-R1.** The journeys of operator-interface@v4 that V1-16 changed are checked here in the part that this phase changed (registries incl. `check_workspace`/`check_environment`, the store set of
  14 guides, 4 templates and 7 schemas, the `processkit` section exemption, grammar cases g03 and g35 to g37, resource errors, redaction of doctor, schemas). The parts that need the
  fake engine, the lifecycle policy, the `tw:` scenarios or the V1-09 test seams (name collision, oversize `get_guide`, panicking `get_template`, fixture store) are recorded as skipped checks
  and are proved by `tests/acceptance/v1-09` and `tests/acceptance/v1-11` re-pointed to operator-interface@v4 ("no journey is new").


## Integration of V1-16 (first run against the implementation)

The suite and the implementation were written independently from the frozen specifications. The first run in the gate image (production build and `drtest` build) passed 22 of 41 journeys;
the triage by the integration owner is in `reviews/v116-int1-triage.md`. Corrections of the suite (class b, each names the requirement that decides it) and the defects of the specifications
that the suite keeps visible as failing checks (class c):

Corrections of the suite
- **IN-1 (layout, J-OI-07, J-OI-27, stand-in).** `operator-interface@v4 interfaces.json` `store.shipped.schemas` names its files with the layout of its freeze (the prefix `spec` and a slash before the slug of the specification); the checkout has the prefix `docs/specs`. `contract.frozen_path` maps the frozen name. A frozen file is not edited (see proposal OI-S4).
- **IN-2 (generation, c02, J-DR-04).** The file form of the generation that DR-077 needs is stated by terminal-workspace@v2 TW-010 and TW-011 (`$XDG_CONFIG_HOME/aibox/generated/<12 hex>/manifest.json`, selected by the link `generated/current`); the suite realizes `generationCurrent` that way and no longer relaxes `workspace.refresh-pending` (DR-S5 is reduced to: the probe list of doctor@v2 does not name that file).
- **IN-3 (registry fake, c24, c25).** A registry that is asked for a manifest by digest answers with that digest. The fake answered the `integrity` member of the lock entry, which differs from the digest of the reference in the fixture lock of `projects/ok`, so the digest-pinned Feature `hugo` appeared changed. The golden (hugo is not a finding of c24 and c25) decides.
- **IN-4 (order of findings with an unrealizable subject, c23).** DR-023 and `findings.order` put a finding by code, then path. The `unknown` credential source has a path that the suite cannot realize (DR-S2), so such findings are compared apart by code, status and reason, and the others in order.
- **IN-5 (J-DR-07).** The event `doctor.finished` has the field `findings` (operator-interface@v4 `logging.events`); the check for findings on standard error removes the count and looks for finding text. YAML keys may be quoted. The unwritable sink lies inside `logging.fileSink.permittedRoot` (LOG-014; a path outside it is `path_escape`, not a degraded sink).
- **IN-6 (J-DR-08, J-DR-16).** MCP `isError` is optional and absent means false. Only packages outside `tests/` count as adapters that import the MCP SDK (DR-005).
- **IN-7 (J-DR-10 duplicate_key).** The two values of the duplicated key are valid (`nord`, `dracula`); otherwise `failureOrder` (document order) reports the first, invalid value before the duplicate.
- **IN-8 (J-DR-17).** A section of a page is a heading with an explicit anchor `{#id}` or the slug of its text.
- **IN-9 (J-GD-03, J-GD-07, link_broken).** GD-025: a relative link is broken where it does not resolve; the oracle `guidance_reference.lint` takes the set of resolvable targets, which the suite now builds from the documentation tree (it held only the sibling pages).
- **IN-10 (J-GD-05).** `resources.md` names a guide by id or by its resource URI.
- **IN-11 (J-GD-07 operations).** The envelope of `read_logs` is validated with the schema of operator-interface@v4 (its description: it supersedes the closed payload of operation-core@v1).
- **IN-12 (J-GD-21).** The live exemplar adapted to 99.0.0 lists that version; the project selects it for the copy.

## Integration of V1-16, second round (doctor@v2 and guidance@v2)

doctor@v2 and guidance@v2 (frozen 2026-12-20, decisions of the integration owner under the delegated approval) correct the specification defects D-1, D-2, DR-S1 to DR-S9 and D-3, GD-S1 to GD-S5. The suite follows version 2 and no longer keeps those checks failing.

- **IN-13 (J-OI-05, OI-S3, class b).** OI-053 gives `_meta` `productVersion`, `storeVersion` and `sourceDigest` to a guide resource and OI-067 gives the same members to a schema resource; no requirement gives `sourceDigest` to the product resource. The check "the product resource carries `_meta.sourceDigest`" asked for more than OI-053 and OI-067 say; it is removed, and the product resource is checked for `productVersion` and `storeVersion`. Every check of a guide or a schema resource stays.
- **IN-14 (DR-S2, c23).** An `unknown` credential source is realized with the mount source as written (`${localEnv:AIBOX_DR_UNSET}/.config/example/c`) and compared with its path, as doctor@v2 `credentialSources` says. The relaxation of `credential.source/unknown` is gone.
- **IN-15 (DR-S4, c23).** `environment.drift` is realized as doctor@v2 `testSeams.realize.operator.drift` says: a succeeded `start_environment` record of this environment with another `inputDigest` whose confirmed `up` effect names the container of the fake discover. The relaxation of `environment.drift` is gone.
- **IN-16 (DR-S8, c23).** The seeded interrupted record has the state `executing` (a non-terminal state of `operation-record.schema.json`).
- **IN-17 (DR-S9, J-DR-10).** A rejected invocation layer (a log file outside the permitted root) with `--format json`: standard output holds exactly one JSON document, one failed `settings.resolve` finding names `layer:invocation`, exit 3, in three flag orders.
- **IN-18 (D-3, GD-S5).** The lint grammar and the variant `manifest-not-edited` are those of guidance@v2; the variant is the unedited manifest of the source, as the suite built it.
- **IN-19 (DR-S3, c15, c16).** `harness.*` is compared with the golden, not by shape: the case input `harnessFindings` is realized as doctor@v2 `testSeams.realize.harnessFindings` says. `claude` is selected (its Feature reference is added to the definition and lock file, its install marker is created) where `installed_not_launched` or `binary_missing` is wanted and requested where `binary_missing` is wanted; `codex` is requested and not selected for `launch_requested_not_installed`; the home has a volume and the container user is `aibox` (so that `home_user_unknown` and `home_not_persistent` stay absent) unless `home_not_persistent` is wanted; the executables of the container harnesses print their pinned version; `DOCKER_HOST` is set for `runtime_endpoint_visible`. The reference added to the definition relaxes the same feature checks as the registry cases (`feature.reference`, `feature.manifest`, `feature.options`, `feature.dependencies`, `feature.lock`), never `feature.installed`.
- **IN-20 (J-DR-15, class b).** The mirror compares the static findings of `aibox inspect` (no `--probe`) with the static `harness.*` findings. The probe findings (`binary_missing`, `binary_not_executable`, `binary_version_mismatch`, `home_copy_present`, `runtime_endpoint_visible`) come from the probe of the container that doctor runs in; DR-029 names the codes that inspect gives, so the check "not failed because inspect does not report it" is not applied to the probe codes (c16 reports `runtime_endpoint_visible` failed). The check that every code of inspect is failed in doctor stays.
- **IN-17 correction.** The exit of the case with a log file outside the permitted root is 2: the reason is `path_escape`, a reason of the usage class, not `unauthorized_source` (3).

## Operator-interface@v4 journeys that did not change, and the suite that proves them

J-OI-01 (mechanical change only), J-OI-03, 06, 10, 12 to 22, 24, 28 to 36: unchanged; proved by `tests/acceptance/v1-09` (and the host journeys J-OI-30 to J-OI-36 by `scripts/verify-v1-09-host.py`
where it exists, `tests/acceptance/v1-11` for the `tw:` scenarios). No host journey of operator-interface@v4 is changed by this phase, so the host script has none.

## Requirement to journey

Rows: requirement, journeys cited by its "Verified by" column, where this deliverable covers it. "suite" = `run.sh`; "host script" = `scripts/verify-v1-16-host.py` only.
A requirement is covered when a journey it cites is implemented; parts of a journey that need hugo or go are skipped or fail as "missing input" outside the gate image (see above).
No requirement of doctor@v2 or guidance@v2 is without a journey. Requirements of operator-interface@v4 are covered through the journeys of this phase listed in OI-R1.

| Requirement | Journeys | Covered by |
|---|---|---|
| DR-001 | J-DR-01 | suite |
| DR-002 | J-DR-02, J-DR-07 | suite |
| DR-003 | J-DR-02, J-DR-08 | suite |
| DR-004 | J-DR-08 | suite |
| DR-005 | J-DR-08 | suite |
| DR-006 | J-DR-03, J-DR-08 | suite |
| DR-010 | J-DR-05 | suite |
| DR-011 | J-DR-05 | suite |
| DR-012 | J-DR-05, J-DR-11 | suite |
| DR-013 | J-DR-05, J-DR-14 | suite |
| DR-014 | J-DR-14 | suite |
| DR-015 | J-DR-11 | suite |
| DR-020 | J-DR-01, J-DR-03 | suite |
| DR-021 | J-DR-03 | suite |
| DR-022 | J-DR-03, J-DR-04 | suite |
| DR-023 | J-DR-03, J-DR-12 | suite |
| DR-024 | J-DR-12 | suite |
| DR-025 | J-DR-03, J-DR-10 | suite |
| DR-026 | J-DR-13 | suite |
| DR-027 | J-DR-04, J-DR-11 | suite |
| DR-028 | J-DR-11 | suite |
| DR-029 | J-DR-15 | suite |
| DR-030 | J-DR-03, J-DR-17 | suite |
| DR-031 | J-DR-16, J-DR-17 | suite |
| DR-032 | J-DR-17 | suite |
| DR-040 | J-DR-06 | suite |
| DR-041 | J-DR-06, J-DR-08 | suite |
| DR-042 | J-DR-06, J-DR-10 | suite |
| DR-043 | J-DR-06, J-DR-13 | suite |
| DR-044 | J-DR-12 | suite |
| DR-050 | J-DR-07 | suite |
| DR-051 | J-DR-07 | suite |
| DR-052 | J-DR-08 | suite |
| DR-053 | J-DR-12 | suite |
| DR-060 | J-DR-09 | suite |
| DR-061 | J-DR-09 | suite |
| DR-062 | J-DR-10 | suite |
| DR-063 | J-DR-09, J-DR-11 | suite |
| DR-070 | J-DR-03 | suite |
| DR-071 | J-DR-03 | suite |
| DR-072 | J-DR-03 | suite |
| DR-073 | J-DR-03, J-DR-16 | suite |
| DR-074 | J-DR-03, J-DR-11 | suite |
| DR-075 | J-DR-03 | suite |
| DR-076 | J-DR-03, J-DR-05, J-DR-30 | suite |
| DR-077 | J-DR-11, J-DR-31 | suite |
| DR-078 | J-DR-11, J-DR-30, J-DR-32 | suite |
| DR-079 | J-DR-03 | suite |
| DR-090 | J-DR-16 | suite |
| DR-091 | J-DR-17 | suite |
| DR-092 | J-DR-01 | suite |
| DR-093 | J-DR-01, J-DR-03 | suite |
| DR-100 | J-DR-30 | host script only |
| DR-101 | J-DR-31 | host script only |
| DR-102 | J-DR-32 | host script only |
| DR-103 | J-DR-33 | host script only |
| GD-001 | J-GD-01 | suite |
| GD-002 | J-GD-02 | suite |
| GD-003 | J-GD-02 | suite |
| GD-004 | J-GD-02, J-GD-10 | suite |
| GD-010 | J-GD-03 | suite |
| GD-011 | J-GD-03, J-GD-04 | suite |
| GD-012 | J-GD-03 | suite |
| GD-013 | J-GD-04 | suite |
| GD-014 | J-GD-04 | suite |
| GD-020 | J-GD-05 | suite |
| GD-021 | J-GD-05 | suite |
| GD-022 | J-GD-06 | suite |
| GD-023 | J-GD-06 | suite |
| GD-024 | J-GD-07 | suite |
| GD-025 | J-GD-06, J-GD-07 | suite |
| GD-026 | J-GD-06, J-GD-08 | suite |
| GD-027 | J-GD-02, J-GD-08 | suite |
| GD-028 | J-GD-05 | suite |
| GD-029 | J-GD-10 | suite |
| GD-030 | J-GD-10, J-GD-05 | suite |
| GD-040 | J-GD-08 | suite |
| GD-041 | J-GD-09 | suite |
| GD-042 | J-GD-09, J-GD-21 | suite |
| GD-043 | J-GD-09, J-GD-30 | suite |
| GD-050 | J-GD-03, J-GD-20 | suite |
| GD-051 | J-GD-03, J-GD-20 | suite |
| GD-052 | J-GD-20 | suite |
| GD-053 | J-GD-21 | suite |
| GD-054 | J-GD-21 | suite |
| GD-055 | J-GD-30 | host script only |
| GD-056 | J-GD-21 | suite |
| GD-057 | J-GD-03 | suite |
| GD-060 | J-GD-10 | suite |
| GD-061 | J-GD-05, J-GD-10 | suite |
| GD-062 | J-GD-03, J-GD-10 | suite |
| GD-064 | J-GD-01 | suite |
| GD-070 | J-GD-32 | host script only |
| GD-071 | J-GD-31 | host script only |

Parts not provable offline in the developer image (all named in the evidence as skipped or "missing input"): the site build (J-DR-17, J-GD-10, J-OI-25: hugo), the generator checks
(J-GD-05, J-OI-04: go), the file-access recorder (strace), the variant builds of OI-R1, and the whole host layer.

## Self-test results as seen

See the end of this file ("Self-test results") and `unit/selftest.py`, `scripts/verify-v1-16-host.py --selftest`.

## Open work

- Run `run.sh` in the gate image (hugo, go, uv, node) against the candidate build and its `drtest` build.
- Run `scripts/verify-v1-16-host.py` on a disposable linux/amd64 Docker host with the pinned Dev Container CLI 0.89.0 (not run here).
- The J-DR-12 limits (5000 mounts, 2 MiB definition, 100 Features, 70 credentials) and the p95 timing are only run against the stand-in so far.

## Self-test results

Seen on the final tree (developer image, no hugo, no go, no strace):

- `python3 tests/acceptance/v1-16/unit/selftest.py WORK`: 97 results, 0 unexpected (a run before the last three altered-golden cases were added; those three were run on their own:
  registry code changed -> J-DR-01 fails; registry fixture changed -> J-DR-02 and J-OI-02 fail; healthy golden changed -> J-DR-03 fails). The stand-in for a correct product passes
  36 journeys and the five that need hugo or go fail only with "missing input" (J-DR-17, J-GD-05, J-GD-10, J-OI-04, J-OI-25). 12 behaviour mutants of the doctor stand-in,
  5 of the MCP stand-in, 22 altered copies of the repository or of a frozen golden each fail the journeys named for them.
- Journeys with no targeted mutant yet (their checks are exercised only by the correct stand-in and by the run against the real current binary): J-DR-09, J-DR-10, J-DR-14 (partly by
  `leak_env`), J-DR-15, J-GD-01, J-GD-21 (by the adapt-* alterations only), J-OI-09, J-OI-11, J-OI-23, J-OI-26, J-OI-37 (names only). Treat these as unproven until a mutant is added.
- Against the real build of the current main (which has none of the V1-16 behaviour) J-DR-02, J-DR-03, J-GD-02, J-GD-03, J-OI-08, J-OI-26 fail on the missing features
  (help lacks `aibox doctor`, no `adapt-feature` guide, no envelope).
- `python3 scripts/verify-v1-16-host.py --selftest`: a stand-in for engine, Dev Container CLI, tool binary and product passes all seven host journeys and writes valid evidence under
  both schemas; 19 variants with one defect each (extra probe, credential opened, write in the project, dependent checks not skipped, no pressure finding, wrong exit, marker written,
  no drift, interrupted operation not named, wrong guide in the remediation, state touched, isError true, findings differ, build fails, wrong version, wrong CLI version, guide states the
  opposite of the observation, 13 guides, altered text) each fail the journey that belongs to them; a canary leak makes `canaryAbsent` false. The stand-in refuses unknown options.
  **The host script has not been run on a Docker host.**

## Third round: doctor@v3 (Part B, F21)

- **DR3-R1.** `docs/specs/doctor/v3` is read for the cases c01 to c40. The facts that are new in v3 are realized in `dr16/cases.py`: `ownContainer` (the link `<root>/workspaces/<basename>` below the probe root), a local Feature that holds `lib/aibox-feature.sh` (for each `local/` id of `selectedFeatureIds`), a cgroup member that is null (the file or the `oom_kill` line is absent), the launcher that crashes, the endpoint and the listing of environments that fail, the record store of mode 0000 (only as an unprivileged user) and the creation record: where the case has none the store holds none, where it has one its input digest is the digest that `aibox status` gives for the final definition (drift false) or another one (drift true).
- **DR3-R2.** The registry fake knows the token states of the contract (`token_same`, `token_changed`, `token_huge`, `token_endless`, `foreign_realm`, `http_realm`, `second_401`, `garbage`, `redirect_userinfo`) and `slow4` (an answer after 4 seconds). The token of a reference is a function of its repository path, so a token that is used for another reference is refused.
- **DR3-R3.** J-DR-12 adds the case of two public references of one registry, each with its own token (one `token_same`, one `token_changed`): one token request for each reference with the scope `repository:<path>:pull`, each manifest request carries only the token of its reference, no Referer, no credential, and the token is never printed.
- **DR3-R4.** J-DR-05 runs every case once under `strace -f` (`dr16/straced.py`): no `open` for writing outside the log directory, no change of the file system, no credential source opened (a `stat` is allowed), no socket or connection but the registry fake of the case. A call that is only attempted counts. The fake launcher and the fake runtime are the helpers of the case; their own files are not the product's. Where strace is absent or cannot trace a child the journey fails, as J-DR-05 states; only the self-test of the suite records a skip.
- **DR3-R5.** Time. The bound of a local run is judged as stated (500 ms) plus the cost of a trivial process measured at the same moment, both in the notes of the evidence. The FIFO case is judged at 1 s plus the start of its fake children measured at the same moment, the best of up to four runs (an open that blocks would block each; 15 s only for the stand-in of the self-test).
- **DR3-R6.** The stall journey (J-DR-06, J-DR-12) no longer expects 124. DR-044 says both that an exceeded timeout gives 124 and that a probe is bounded at 5 seconds and not started where less time remains; with a stalled probe the second rule decides and the answer is `succeeded` with `probe_failed` findings (SPEC DEFECT: the two sentences do not meet). SIGINT still gives 130. A hung launcher, a launcher that writes without end, eight registries that answer after 4 seconds and a record store that holds a FIFO each end inside the limit with the other findings kept.
- **DR3-R7.** c15, c16 and c25 add registry references that the fixture does not hold; the five feature codes are therefore not compared by message and path, but by code, severity, status, source, reason, observedAt and remediation.
- **DR3-R8.** J-DR-17, J-GD-10 and J-OI-25 share one build of the site (`core.shared_site`); two builds in one tree write the same directories.
- **DR3-R9.** The stand-in of the self-test follows doctor@v3: its probes are bounded at 5 seconds and not started where less time remains (the checks that need the host
  are then `unavailable` `probe_failed`), it follows the token challenge of the registry fake, and it marks `operation.records` unavailable where the record store holds a
  FIFO. Its p95 bound is judged at 5 seconds (it is a Python process started through uv; the real binary is judged at 500 ms plus the trivial process).
  `unit/straced_check.py` shows that the parser of the strace proof finds a credential source that is opened, a write outside the log directory, a change of the file
  system and a connection to anything but the registry fake, and lets the log directory, the registry fake and the files of the helpers pass.
- **DR3-R10.** J-DR-12 makes the steps of the contract that were missing: 1 MiB of `[` (doctor, inspect and `mcp serve`), 40 Features with every dependency, more than 256 project files, an `install.sh` above
  1 MiB, 65 references, and, with a project whose mount sources lie behind long chains of links, the answer 124 (`operation_timeout`, no finding) in both contexts and the CPU time of `mcp serve` after that
  answer (at most 0.3 s in 3 s; the contract says zero, the rest is the idle server). This is the proof of exit 124 that the stall journey (DR3-R6) no longer makes.
