# V1-07 acceptance tests (credential-transfer@v2)

Black-box tests from `docs/specs/credential-transfer/v1` only.

## Offline journeys J-CT-01 to J-CT-06

    tests/acceptance/v1-07/run.sh --aibox <binary> --evidence <dir> [--journey ID ...]

Writes `journeys/<ID>.json`, `summary.json` and `summary.txt`. J-CT-06 (d) runs all 54 `wrong-types.json` cases, each in its own project directory. Evidence holds booleans,
hashes and counts; a canary is never written. A journey whose inputs do not exist yet fails
with the reason. Exit 0 all passed, 1 any failed, 2 infrastructure error.

## Host journeys (linux/amd64 Docker)

    scripts/verify-v1-07-host.py --confirm-disposable --evidence <dir> \
        --devcontainer <path to devcontainer CLI 0.89.0> [--reviewer NAME] [--path-extra DIR ...]

Run only on a disposable host, as a normal user, with a local Docker engine
(`unix://` only). The harness creates and removes only resources it labelled with its run id.

- Runs J-CT-16 first. It starts with the record-only CT-107 probe (`read-configuration --include-merged-configuration` on the listed projects) and writes `read-configuration-probe.json`: exit codes, JSON types and counts only, no pass or fail criterion. `buildkit-probe.json` selects J-CT-23 (branch A) or J-CT-24 (branch B);
  the other is recorded as not applicable.
- `--path-extra` supplies node, ssh-agent, sops and age directories. Commands run under `env -i`
  with an allowlist; operator credentials are never inherited, decoys exist only in the wrapper.
- J-CT-14 needs a human at a terminal to read the review card and type `approve`. Without a
  terminal the journey fails.
- zstd layers need Python 3.14, the `zstandard` module or the `zstd` binary. `--selftest` checks it.
- `--list`, `--plan`, `--selftest` need no Docker. Exit 0 pass, 1 failures or leftovers, 2 refused/infrastructure.
- Every external command has a timeout. Evidence is scanned before it is written.

## Unit tests

    python3 -I -m unittest discover -s tests/acceptance/v1-07/unit -t tests/acceptance/v1-07

Contract readings: `READINGS.md`.
