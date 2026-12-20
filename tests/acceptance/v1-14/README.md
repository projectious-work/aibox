# V1-14 acceptance suite: audio-bridge@v1

Black-box tests written from the frozen contract `docs/specs/audio-bridge/v1/` (tag `spec/audio-bridge/v1`) alone. They use the
CLI, the binaries, files and the spec's fakes; they read no product source except where a journey says so (J-AU-11 d).

## Offline journeys J-AU-01 to J-AU-15

```
tests/acceptance/v1-14/run.sh --aibox PATH [--aibox-audio PATH] [--aibox-audio-test PATH] --evidence DIR \
    [--journey J-AU-06 ...] [--repo DIR] [--work-dir DIR] [--go PATH] [--hugo PATH] [--uv PATH] [--keep]
tests/acceptance/v1-14/run.sh --list
```

- `--aibox` the built v1 `aibox`; `--aibox-audio` the shipped helper; `--aibox-audio-test` the helper built with the tag `audiotest`
  (it honours `--test-root`, and `--test-platform` for macOS scenarios, see R-S2 in READINGS.md).
- A missing input is a failed journey whose detail starts with `missing input:`; it is never a pass or a skip. Without any
  product the run exits 1 and every journey that needs one names it.
- Output: `summary.txt`, `summary.json` and `journeys/<ID>.json` in `--evidence` (each failure has `label` and `detail`).
- Exit: 0 all selected journeys passed, 1 a journey failed, 2 usage or infrastructure error. `--journey` makes the run partial.
- Needs in the gate image: python3, go, hugo (J-AU-13), uv (J-AU-01), git, `strace` (J-AU-04, 09, 10, 11) and `unshare`. See R-E1.
- Fakes (`au14/fake_tool.py`) stand in for pactl, parec, sox, play, ss, lsof, launchctl and pgrep, answer from the scenario
  files, and log every vector, environment and signal.

Layout: `au14/core.py` (contract access, process running, scanners, journey framework), `au14/rig.py` (scenario to test root),
`au14/j_diag.py` (J-AU-06 to 09, 12, 15), `au14/j_plan.py` (J-AU-10), `au14/j_inspect.py` (J-AU-02, 04, 11), `au14/j_repo.py`
(J-AU-01, 03, 05, 13, 14), `au14/schema.py` (a JSON Schema 2020-12 subset), `au14/mcpc.py` (MCP stdio client).

## Host journeys J-AU-30 to J-AU-35 and J-AU-37

```
tests/acceptance/run-orbstack-amd64.sh V1-14        # from an Apple silicon Mac: a disposable amd64 machine, then run-host.sh
tests/acceptance/v1-14/run-host.sh debian-13-amd64 --output ABS_DIR
python3 scripts/verify-v1-14-host.py --confirm-disposable --aibox-audio PATH --output ABS_DIR [--journey ID ...] [--operator-is-human]
python3 scripts/verify-v1-14-host.py --selftest     # a fake engine and a fake server; no docker, no PulseAudio, no network
```

The harness starts a private PulseAudio instance with virtual devices, refuses to run beside a server of the user, records every
created object in a ledger, removes only those (never `-f`, never a prune, proof of ownership first), and writes
`host-run.json` per `host-evidence.schema.json` (booleans, digests, counts, versions; scanned for the audio canary).
No journey needs a client login or a second terminal.

## Unit tests

```
python3 -m unittest discover -s tests/acceptance/v1-14/unit -t tests/acceptance/v1-14
```

They check the journeys against test doubles built from the specification's reference model (`unit/fakes`; not the product), the
detection of planted faults, the missing-input behaviour, the plan invariants and the host harness self-test.

`READINGS.md` lists every interpretation (R-...) and the SPEC DEFECT entries.
