# V1-20 acceptance suite: migration v0 to v1 (`v0-migration@v1`)

Black-box tests of the `aibox` binary, written from the frozen specification only (`docs/specs/v0-migration/v1`, `operator-interface@v5`
for the CLI grammar and envelope). No test reads the implementation.

## Run

```
tests/acceptance/v1-20/run.sh --aibox PATH_TO_AIBOX --aibox-mgtest PATH_TO_AIBOX_BUILT_WITH_TAG_mgtest --evidence DIR
```

or with `MG20_AIBOX` and `MG20_AIBOX_MGTEST`. The second binary is the same source built with `-tags mgtest`; it is the only one that
knows the `AIBOX_TEST_*` seams and it is used for every apply and rollback (they need an engine identity), the facts that only a seam
can inject and the interruption sweeps. The first binary is used for previews and has to refuse every `AIBOX_TEST_` variable (J-MG-18).

Options: `--journey ID` (repeatable), `--stride N` (the interruption sweeps try every Nth durable effect; default 1: all),
`--sweep-cases c01-minimal,...` (default: c01, c06, c07, c23), `--run-pending` (also try the pending journeys, they stay `pending`),
`--keep`, `--list`, `--coverage` (the requirement table; exit 1 on a gap), `--work-dir`, `--repo`.
Python 3.11 or newer, standard library only (the gate image has 3.13, hosts have newer). Every test makes its own temporary directory
and unique ids, with a sandbox `PATH` whose `docker`, `podman`, `nerdctl`, `devcontainer`, `docker-compose`, `curl`, `wget` and `git`
log and fail, so that a started engine, network or version-control process is seen.

Evidence: `summary.json`, `summary.txt`, `journeys/<ID>.json` (every check with its requirement ids, the observed command, the
readings relied on). Journey states: `passed`, `failed`, `pending` (written, waits for the V1-16 merge: the MCP side of migrate,
OI-346, OI-347, the guide `migration`; never counted as passed), `not_run` (host journeys J-MG-30 to J-MG-34).

Host journeys: `run-host.sh --describe` lists them; after a run on a disposable linux/amd64 Docker host with a real v0.35.x release,
`run-host.sh --evidence-dir DIR` checks the evidence files `J-MG-3x.json` against `host-evidence.schema.json` and the expected shapes.

## Layout

- `runner.py`, `run.sh`, `run-host.sh`; `mg20/` the harness (`core`, `proj` sandbox, `model` independent arithmetic, `checks`) and the journeys
  `j_plan` (01-05), `j_convert` (06-13, 20-24), `j_input` (14-19), `j_apply` (25-28), `j_surface` (29 and the pending ones), `j_host`;
  `coverage.py` maps every normative requirement to a journey or a reason.
- `unit/`: controls without the product: pure arithmetic against the goldens, and a fake `aibox` (a wrapper over the reference model of
  `scripts/spec/migration_reference.py`) with planted faults; each fault has to fail its journey (negative controls).
  `python3 -m unittest discover -s tests/acceptance/v1-20/unit` (set `MG20_FAKE_PYTHON` to an interpreter with `jsonschema`).
- `READINGS.md`: ambiguities and the reading each test uses.
