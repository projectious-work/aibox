# V1-11 acceptance suite: the terminal workspace

Black-box tests for `terminal-workspace@v3` (tag `spec/terminal-workspace/v3`) and `operator-interface@v3` (tag
`docs/specs/operator-interface/v3`). They are written from the frozen contracts alone, use the Python standard library only,
and test through the binaries, files, tmux and the fakes defined here, never through product internals.

## Run

Offline and offline-tmux journeys (J-TW-01 to J-TW-23):

    tests/acceptance/v1-11/run.sh --aibox PATH --aibox-tmux PATH --aibox-agent-signal PATH \
        --aibox-status PATH --aibox-harness PATH --evidence DIR [--journey J-TW-16 ...]
        [--aibox-release PATH] [--tmux PATH] [--repo DIR] [--work-dir DIR] [--keep]
    tests/acceptance/v1-11/run.sh --list

- The products are built with the build tag `twtest` (seams in `tw11/seams.py`, SD-1 in `READINGS.md`).
  `--aibox-release` is an optional build without the tag; with it J-TW-20 checks that the seams are inert (TW-004).
- J-TW-13 to J-TW-15 need a real tmux `3.5a` on `PATH` (or `--tmux`). Without it, or with another version, the
  journey fails with `missing input: tmux 3.5a ...`. It never passes or skips (TW-202).
- Without a product `run.sh` stops with exit 2 and `missing input: --aibox ...`, and writes `summary.txt`.
- Exit codes: 0 all selected journeys passed, 1 a journey failed, 2 usage or infrastructure error.
- Evidence: `DIR/journeys/<ID>.json` (checks, failures with observed command, notes), `DIR/summary.json` and
  `DIR/summary.txt`, in the format of the V1-08 to V1-10 suites. Canary values are redacted.
- `--journey` runs the named journeys only and marks the run partial.

Host journeys J-TW-24 to J-TW-26 (disposable linux/amd64 Docker host, a human for J-TW-24 and J-TW-26):

    tests/acceptance/v1-11/run-host.sh --help
    scripts/verify-v1-11-host.py --selftest

See the header of `scripts/verify-v1-11-host.py`. The host run is wired into `tests/acceptance/run-orbstack-amd64.sh`.

## Layout

- `runner.py`, `run.sh`: argument handling, evidence and the check that the implemented journeys equal `journeys.md`
  (kind and covers).
- `tw11/core.py`: contract access, journey registry, checks, process runner. `tw11/schema.py`: JSON-Schema subset.
- `tw11/sandbox.py`, `tw11/fakes.py`, `tw11/tmuxfmt.py`: the per-journey home, wrappers, fake tmux, tmux formats.
- `tw11/evaluator.py`: the option evaluator of `render.optionEvaluation`. `tw11/mcp.py`, `tw11/httpfake.py`.
- `tw11/j_*.py`: the journeys (`j_contract` 01 and 23, `j_plan` 02 03, `j_generation` 04 06, `j_render` 05 07 08 12,
  `j_status` 09, `j_attention` 10 11, `j_tmux` 13 to 15, `j_refresh` 16 to 19, `j_misc` 20 to 22).
- `unit/`: `python3 -m unittest discover -s tests/acceptance/v1-11/unit -t tests/acceptance/v1-11`.
- `READINGS.md`: the interpretations (R-...) and the spec defects (SD-...).

## What a failure means

Each failed check records the requirement IDs (`reqs`) and, for process checks, the command, exit code and output.
Against a product that does not exist yet, every journey fails; that is expected.
