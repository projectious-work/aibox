# V1-10 acceptance tests (harness-state@v2)

Black-box tests written from the frozen specification `docs/specs/harness-state/v2` (supersedes v1)
(requirements HS-001 to HS-128, journeys J-HS-01 to J-HS-17). They never read the
product code. The only test seams are the ones the specification defines:
`aibox-harness-test` (build tag `harnesstest`) with `--test-bin-dir`, `--test-home` and
`--test-shell`.

## Offline gate (J-HS-01 to J-HS-09)

    tests/acceptance/v1-10/run.sh --aibox PATH --harness-test PATH --evidence DIR [--journey ID ...]

Options: `--repo`, `--work-dir` (under /tmp, never below a home), `--go`, `--hugo`,
`--node`, `--shipped` (a prebuilt shipped `aibox-harness`; default: built with Go in the
run), `--keep`, `--list`.

* Exit 0: every selected journey passed. 1: a journey failed (a missing input fails the
  journey and is named: `missing input: <what>`). 2: usage or infrastructure error.
* Evidence: `journeys/J-HS-NN.json` (every check with its requirement ids, expected,
  actual and the observed command), `summary.json`, `summary.txt`. Canaries are
  redacted. A run with `--journey` is marked partial.
* Permission steps run as uid and gid 65534 with `setpriv --reuid=65534 --regid=65534
  --clear-groups` in a directory owned by 65534. The gate runs as root; without root or
  setpriv the journey fails, it never skips. `--permission-mode self` exists for the
  suite's own unit tests only.
* Tools: Go (J-HS-01, J-HS-07, J-HS-09 build the shipped binary reproducibly), Hugo
  (J-HS-08, through `scripts/build-docs.sh`), Node (`validate-examples.mjs`). The docs
  build image `localhost/aibox-docs-build:go1.27.0` has Go and Hugo.

| Journey | Requirements |
|---|---|
| J-HS-01 catalog, pins, pi Feature, runtime Feature, v0 parity, reproducible builds | HS-001..007, HS-100, HS-118, HS-121 |
| J-HS-02 schemas compile, goldens validate, state schema equals credential-transfer embed | HS-007, HS-020, HS-060, HS-091 |
| J-HS-03 13 plan cases against goldens, inspect = plan | HS-001, 003, 010..017, 020..022, 066..068, 073, 081, 090, 091, 095, 096 |
| J-HS-04 canary non-leak, CLI = MCP, determinism, home untouched | HS-017, 065, 068, 069, 092..094, 096, 127 |
| J-HS-05 41 merge cases, preservation, mode and owner, foreign owners | HS-030, 032, 033, 040, 042, 044..051, 054, 055, 057..059, 122, 124, 125 |
| J-HS-06 refusals, paths, size limits, selection, write_failed, home refusal | HS-031, 041, 043, 047..050, 052, 053, 056, 097, 105, 120, 122, 124..127 |
| J-HS-07 launcher decisions with stubs, probe, shipped binary | HS-012, 014, 018, 023..029, 069, 082, 103, 104, 123, 127 |
| J-HS-08 docs build, five pages, example, roadmap, path files | HS-003, 034, 085, 106, 110, 112..115, 122, 128 |
| J-HS-09 no authority, no network, no deletion, operator endpoint | HS-018, 055, 057, 064, 065, 080, 084, 120 |

## Host gate (J-HS-10 to J-HS-17)

    python3 scripts/verify-v1-10-host.py --confirm-disposable --aibox PATH --output ABS_DIR
    tests/acceptance/v1-10/run-host.sh debian-13-amd64 --output ABS_DIR      # for run-orbstack-amd64.sh V1-10

Refuses without `--confirm-disposable`, as root without `--allow-root`, off linux/amd64,
or onto an existing output directory. Every external command runs under `env -i` with an
allowlist and a timeout; docker is reached through a recorder shim; resources are
labelled with the run id and only those are removed, volumes last. The evidence
(`host-run.json`) is validated against `host-evidence.schema.json` and scanned for every
canary form before it is written. This script has not been run on a host: it needs
linux/amd64 and Docker, and the product.

## Unit tests

    python3 -I -m unittest discover -s tests/acceptance/v1-10/unit -t tests/acceptance/v1-10

`unit/fakes/fake_product.py` is a fake `aibox`, `aibox-harness-test` and shipped
`aibox-harness` built on `scripts/spec/harness_state_reference.py`. The correct fake must
pass J-HS-02 to J-HS-07. Each of 30 named mutations breaks one rule (a merge replacing a
user entry, writes into the home, the launcher run from the home, a launch without
`order` or `enabled`, a leak into stderr or the log, ...) and the owning journey must
fail. `unit/overlay.py` regenerates the 15 claude `.mcp.json` fixtures when the
repository lacks them (see READINGS.md R1). Pure checks (schema validator, canary
scanner, lockfile, docs, merge model, authority, host refusals and evidence) have
good and bad inputs.

`READINGS.md` lists every interpretation of the specification made by these tests.
