# V1-21 acceptance suite: the two-actor trust boundary (`trust-boundary@v1`)

Black-box tests of the `aibox` binary, written from the frozen specification only (`docs/specs/trust-boundary/v1`,
`environment-lifecycle/v3`, `credential-transfer/v3`, `operator-interface/v6`). No test reads the implementation.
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

## Groups

397 cases: `attacks-*` 155 (authority 14, build 29, changed 8, compose 14, feature 5, hook 16, metadata 12, pause 21,
protected 18, runtime 18), `scenarios-new` 8, `scenarios-prior` 22, `journeys-*` 87, `classification` 75,
`definitions` 44, `docs` 5, `parity` 1.

| Group | Content | Journeys |
|---|---|---|
| `attacks-*` | every case of both `attacks.json` files, attack and twin | J-TR-02..10, 17, 18; J-LC-43..50, 54 |
| `scenarios-new` / `-prior` | s23 to s30 / s01 to s22: call lists and result goldens | J-LC-03, 05, 21, 28, 44, 45, 47, 48 |
| `journeys-*` | what the data does not cover (terminal, modes, interrupts, output, seams, records) | J-TR-01, 03, 08, 09, 14, 15, 17; J-LC-09, 10, 23, 43, 44, 46..49, 51, 52, 54; J-OI-12, 13, 26 |
| `classification` | classification fixtures of credential-transfer@v3, the v6 inspect schema | J-CT-06, J-OI-01 |
| `definitions` | `definitions/expected.json`, host hook script | J-LC-04, 29 |
| `parity` | rebuild over MCP | J-OI-10 (p52) |
| `docs` | security page, `SECURITY.md`, authority guide, downgrade and release statements | J-TR-11, J-LC-52 step 4 |

Host journeys J-TR-12, J-TR-16 and the engine checks of J-LC-53: `run-host.sh` (disposable linux/amd64 Docker host);
**not run**.

Not covered: J-LC-01 (probe of the vendored upstream CLI), J-OI-13 step "swapped container" (p09, unchanged behaviour),
the build of the v1 site (the docs gate), evidence records of earlier phases, and the unchanged steps of J-LC-09, 10
and 23 (suite of V1-08).

## Controls of the suite itself

`python3 -B -m unittest discover -s tests/acceptance/v1-21/unit -t tests/acceptance/v1-21/unit`: for every group a
faulty stand-in (`unit/standin.py`) has to fail a case of it for the expected reason; the invariants and text checks
are broken on purpose, and each rule that was corrected after the first run has a control that shows what it still
refuses.

`READINGS.md`: ambiguities and the reading each test uses, and the contradictions in the frozen data.
