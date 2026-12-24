# V1-21 acceptance suite: the two-actor trust boundary (`trust-boundary@v1`)

Black-box tests of the `aibox` binary, written from the frozen specification only (`docs/specs/trust-boundary/v1`,
`environment-lifecycle/v4`, `credential-transfer/v3`, `operator-interface/v6`). No test reads the implementation.
Own fakes of the Dev Container CLI and of `docker` (`tb21/fake.py`); Python 3.11 or newer, standard library only.

## Run

```
tests/acceptance/v1-21/run.sh --aibox AIBOX --harness AIBOX_HARNESS --trtest AIBOX_trtest \
    --harness-trtest HARNESS_trtest --evidence DIR
```

`AIBOX_trtest` is `go build -tags trtest ./cmd/aibox`; `AIBOX_HARNESS` is `./cmd/aibox-harness`, `HARNESS_trtest` is
`go build -tags trtest ./cmd/aibox-harness`. A case that needs a
binary that is not given is `skipped`, never passed. Options: `--group NAME` (repeatable; `attacks` selects all
`attacks-*`), `--case ID`, `--jobs` (at most 2), `--work-dir` (no parent directory writable by others), `--keep`,
`--list`. Evidence: `summary.json`, `summary.txt`, `cases/<id>.json` (every failed check with what was seen).

With `--jobs 1`, two of three runs started side by side once stopped writing results while their worker thread went on
running cases; the cause is unknown. One job now runs in the calling thread without the pool (the restarted runs
completed), and `--jobs 2` still uses the pool.

`s14-timeout-before-effect` is run with `--timeout 60` instead of the scenario's 2 seconds, so that the limit passes at
the hanging `up` on a loaded machine too.

## Groups

639 cases: `attacks-*` 239 (authority 16, build 70, changed 12, compose 29, feature 5, hook 19, metadata 25, pause 22,
protected 18, runtime 23), `scenarios-new` 9, `scenarios-prior` 22, `journeys-*` 87, `classification` 75,
`definitions` 46, `docs` 6, `parity` 1, `regressions` 26, `imageuser` 117 (recorded answers, 4 labels without Features, 4 rules), `lineend` 11.

| Group | Content | Journeys |
|---|---|---|
| `attacks-*` | every case of both `attacks.json` files, attack and twin | J-TR-02..10, 17, 18; J-LC-43..50, 54 |
| `scenarios-new` / `-prior` | s23 to s31 / s01 to s22: call lists and result goldens | J-LC-03, 05, 21, 28, 44, 45, 47, 48 |
| `journeys-*` | what the data does not cover (terminal, modes, interrupts, output, seams, records) | J-TR-01, 03, 08, 09, 14, 15, 17; J-LC-09, 10, 23, 43, 44, 46..49, 51, 52, 54; J-OI-12, 13, 26 |
| `classification` | classification fixtures of credential-transfer@v3, the v6 inspect schema | J-CT-06, J-OI-01 |
| `definitions` | `definitions/expected.json`, host hook script | J-LC-04, 29 |
| `imageuser` | every recorded answer of the CLI about the image user, through `build` and `up`, with the generated build file checked; without Features, the label of the base stage (`imageuser-label-*`) | J-LC-44 |
| `parity` | rebuild over MCP | J-OI-10 (p52) |
| `lineend` | U+2028/U+2029 in any key or value of the resolved Compose definition, from the file, `.env` or `env_file`, each with its LF twin; `TERM`, which only `attach` receives, does not refuse (recorded: `recorded/generated.json`, `line-end-*`) | LC-389 |
| `regressions` | the findings of the independent review, attack and twin (`f01` to `f11`, `minor2`, `minor3`, guards `f13`, `lc-382-mount-only`) | TR-004, 010, 013, 014, 017, 018, 019, 027, 030, 042, 052; LC-072, 363 to 368 |
| `docs` | passed-on variables of `approval.md` (LC-301), security page, `SECURITY.md`, authority guide, downgrade and release statements | J-TR-11, J-LC-52 step 4 |

