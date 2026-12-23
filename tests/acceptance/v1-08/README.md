# V1-08 acceptance tests (environment-lifecycle@v2)

Black-box tests written against the frozen contract `docs/specs/environment-lifecycle/v2`. They contain no product
code and read none. One exception to v2: the `credential-file-bind*` rows and definitions come from
`environment-lifecycle@v4` (LC-389), in J-LC-04, J-LC-09 step 9 and the classification step that uses them.

## Offline journeys J-LC-01 to J-LC-29

    tests/acceptance/v1-08/run.sh --aibox <bin> --evidence <dir> [--journey J-LC-NN ...]

Exit 0 all journeys passed, 1 a journey failed, 2 infrastructure problem. Evidence is one JSON file per journey
plus `summary.json` and `summary.txt` (every journey with its requirement IDs). A journey whose inputs do not
exist yet fails with the reason (for example `aibox status` missing, a documentation page missing).

The journeys use fake `devcontainer` and `docker` executables (`v108/fake_engine.py`, driven by the scenario files
of `fixtures/scenarios`), decoys, a recorder (`calls.log`, `unexpected.log`) and the vendored Dev Container CLI for
the gap proof of J-LC-01. Python standard library only; Node is needed for J-LC-01.

## Unit tests

    python3 -m unittest discover -s tests/acceptance/v1-08/unit -t tests/acceptance/v1-08

Tests of the schema validator, the safety checks, the fakes and the host harness. `Mutations` drives a small
stand-in product (`unit/mini_product.py`) with one injected defect per safety check (remove of an unproven
container, `compose down`, purge of a wrongly named volume, host hook run, missing `--docker-compose-path`,
`--yes` without ID or digest accepted, no record when logging is required but unavailable) and requires the
check to report it.

## Host journeys J-LC-30 to J-LC-42

    scripts/verify-v1-08-host.py --confirm-disposable --devcontainer PATH --aibox PATH [--journey ID ...]
    tests/acceptance/v1-08/run-host.sh debian-13-amd64 --output ABS_DIR --confirm-disposable --aibox PATH
    tests/acceptance/run-orbstack-amd64.sh V1-08

For a disposable linux/amd64 Docker host only. The harness refuses as READINGS.md and the spec list, removes
only resources that pass a proof by full ID, never prunes, and writes evidence only after a schema check and a
canary scan. `--list`, `--plan` and `--selftest` need no engine.

`host-tools.lock` must be pinned (sha256 of Node and Docker Compose) before `run-host.sh` installs them.

See READINGS.md for every interpretation.
