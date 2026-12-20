# V1-17 acceptance suite (harness-sidebar@v2)

Black-box journeys J-SB-01 to J-SB-20 from `docs/specs/harness-sidebar/v2/journeys.md`; readings, specification defects and the requirement table are in `READINGS.md`.

    ./run.sh --aibox-sidebar P --aibox-sidebar-release P --aibox P --aibox-tmux P --aibox-agent-signal P \
             --repo ROOT --evidence DIR [--journey J-SB-nn ...] [--jobs N]

`--aibox-sidebar` is the `sbtest` build (it reads the `AIBOX_TEST_SB_*` seams), `--aibox-sidebar-release` the shipped build. A journey whose binary is missing fails with
`missing input: ...`; it is never counted as passed. Exit 0 only if every selected journey passes; 1 on a failed journey; 2 for an unknown or host journey, no journey, or a harness error.
Evidence: `DIR/journeys/J-SB-nn.json` and `DIR/summary.json` (passed, failed, not_run; the host journeys J-SB-18 to J-SB-20 are always `not_run` here).

Host journeys: `scripts/verify-v1-17-host.py` (disposable linux/amd64 host only; `--selftest` runs it against the stand-ins on a local tmux and a pseudo-terminal).

Self-tests: `python3 -m unittest unit.test_selftest` from this directory (several minutes; `SB17_JOBS` at most 3). `standin/` holds the stand-in product (built on the reference model,
with `SBSTANDIN_BREAK=<defect>` switches), `unit/overlay.py` the stand-in repository. Helpers: `unit/quick.py`, `unit/selfrun.py` (run one journey, optionally with a defect).
