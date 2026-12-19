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
* **PV-R15** under the seam `PV_TEST_PATH` the renderer `PATH` is the seam root itself (the product's PATH is replaced, see the dev note R-2); the release value of
  `sandbox.environment.set` is unit-tested.
* **PV-R16** a cache-root refusal is shown for a kind that needs the cache. An SVG renders as text or card and a PDF with only `pdftoppm` installed must give the card:
  "image kinds as the card" (journeys J-PV-07) names the kinds that are converted into the cache.
* **PV-R17** a name in the tree has no trailing `/`: `tree.glyphs` and `treeFormat` print directory names without one, the directory is told by the next level.
* **PV-R18** after a deep clean the manifest holds exactly the declared documents (`a`, `b`) with the schema `aibox.preview-site/v1`; the texmf directories stay removed.
* **PV-R19** the install.sh checks (no `curl`, `wget`, `git clone`; only `vim` is installed) scan the code of `install.sh` without comments and the shared `lib/*.sh` that it sources.
* **PV-R20** `SHA256SUMS` of the assets is written by the installer (it is not part of the Feature source): it is read from the root that a run of `install.sh` produced in a scratch root
  (`pv13/install_probe.mjs`, driven through the Node test doubles of `features/test/harness.mjs`), mode 0644.
* **PV-R21** when the last line of `/etc/vim/vimrc.local` has no line feed the installer adds one before the managed block. A block that is already current is left byte for byte.
* **PV-R22** `input_too_large` with the head of an oversize file: the head is a cut by definition, so `output_truncated` is not expected in addition
  (interfaces `sanitizer.linesAndColumns` against the golden of the oversize case; the interface wins, schemas > interfaces > goldens).
* **PV-R23** the plugin and the configuration of the Feature also run in the real Yazi of the pin (26.9.1, installed in the gate image after its SHA-256 equals the digest
  that the producer lists; tmux pane, config home = a copy of the Feature's `yazi/`). The stub models `Image.show`, real Yazi 26.9.1 has `ya.image_show(url, area)`
  (it returns the rectangle and an error): the plugin prefers the real name and keeps the stub's as second choice. The stub is premise U3.
* **PV-R24** (rewritten in integration run 2; the earlier reading "cannot be green offline" came from a brief and is withdrawn) the J-PV-02 pins check (every item verified except `preview-sidecar-image-release`) is evaluated against the pins file that
  the gate has filled with the digests of its own run (`AIBOX_V113_PINS_FILE`, set by `scripts/verify-v1-13.sh`; without it the committed file is read). The gate builds the four executables and the sidecar image twice, pushes the image to a loopback
  registry and requires the committed `pins.json` to equal the filled copy. The check itself is unchanged.

## What ran

See the logbook of `dev-notes/V1-13-previews-latex.md`: the whole offline suite ran against the real products on aarch64 in the private gate image
`localhost/aibox-docs-build:v113`; `mutants/run_mutants.py` proves the security checks against deliberately broken products.

## Open work

* J-PV-23 needs the V1-12 branch (merged in integration run 2); J-PV-02 reads the pins file of the gate (PV-R24).
* The host script has never run (no Docker host in this track): only its `--selftest` and argument handling are checked. J-PV-30 to J-PV-38 are not run.

* **PV-R25** (integration run 2) J-PV-23 runs the cases of J-TW-29 with this Feature's `yaziPin` (26.9.1). The V1-11 harness pins and prints Yazi 25.5.31 in the terminal marker and
  its fake `yazi`, so every "compatible" case was skipped by the harness (`yazi_version_mismatch`), not by the product. `j_refresh.py` wraps `Home.write_marker` for the duration of the
  journey so that the terminal marker's Yazi item and the fake program carry the Feature's pin; the preview marker, the assets and every expectation are unchanged.
* **PV-R26** (integration run 2) J-PV-18 read the server's log right after killing the last server of the journey; the product logs a request after its response (PV-185: method, path, status, bytes), so the
  last line could be missing and the log empty (one run in six). The journey waits up to 5 s for the first log line before the kill; the check that every line has the four fields is unchanged.
