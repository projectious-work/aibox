# V1-19 acceptance suite (docs-matrix@v1)

Black-box tests written from `docs/specs/docs-matrix/v1/` alone. Python standard library only; Node only runs the legacy-client harness.

## Offline journeys J-DM-01 to J-DM-14

    tests/acceptance/v1-19/run.sh --docs-matrix PATH --aibox PATH --evidence DIR \
        [--repo DIR] [--lts0-commit SHA] [--gate-image-digest sha256:...] [--node N] [--hugo H] [--go G] [--npm P] \
        [--journey J-DM-05 ...] [--list]

`--docs-matrix` is the `scripts/docs-matrix` executable. J-DM-10 and J-DM-11 must run in the gate image
(`podman run --network none`, primed caches); missing inputs print `missing input: ...`, exit 2 or fail the journey, never pass.
Evidence: `summary.json`, `summary.txt`, `journeys/J-DM-NN.json` (every check with its command, exit and output).

Layout: `dm19/` (model, schema validator, core, one module per journey group, MCP client), `js/probe.mjs`, `unit/`.

## Host and network journeys J-DM-30 to J-DM-33

    tests/acceptance/v1-19/run-host.sh --selftest
    tests/acceptance/v1-19/run-host.sh --confirm-disposable --output NEWDIR [journey options]

See `scripts/verify-v1-19-host.py --help`. Nothing publishes to the real `gh-pages`; a fork deploy needs `--confirm-publish`
and runs dry runs first. Browser facts are supplied by a human or a headless driver (`--observations`), never inferred.

## Unit tests

    python3 -m unittest discover -s tests/acceptance/v1-19/unit -t tests/acceptance/v1-19

`unit/fakes/` holds a fake checker (on the reference oracle, with planted faults), aibox, deploy and Hugo. Every planted fault
(unknown schema passed by the guard, altered archive, force push, withdrawn entry leaking to a legacy client, and others)
must fail its journey. Readings and spec defects: `READINGS.md`.