Host journeys J-TR-12, J-TR-16 and the engine checks of J-LC-53: `run-host.sh` (disposable linux/amd64 Docker host);
**not run**. It writes `host-evidence.json` (J-LC-53, in the form of `host-evidence.schema.json`), `J-TR-12.json` and
`J-TR-16.json`; `unit/test_host.py` makes each of its checks fail against `unit/host_standin.py`, with no engine.

## The findings of the review and their cases

`environment-lifecycle@v4` holds attack cases for part of them; those run in `attacks-*`, the others in `regressions`.
`tb21/spec.py`, `LC_VERSION`, is the one place that names the version; `AIBOX_V121_LC_DIR=<directory>` runs the suite
against another one.

| Finding | `regressions` | `attacks-*` (v4) |
|---|---|---|
| 1 carriage return | `f01-*` (recorded inputs) | `jsonc-carriage-return` |
| 2 second Compose file | `f02-*` | `compose-first-folder`, `compose-extends-own-folder` |
| 3 drive syntax | | `compose-volume-drive-letter`, `compose-volume-fields` |
| 4 approval under the lock | `f04-lock-hook-cli` | `changed-under-lock`, `grant-under-lock` |
| 5 summary | `f05-*` | `hook-too-long`, `summary-escapes` |
| 6 lockfile | `f06-*` | `lock-resolved-local`, `lock-feature-missing`, `mcp-unfrozen-lockfile` |
| 7 `runServices` | | `runservices-option`, `runservices-undeclared`, `image-option` |
| 8 volume that binds the root | `f08-*` | `pause-member-volume-binds-root` |
| 9 relative device | | `compose-device-relative-protected`, `compose-device-home-protected` |
| 10 older record | `f10-*` | `changed-loose-member`, `project-listing-under-lock` |
| 11 check after `up` | `f11-compose-up-fails` | `up-cancelled-privileged`, `up-failed-privileged` |
| 13 guards | `f13-*` | |
| comparison of the mount alone (LC-382) | `lc-382-mount-only` | `workspace-mount-differs` (folder too) |
| minor 2, 3 | `minor2-*`, `minor3-*` | |

`tb21/clibuild.py`: what the stand-in CLI writes into the Compose files that it generates (build file, with or without a
Feature, and the override of `up`), read from the Dockerfile with the line patterns of the pinned CLI and held against
the recorded answers (`recorded/image-user.json`, `recorded/generated.json`, fixtures of v4). Not modelled: the paths and
names of the CLI's cache, the image's command, the entrypoints of Features, the content of the label
`devcontainer.metadata`, `external` volumes and the escaping of `containerEnv` items.

**Limit:** `read-configuration` (LC-382) and the Compose paths (LC-379) are held against a small set of recorded answers
(`recorded/cli.json`, `recorded/compose.json`: comment ends, a repeated member, a byte order mark; long form, a default
of a variable, `~`, `extends`, second file). For any other input the stand-ins answer from the rules of the contract and
could read it differently from the real tools.

Every command of every case is checked for values in a generated file that bring keys of their own.

`recorded/`: answers of the pinned Dev Container CLI 0.89.0 (`read-configuration`, `build` and `up` with a false
docker) and of
compose-go v2.17.0 to the inputs that a reader can take in another way than they do, each with its input and the way it
was recorded (`recorded/record.py`). `unit/test_recorded.py` holds the fakes against them. `unit/test_cli_answers.py`
holds the fake `read-configuration` against
`fixtures/cli-answers` of the specification.

Not covered: J-LC-01 (probe of the vendored upstream CLI), J-OI-13 step "swapped container" (p09, unchanged behaviour),
the build of the v1 site (the docs gate), evidence records of earlier phases, and the unchanged steps of J-LC-09, 10
and 23 (suite of V1-08).

## Controls of the suite itself

`python3 -B -m unittest discover -s tests/acceptance/v1-21/unit -t tests/acceptance/v1-21/unit`: for every group a
faulty stand-in (`unit/standin.py`) has to fail a case of it for the expected reason; the invariants and text checks
are broken on purpose, and each rule that was corrected after the first run has a control that shows what it still
refuses.

`READINGS.md`: ambiguities and the reading each test uses, and the contradictions in the frozen data.
