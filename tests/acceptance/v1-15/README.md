# V1-15 acceptance suite: third-party content Features

Tests of `docs/specs/processkit-integration/v1` (journeys J-PK-01 to J-PK-07), written from the frozen contract alone. Python standard library only. Readings and spec defects: [READINGS.md](READINGS.md).

## Offline journeys J-PK-01 to J-PK-05

```
tests/acceptance/v1-15/run.sh --aibox PATH --aibox-harness PATH --evidence DIR [--journey J-PK-0N ...] [--repo DIR] [--go PATH] [--hugo PATH] [--keep] [--list]
```

- J-PK-01 fixtures and ledgers; J-PK-02 independence; J-PK-03 the Feature contract (against a stub `aibox-harness`); J-PK-04 merge guarantees (reference model, then the real `aibox-harness`); J-PK-05 docs, guide and roadmap (needs `go` and `hugo`).
- A missing input prints `missing input: ...` and fails the journey that needs it; a missing `--evidence` exits 2. Exit 0 all passed, 1 a journey failed, 2 infrastructure.
- Evidence: `journeys/<ID>.json`, `summary.json`, `summary.txt` in the evidence directory.

## Host journeys J-PK-06 and J-PK-07

linux/amd64 with Docker, on a disposable host only:

```
python3 -I scripts/verify-v1-15-host.py --confirm-disposable --aibox PATH --output ABS_DIR
tests/acceptance/run-orbstack-amd64.sh V1-15     # from the Mac; unattended, one terminal
```

`tests/acceptance/v1-15/run-host.sh` is the entry point inside the machine (it runs the selftest first, builds a pinned `aibox`, then the harness). Builds with the Dev Container CLI 0.89.0; evidence `host-run.json` follows `schemas/host-evidence.schema.json`. Cleanup removes only provable resources of the run, never with `-f` or prune. `--selftest [--selftest-case clean|forbidden-calls|leftover|canary]` runs the flow against a fake engine without Docker.

## Unit tests

```
cd tests/acceptance/v1-15 && python3 -m unittest discover -s . -t . -p 'test_*.py'
```

A fake product (`unit/fakes/fake_product.py`) with seeded defects and an overlay repository (`unit/overlay.py`) with synthesised docs pages show that each journey passes on a correct product and each defect fails the journey that owns it. The host script is tested for refusals, helpers, evidence validation and the four selftest cases.
