# V1-18 acceptance suite (workspace-review@v2)

Acceptance tests for roadmap phase V1-18 (local diff and PR review), written from the frozen specification `docs/specs/workspace-review/v2`
only. Read [READINGS.md](READINGS.md) first: it records every reading of the specification, the spec defects found and the open work.

## Offline journeys J-RV-01 to J-RV-17

```
tests/acceptance/v1-18/run.sh --aibox-review PATH --aibox-review-release PATH --repo ROOT --evidence DIR [--journey ID ...]
```

* `--aibox-review` is the helper built with `-tags rvtest` (it has the two seams below); `--aibox-review-release` is the same commit built without it.
* `--journey` (repeatable) selects journeys; a partial run says so and is not a gate pass. `--jobs N` (or `ACCEPTANCE_JOBS`, default 2) runs
  independent journeys in parallel, each in its own process and work area; `--journey-timeout S` (or `ACCEPTANCE_JOURNEY_TIMEOUT`, default 900)
  stops a journey that hangs. Every wait inside a journey has its own limit.
* Output: `DIR/journeys/<ID>.json`, `DIR/summary.json`, `DIR/summary.txt`. Exit 0 only when every journey ran and passed; 1 when a check failed;
  2 for an infrastructure error (a missing binary, a bad invocation).
* Run it in the gate image: `/home/aibox/worktrees/gorun.sh <worktree> bash tests/acceptance/v1-18/run.sh ...` (git, Python 3.13, hugo, uv and Go are there;
  `less`, `delta`, `lnav` are not, and the suite supplies fake programs).

Seams (only in the `rvtest` build; J-RV-15 proves that the release binary has neither):

* `AIBOX_TEST_RV_ROOT=R` prefixes every absolute system path the helper reads or runs (`/usr/bin/git` becomes `R/usr/bin/git`, the tool search path
  becomes `R/usr/local/bin:R/usr/bin:R/bin`, `/usr/local/share/aibox/review/feature.json` becomes `R/usr/local/share/...`).
* `AIBOX_TEST_RV_ANSWER_FILE=F` supplies the answer of the dash acknowledgement from the file `F` and skips the terminal check.

What the suite builds for each case: a home, a root `R` with fake `git` (execs the real git and records every call), `less`, `delta`, `gh`, `gh-dash`,
`lazygit`, `tmux` and `vim` (each records argv, the full environment, the working directory and the standard input, as JSON lines), a marker
`feature.json`, and the repositories of `fixtures/diff/repos.json` (built by the reference builder of the specification tooling). No test calls GitHub or
uses a real credential; the canary `AIBOX-CANARY-...` is scanned for in every file, log, output and process argument (raw, hex, base64, gzip, zstd).

| Journeys | File |
|---|---|
| J-RV-01 contract | `rv18/j_contract.py` |
| J-RV-02 to 06 diff, status, hostile repositories, offline proof, `pr fetch` | `rv18/j_diff.py` |
| J-RV-07 to 11 classifier, no write capability, dash acknowledgement, credentials and doctor, canary | `rv18/j_boundary.py` (with `rv18/state.py`) |
| J-RV-12 web fallback | `rv18/j_web.py` |
| J-RV-13, 14 theme rendering, generations, profile hook, `aibox-review lazygit` | `rv18/j_render.py` |
| J-RV-15, 16 Feature, install, example, seams, keys | `rv18/j_delivery.py` |
| J-RV-17 documentation | `rv18/j_docs.py` |

## Host journeys J-RV-18 to J-RV-20 (the owner runs them later)

```
tests/acceptance/v1-18/run-host.sh debian-13-amd64 --output /abs/new/dir
python3 scripts/verify-v1-18-host.py --selftest          # needs no host
```

`run-host.sh` follows the V1-12 pattern: it pins the Go tarball digest, builds `aibox`, runs `scripts/verify-v1-18-host.py --confirm-disposable`
and writes `host-run.json`, one evidence document per journey (valid against `schemas/host-evidence.schema.json`), `diagnostics/<journey>.txt` for every failed
check, `tool-versions.txt` and `summary.txt`. Run it only on a disposable linux/amd64 Docker host. A check that did not run is a failed check; a
journey without a check fails; a premise (U3, U8 to U12) is recorded as observed, true or false, and an unobserved one fails.

## Tools (not part of the gate)

* `tools/mutate.py`: breaks a scratch clone of the product at the security boundary and runs the suite on each mutant (edit the two path constants at its top; clone the branch there first).
* `tools/crosscheck-log.py REPO BIN`: validates real `review.log` lines with `jsonschema` and `referencing` (`uv run --with jsonschema --with referencing`; needs the network once).
* `tools/premises-lazygit.py`: checks premises U1, U2 and U10 with a pinned lazygit at `/opt/lazygit/lazygit` (the private image tag `v118`).

`ACCEPTANCE_FROZEN_BASE=<commit>` sets the commit with which J-RV-15 compares the frozen Features (default `origin/main`); a stack of branches needs it. The gate image needs `zstd` (J-RV-11).

## Unit tests of the harness

```
/home/aibox/worktrees/gorun.sh <worktree> bash -c 'cd tests/acceptance/v1-18 && python3 -I -m unittest discover -s unit -t .'
```

They show that each kind of check can fail (the environment rule, the canary scanner, the pseudo-terminal runner, the recording fakes, the key
readers of the generated files, the schema validation), that a dead product fails every product journey through checks and never through a harness
error, that a stand-in implementing only `classify` passes J-RV-07 and a wrong one fails it, and that the host verifier's selftest passes.
