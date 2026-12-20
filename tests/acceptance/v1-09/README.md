# V1-09 acceptance suite (operator-interface@v3)

Black-box acceptance tests written from the frozen contract `docs/specs/operator-interface/v3`
(129 requirements, 35 journeys; written against v1, moved to v2 by the V1-11 tests track and to v3 by the V1-12 tests track as
`docs/specs/operator-interface/v3/CHANGES.md` "Test impact" says; every change is a row of `READINGS.md` sections V2 and V3). No product code of V1-09 is
read or used. The suite follows the V1-08 suite (`tests/acceptance/v1-08`) and reuses its sandbox,
fake `devcontainer`/runtime and schema validator through `import v108`.

| What | Where |
|---|---|
| Offline journeys J-OI-01..J-OI-27 and J-OI-37 | `run.sh --aibox PATH --evidence DIR [--journey ID ...] [--list]` |
| Host journeys J-OI-30..J-OI-36 | `run-host.sh debian-13-amd64 --confirm-disposable` and `scripts/verify-v1-09-host.py` |
| The offline gate | `scripts/verify-v1-09.sh [--acceptance-summary summary.json]` (gate image) |
| Unit tests of the suite | `python3 -I -m unittest discover -s tests/acceptance/v1-09/unit -t tests/acceptance/v1-09` |
| Readings of the contract | `READINGS.md` (requirement text beats a contradicting fixture; no check is weakened) |

## Layout

- `runner.py`, `run.sh`: offline runner; writes `journeys/<ID>.json`, `summary.json`, `summary.txt` (the V1-08 format).
  Exit 0 all passed, 1 a journey failed or was not run, 2 usage or infrastructure error.
- `v109/rpc.py`: a raw JSON-RPC 2.0 stdio client (no MCP SDK; it keeps the exact bytes of every line).
- `v109/transcript.py`: replay and matcher of `fixtures/protocol` (subset objects, equal-length arrays, `$ANY`, placeholders).
- `v109/parity.py`: the parity rule (`compare`, `ignored`, `equalRaw`, `record`, `isError`, content blocks, coverage).
- `v109/sandbox.py`, `v109/fake_runtime.py`: the V1-08 sandbox and fakes plus the `oi:*` scenarios (`logs` command).
- `v109/seams.py`: the test seams the binary must provide (see READINGS.md R-SEAM).
- `v109/journeys_tw.py`: J-OI-37, the local additions of V1-11 (p33 to p38, g33, g34, the `tw:` scenarios of terminal-workspace@v3). It needs `--aibox-seams`, a binary built with `-tags aibox_testseams,twtest` (marker-root seam `AIBOX_TEST_TW_MARKER_ROOT`, READINGS R-V2-TW1).
- `v109/journeys_*.py`: the journeys, one registry (`framework.REGISTRY`) checked against `journeys.md`.
- `unit/`: unit tests of the machinery, with stubs that prove each failure path is detected.

Each journey records the requirement IDs it covers, every check, and each failure with detail.
Nothing is skipped: a journey whose input does not exist fails with that reason.
