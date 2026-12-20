# V1-16 acceptance suite (doctor@v1, guidance@v1, operator-interface@v4)

Black-box suite written from the frozen specifications only. Standard library Python.

    ./run.sh --aibox BIN --aibox-seams BIN_DRTEST --repo ROOT --evidence DIR [--journey ID ...] [--jobs N]
             [--uv UV] [--node NODE] [--go GO] [--strace STRACE] [--list]

- `--aibox` is the release build; `--aibox-seams` the build with tag `drtest` (doctor test seams `AIBOX_TEST_DR_*`).
- Evidence: `DIR/journeys/<ID>.json` and `DIR/summary.json` (passed, failed, not_run). Exit 0 only if every selected journey passed; 1 on a failure; 2 for an unknown
  journey, zero selected journeys or a journey that is not implemented. A journey whose input is missing fails with "missing input".
- Journeys: J-DR-01..17, J-GD-01..10, 20, 21 and the operator-interface@v4 journeys that this phase changed (J-OI-02, 04, 05, 07, 08, 09, 11, 23, 25, 26, 27, 37).
  The host journeys (J-DR-30..33, J-GD-30..32) are in `scripts/verify-v1-16-host.py`.
- Self-tests: `python3 unit/selftest.py WORKDIR [--only NAME]` (stand-in for a correct product + broken variants + altered copies of the repository) and
  `python3 scripts/verify-v1-16-host.py --selftest`. `unit/synth_repo.py` builds the stand-in for the candidate repository content (guide pages, templates, docs pages).
- Read `READINGS.md` for readings, spec defects, the requirement table and open work.
