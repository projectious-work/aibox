# Acceptance suite of target-handover@v1

Black-box journeys J-TH-01 to J-TH-05 of `docs/specs/target-handover/v1/journeys.md` for `aibox target verify`. Readings, contract defects and gaps: `READINGS.md`.

    ./run.sh --aibox BIN --evidence DIR [--allow-skips] [JOURNEY ...]

- `BIN` is the release build; `AIBOX_BIN` can name it too. No test seam is needed.
- Result: `DIR/summary.json`, or standard output without `--evidence`. Each check names its requirements.
- Exit 0: every check passed. 1: a check failed. 2: wrong usage or an error of the harness. 3: nothing failed, but a check was skipped (`--allow-skips` makes it 0).
- Needs Python 3.11 with PyYAML, jsonschema and cryptography. The system-call checks of J-TH-04 need `strace`.
- Started by root, the product runs as the ordinary user `--user` (default `tester`). Root is not needed; without it two checks about the owner of the policy are skipped.
- Keys are created for each run and live only in memory.

Self-tests (about 4 minutes): `python3 -m unittest discover -s tests/acceptance/target-handover/unit`. They run every journey against `unit/fake_aibox.py`, once right and once for each of 18 defects.
