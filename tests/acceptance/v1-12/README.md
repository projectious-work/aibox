# V1-12 acceptance suite: workspace themes and prompts

Black-box tests for `workspace-theme@v1` (tag `spec/workspace-theme/v1`), written from the frozen contract alone. The theme part is
rendered by `aibox refresh` (terminal-workspace@v3), so the suite also drives the V1-11 products and shares the framework of
`tests/acceptance/v1-11` (`tw11`: journey runner, sandbox, fake tmux, evidence); it copies none of it. Standard library only.

## Run

Offline and offline-tmux journeys (J-TH-01 to J-TH-23):

    tests/acceptance/v1-12/run.sh --aibox PATH --aibox-tmux PATH --aibox-agent-signal PATH --aibox-status PATH \
        --aibox-harness PATH --aibox-theme PATH --evidence DIR [--journey J-TH-07 ...]
        [--tmux PATH] [--starship PATH] [--powerkit DIR] [--v0-ref REF] [--hugo PATH] [--uv PATH] [--go PATH] [--repo DIR]
    tests/acceptance/v1-12/run.sh --list

- Build the products with the tags `twtest thtest` (READINGS TH-R1). Evidence is `DIR/journeys/<ID>.json`, `summary.json`, `summary.txt`.
- The run needs: a real tmux 3.5a (J-TH-21 to J-TH-23), Hugo and the V1-02 docs build script (J-TH-17), Go (J-TH-13), `uv` (J-TH-01),
  the git ref `origin/lts/v0` (J-TH-02) and `origin/main` (J-TH-01, J-TH-13). A missing input fails the journey with `missing input: ...`.
  Nothing is skipped. Starship (`--starship`) and PowerKit (`--powerkit`) are the pinned tools of J-TH-08 and J-TH-21; where absent J-TH-08 fails
  with `missing input` and J-TH-21 records a note for premise U5, which the host journey J-TH-31 verifies.
- The terminal-workspace@v3 journeys (J-TW-01 to J-TW-29) run with `tests/acceptance/v1-11/run.sh` (same products, built with `twtest`).
- Exit codes: 0 all selected journeys passed, 1 a journey failed, 2 usage or infrastructure error.

Host journeys J-TH-30 to J-TH-36 (disposable linux/amd64 Docker host; a human for J-TH-33 and J-TH-34):

    tests/acceptance/v1-12/run-host.sh debian-13-amd64 --output ABS_DIR [--human-evidence FILE]
    python3 scripts/verify-v1-12-host.py --selftest

## Unit tests (each check is shown able to fail)

    cd tests/acceptance/v1-12 && python3 -I -m unittest discover -s unit -t .

`test_ref.py` (the independent contrast, font-class and emphasis references against the golden), `test_journeys.py` (every journey fails on a
product that does nothing and none fails through a harness exception), `test_host.py` (the host script).

## Layout

`th12/lib.py` contract reader, `ThemeHome` (a V1-11 `Home` with the theme marker, signals, choice file and `aibox-theme`); `th12/ref.py`
independent references; `th12/j_*.py` the journeys (select: 04, 05, 16; render: 07, 08, 10, 15; status: 09, 11, 12; contract: 01, 02, 03, 06, 19;
shell: 13, 14, 18; docs: 17; tmux: 21 to 23). `READINGS.md` lists every reading and every spec defect found.
