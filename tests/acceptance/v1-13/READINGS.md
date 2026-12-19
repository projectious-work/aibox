# READINGS: V1-13 acceptance suite

How the suite reads points that the frozen specification leaves open, defects found in the specification, and the remaining work.
Nothing here weakens a check: an open name is one constant in `pv13/lib.py` and a reading below.

## Spec defects

| ID | Where | What |
| --- | --- | --- |
| D1 | `fixtures/render/*.golden.json` `{emptyDir}` against `sandbox.md`/PV-049 | the golden names the directory below `<cache>/tmp/` by the cache key; the requirement says `<renderId>`. The suite accepts any single path segment (PV-R4). |
| D2 | `interfaces.json` `testSeams` | the seams are named (`PV_TEST_PATH`, `PV_TEST_CLOCK`, `PV_TEST_TTY`, `PV_TEST_CACHE_ROOT`, `PV_TEST_SECCOMP`, `PV_TEST_CONNECT_LOG`) but no value format is given (PV-R2). |
| D3 | J-PV-18 "a seam that logs `open` flags" | the seam has no name in the specification; `PV_TEST_OPEN_LOG` is a guess and the suite uses strace and `/proc/<pid>/fdinfo` instead (PV-R7). |
| D4 | `journeys.md` J-PV-01 against a clone | `check-specs --base origin/main` and the v0 sources of the fixtures checker need the remote refs `origin/main` and `origin/lts/v0`; a clone has neither (PV-R12). |
| D5 | `spec/workspace-preview/v1` header | frozen against terminal-workspace@v2, which the repository now holds as @v3 with unchanged requirements (PV-R1). |

## Readings

* **PV-R1** terminal-workspace@v2 in the preview spec is read as @v3; TW-290 to TW-292 are unchanged.
* **PV-R2** seams: `PV_TEST_PATH` is a directory of fake tools that also becomes `PATH`; `PV_TEST_TTY` is a file that records what would reach the
  terminal; `PV_TEST_SECCOMP` is `ok` or `fail`. `PV_TEST_CACHE_ROOT` and `PV_TEST_CLOCK` are not used (the suite sets `XDG_CACHE_HOME`; PV-R6).
* **PV-R3** the `extension` member of the classification is not observable and is not checked.
* **PV-R4** see D1.
* **PV-R5** the final line feed of printed output is not counted.
* **PV-R6** watch and SSE timing run on the real clock with a tolerance of 700 ms; there is no `PV_TEST_CLOCK` protocol.
* **PV-R7** see D3.
* **PV-R8** the connect-log format is unknown; the suite scans for network address families and `connect`, and uses a loopback listener.
* **PV-R9** an over-long request header may be answered by 400, 431 or by closing the connection; all three pass.
* **PV-R10** the machine of the first runs is aarch64; the x86_64 and x32 filter cases cannot run there (J-PV-33 covers them).
* **PV-R11** the installed paths are fixed by the spec but the layout of `features/src/workspace/preview` is not: the asset root is the directory that
  holds `yazi/yazi.toml` anywhere below the Feature source.
* **PV-R12** a clone without remotes has no `origin/main` and no `origin/lts/v0`: the checks that need them report `missing input` (a failed check).
* **PV-R13** J-PV-23 reuses the cases and checks of J-TW-29 (V1-11, imported not copied) with the Feature's own `yazi/` tree and `yaziPin`.
* **PV-R14** the shared validator of V1-11 lacks `prefixItems`; `pv13/lib.py` adds positional checking for `preview-recipe.schema.json`.

## What ran

Only without a product (none exists in this track): the unit tests, `run.sh --list`, every offline journey against a product that exits 0 and
one that exits 3 (all fail through their checks, none through a harness exception), `verify-v1-13-host.py --selftest`, and the vim/lua helpers in the
private image `localhost/aibox-docs-build:v113t`. No journey has ever passed against a real product; expect first-run defects of the harness.

## Open work

* Run the whole suite against the implementation and repair harness defects it exposes (none can be known without a product).
* J-PV-11: the installer's managed-block edit (add once, replace in place, absent file) is not exercised offline.
* J-PV-10: `tree` is checked for header, glyphs, directories first, link not followed, 20000-row limit; owner/group columns and an unreadable directory
  need a non-root user (the suite runs as root in the gate image).
* The host script has never run (no Docker host in this track): only its `--selftest` and argument handling are checked.
