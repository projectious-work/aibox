# V1-13 restore previews and LaTeX

V1-13 implements the frozen specification `workspace-preview@v1` (`spec/workspace-preview/v1`, tag `spec/workspace-preview/v1`).
The specification was frozen against `terminal-workspace@v2`; version 3 (the base of this branch, implemented by V1-12) keeps
TW-290 to TW-292 unchanged and adds only background-work attention, so every "terminal-workspace@v2" of the specification is
read as `terminal-workspace@v3` (reading R-1). Implementation commits never change `spec/`. Branch: `feat/v1-13-impl`, based on
`feat/v1-12-impl` (implementation track; the acceptance suite `tests/acceptance/v1-13` is written by a separate track and was
not read here).

## Plan and status

| Package | Delivery | Where | Status |
|---|---|---|---|
| WP1 | opt-in Feature `workspace/preview`, pins, marker with `yaziPin`, Yazi assets and plugins, previewers for 19 formats, sandbox | `features/src/workspace/preview`, `internal/preview`, `cmd/aibox-preview`, `internal/previewassets` | done (see Open work) |
| WP2 | Vim defaults, clipboard, standalone viewers, edit, tree | `share/vim/aibox.vim`, `internal/previewcopy`, `cmd/aibox-copy`, `internal/preview/viewers.go` | done |
| WP3 | LaTeX multi-document build/watch/clean/check/logs/list, read-only browser preview server | `internal/tex`, `cmd/aibox-tex`, `internal/pdfserver`, `cmd/aibox-pdf-server` | done (see Open work) |
| WP4 | example, six documentation pages, generators and checkers, offline gate, this note | `examples/preview`, `docs-site/content/docs/workspace`, `scripts/gen-preview-*.py`, `scripts/spec/check-preview-docs.py`, `scripts/verify-v1-13.sh` | done |

## Requirement trace

| Requirement | Code | Test |
|---|---|---|
| PV-001 to PV-012, PV-073, PV-090 (Feature, pins, marker, assets, Vim block) | `features/src/workspace/preview/install.sh`, `pins.json`, `scripts/preview-pins.py`, `scripts/v1-05-features.mjs` | `features/test/preview.test.mjs` |
| PV-010 to PV-012, PV-020 to PV-030 (format matrix, classification, plans, bounds, sanitizer) | `internal/preview/{contract,plan,sanitize,imagesize}.go` | `internal/preview/golden_test.go` |
| PV-031 to PV-040 (render, result, refusals, cache) | `internal/preview/{runner,cache}.go`, `cmd/aibox-preview` | `cmd/aibox-preview/main_test.go` (render-cases golden with fake tools) |
| PV-041 to PV-062, PV-070 to PV-079 (Yazi assets, plugins, keymap) | `share/yazi`, `scripts/gen-preview-assets.py` | `internal/previewassets/assets_test.go` (yazi.toml, keymap, Lua harness) |
| sandbox rules (rlimits, `no_new_privs`, seccomp filter, scrubbed environment) | `internal/preview/seccomp_linux.go`, `cmd/aibox-preview` `sandbox-exec` | `internal/preview/seccomp_test.go` (BPF interpreter against `filter-cases.golden.json`) |
| PV-090 to PV-105 (Vim, clipboard, viewers) | `share/vim/aibox.vim`, `internal/previewcopy`, `internal/preview/viewers.go` | `previewassets` Vim tests, `previewcopy/copy_test.go` (`clipboard/cases.golden.json`) |
| PV-120 to PV-135 (LaTeX validation, plans, build, state, clean, check) | `internal/tex/{config,result,run,commands,project,fsutil}.go`, `cmd/aibox-tex` | `internal/tex/model_test.go` (normalized, plans, manifests, invalid, build, watch, exposure goldens), `run_pvtest_test.go` (publish, last good, timeout kill, symlinked cache) |
| PV-128 (watch schedule, watch set) | `internal/tex/schedule.go`, `Runner.Watch` | `model_test.go` (`watch-cases.golden.json`) |
| PV-170 to PV-188 (server, headers, Host and cross-site checks, limits, events, healthcheck) | `internal/pdfserver`, `cmd/aibox-pdf-server` | `decide_test.go` (63 cases of `server/cases.golden.json`), `server_test.go` (live routes, ranges, events), `cmd/aibox-pdf-server/main_test.go` |
| PV-187 (exposure analysis) | `internal/tex/exposure.go` | `model_test.go` (`recipes/exposure.golden.json`) |
| PV-189, PV-190 (approvals, recipes) | `share/compose/*.json`, `examples/preview` | `previewassets` (recipes equal fixtures) |
| PV-210 to PV-219 (documentation) | `docs-site/content/docs/workspace/{preview,yazi,vim-clipboard,viewers,latex,latex-preview}.md`, `scripts/gen-preview-docs.py` | `scripts/spec/check-preview-docs.py` |
| PV-221 (refresh adds nothing) | none: V1-13 changes no refresh code; the V1-12 preview part reads the marker | `internal/terminal/refresh/parts_test.go` (`preview-cases.json`) and the gate demo |
| PV-222, PV-223 (roadmap, example) | `roadmap.yaml` already names the example and the spec (no change was needed), `examples/preview` | `validate-examples.mjs`, `scripts/verify-v1-13.sh` demo |

## Readings

- **R-1 terminal-workspace version.** See the head of this note: v2 of the specification is v3 here.
- **R-2 test seams.** `PV_TEST_PATH`, `PV_TEST_CLOCK`, `PV_TEST_TTY`, `PV_TEST_CACHE_ROOT`, `PV_TEST_SECCOMP` and `PV_TEST_CONNECT_LOG` exist only under the build tag `pvtest`. The release build has no seam name at all (`Seam` takes the short name and the tag adds `PV_TEST_`; the embedded contract drops two prose notes that mention a seam), which the gate checks with grep. `PV_TEST_PATH` also becomes the renderer `PATH`, so fake tools must not call external commands. `PV_TEST_CLOCK` shortens the watch poll (the exact semantics are not specified).
- **R-3 JSON result text.** `aibox-preview render --format json` includes `output.text` so that the Yazi plugin needs no second call; PV-035 ("equal except path, bytes, timing") does not mention it.
- **R-4 image mediaType.** An image-native output has mediaType `image/*` as the golden says; a converted PNG is `image/png`.
- **R-5 server connections.** The server parses requests itself (so that every refusal is the JSON error of the specification, including a second `Host` header) and keeps connections alive within the idle timeout. An unparsable request line gets 400 `bad_request` and closes the connection.
- **R-6 events.** The event stream announces a revision only when it changes after the stream opened (two stable polls); it sends no initial event. `event: stopping` carries an empty data line.
- **R-7 Range.** A single satisfiable `bytes=a-b`, `a-` or `-n` gets 206; an unsatisfiable or multiple range is ignored (200, whole file), as `routes` says ("anything else is ignored").
- **R-8 `aibox-tex watch` without a name** needs exactly one document (the interface says so); the preview document is not used.
- **R-9 Compose analysis.** The analysis reads Compose YAML with a standard parser; `extends` and `include` are not followed (as specified). `preview_cache_dir_missing` and `optional_tool_missing` (biber) are reported by `check` as plain findings.
- **R-10 sidecar Containerfile.** The specification says `features/src/workspace/preview/image/Containerfile`; the Feature ships it as `share/image/Containerfile` (so that the package carries it with the assets and `SHA256SUMS` covers it). The sidecar image itself is not built or published by this branch (no registry or image publication is allowed here).
- **R-11 gate image.** `tools/docs-build/Containerfile` gains `vim` and `lua5.4` as `feature.gateImage` requires. The shared tag `go1.27.0` was not rebuilt or re-tagged here; the integrator rebuilds it. The integrator built it locally as `localhost/aibox-docs-build:v113` (this Containerfile: vim, lua5.4, less, p7zip-full, sqlite3, unzip and the pinned Yazi 26.9.1 whose archive is checked against the producer's SHA-256 before it is installed); the shared `go1.27.0` tag was not touched. Run it with `/home/aibox/worktrees/gorun-v113.sh`, which adds `--pid=host --cgroups=enabled` (without them `/proc/<pid>` of the container's processes does not resolve on the rootless podman of this host).

## Spec defects

- **SD-1 (`interfaces.json` `feature.pinnedItems`/`fixtures/delivery/pins.verified-example.json` against Debian).** The verified example writes the Vim version `3:9.1.1230-2`; the Debian trixie indexes list `2:9.1.1230-2+deb13u2` (main and security, amd64 and arm64). The example is an example; `pins.json` records the version that the indexes show.
- **SD-2 (PV-035 against the Yazi plugin).** See R-3: the plugin needs the text; the equality statement does not name it.
- **SD-3 (`executables.testSeams` prose in `sandbox.network` against PV-004/the release-seam rule).** Two prose fields of the contract name `PV_TEST_SECCOMP`; embedding them would put the seam name into release executables. They are dropped from the embedded copy only.
- **SD-4 (`previewSite.server.routes` `/events` HEAD).** The route table lists `methods: [GET]` only for `events` while `server_decide` and its golden answer `HEAD` with 405 `Allow: GET`; the code follows the golden.

## Third-party pins

- **Yazi 26.9.1** (`yazi-assets.yaziPin`): the assets were written against stubs; the integration run installs the real program in the gate image (see the logbook). Both gnu archives (`yazi-aarch64-unknown-linux-gnu.zip` `02807f08…0b3a`, `yazi-x86_64-unknown-linux-gnu.zip` `a02fe91d…6ad2`) were downloaded and their SHA-256 equals the digest of the release API; the image build checks it. Earlier note: `yazi-aarch64-unknown-linux-musl.zip` of the GitHub release was downloaded and its SHA-256 `dd569dae…24f2e` equals the digest that the GitHub release API lists; `yazi --version` prints `26.9.1`. The x86_64 digest from the API (`9b9c39de…f5d`) was not downloaded. The Yazi pin of `workspace/terminal` is not mine (PV-002) and stays `unverified`; `yaziPin` must equal what terminal-workspace observes.
- **vim `2:9.1.1230-2+deb13u2`**: read from the Debian trixie `Packages` indexes; the apt Release signature is verified by apt at the image build, not by this note. amd64 `.deb` `6ac5ca33…3b88`, arm64 `548ef412…cc57`.
- **yazi-assets digest** is computed from the shipped files by `scripts/preview-pins.py` and verified by `install.sh` against `SHA256SUMS`.
- **Built executables** (`aibox-preview`, `aibox-tex`, `aibox-copy`, `aibox-pdf-server`) stay `unverified` in the tree (their digests exist only after the reproducible build); the component tests use a test pins file. **preview-sidecar-image** and **preview-sidecar-image-release** are `unverified`: no image was built or pushed.

## Logbook

| Step | Result |
|---|---|
| `go vet ./...`, `gofmt -l cmd internal` | clean |
| `go test ./...` | all packages pass (before the last small commits; rerun on the final commit, see the report) |
| `go test -race -tags pvtest` for the preview packages | pass |
| `uv run --script scripts/spec/check-preview-fixtures.py` | `116 requirements, 32 journeys, 89 fixtures ok` |
| `node --test features/test/*.test.mjs` | all pass except `publish` (needs Go) which passes inside the gate image |
| `node scripts/v1-05-features.mjs check` | sources match the catalog (123 Features) |
| `scripts/build-docs.sh` + `scripts/spec/check-preview-docs.py` in the gate image | Hugo build of 187 pages, six pages checked |
| `aibox refresh --project examples/preview` outside a container | refused, exit 4, `unsupported_definition` |
| `aibox-tex build` on the example without TeX | exit 3, `toolchain_missing`, both documents `not_attempted` |

### Integration run 1 (INTEGRATOR, branch `feat/v1-13-previews-latex`, aarch64, gate image `localhost/aibox-docs-build:v113`)

The suite ran against the real products for the first time. Evidence: `/home/aibox/worktrees/ev/v113-r5` (every journey in its own process, `ev/run13.sh`).
Triage of every cause: `/home/aibox/worktrees/reviews/v113-int1-triage.md`.

| Step | Result |
|---|---|
| first run (code of the product track) | 23 offline journeys: 2 passed |
| `ev/run13.sh r5` after the fixes (commit `e233df84` plus working tree) | 20 of 23 pass; J-PV-02 (digests, see below), J-PV-09 (my harness call, fixed), J-PV-23 (V1-12 seam) fail |
| `scripts/verify-v1-13.sh` on the clean committed tree `34c4ae15` (`ev/verify2.log`) | every step before the acceptance suite passes (spec freeze, gofmt, vet, test, race, pvtest, dependency families, reproducible builds amd64 and arm64, seams absent from releases, spec and fixture checks, docs check, Feature tests, staged package, pins listing, demo, Hugo build); acceptance: **21 of 23 pass; J-PV-02 (2 checks, digests, SD-6) and J-PV-23 (V1-12 seam) fail**, so the script stops there (`set -e`) and the V1-12 chain, the v0 check and `evidence.json` did not run |
| hostile proofs, `tests/acceptance/v1-13/mutants/run_mutants.py` (`ev/mut1.log`, `ev/mut2.log`) | control passes; **17 of 17 mutants caught** (socket filter, no_new_privs, rlimits, environment scrub, sanitizer, cache symlink, `-no-shell-escape`, forbidden TeX options, `..` in paths, clean through a link, TeX environment, Host check, cross-site check, manifest root confinement, method rule, header budget, read-only server) |
| plugin against the real Yazi 26.9.1 in a tmux pane (J-PV-09) | passes; a plugin with a wrong API name fails three checks of the case |
| managed block of `/etc/vim/vimrc.local`, `install.sh` negative cases, tree columns as uid 65534 (J-PV-10, J-PV-11) | covered offline now (7 vimrc cases, 4 installer cases, owner/group/unreadable) |
| `go vet`, `gofmt -l`, `go test` (also `-tags pvtest`) of the V1-13 packages | clean / pass |
| unit tests of the suite (24), `node --test features/test` (1671) | pass |

Causes fixed in the product (details in the triage): **the sandbox applied no_new_privs and the seccomp filter on one OS thread and `execve` could run on another (found as a flake of J-PV-06 under load; `runtime.LockOSThread`)**; the renderer inherited `PV_TEST_SECCOMP`; `cache clear` left `.lock` and the following open re-created the directories;
`aibox-tex list` omitted `shell_escape_enabled`; `watch` without a toolchain listed all documents and absorbed changes made during a build; deep clean re-created the texmf
directories; `check` counted warnings as errors; `aibox-tex preview --help` failed; the PDF server rejected the whole manifest for one bad path (the interface says
`not_built` for that document); the tree never printed `... truncated` and indented the size column; the documentation named no Feature id for several tools; the Yazi
plugin used `Image.show`, which real Yazi 26.9.1 does not have (it has `ya.image_show(url, area)`), found only by running the real program (the stub of the specification
models the other name: spec defect SD-5).

**Sidecar image and pins.** The sidecar image was not published anywhere and no registry exists. `preview-sidecar-image` keeps the placeholder digest and stays
`unverified` in `pins.json`, as does `preview-sidecar-image-release`; the example compose file keeps the placeholder digest of the recipe fixtures until a registry exists.
The four built executables stay `unverified` too: their digest exists per commit after the reproducible build (the gate builds each twice and compares).
Hence J-PV-02 (`every item is verified except preview-sidecar-image-release`, `a copy with another unverified item is refused by the gate rule`) is red on purpose
in this branch: spec defect SD-6 below, reading PV-R24. The offline gate script lists the unverified items in its evidence.

Spec defects found: **SD-5** the plugin stub models `Image.show`, real Yazi has `ya.image_show` (the contract says "with Image"); **SD-6** the pins gate of J-PV-02
expects the executables and the sidecar image verified in an offline run, while PV-007 and `feature.pinnedItems` say the built items are verified at the Feature build;
**SD-7** `text-head` against `output_truncated` for an oversize file (golden vs `sanitizer.linesAndColumns`; reading PV-R22); **SD-8** J-PV-29 asks `aibox-tex list` for
`shell_escape_enabled` while `interfaces.json` lists the findings under build, watch and check only (the product reports it in `list` as well); **SD-9** "image kinds as the card"
of J-PV-07 does not say which kinds (reading PV-R16).

**V1-12 chain.** J-PV-23 needs the V1-12 commit `32c652e2` (`AIBOX_TEST_TW_PREVIEW_MARKER_ROOT` in the settings seam list); without it `aibox` exits 2 `unknown_environment_name`.
It is not fixed here. `scripts/verify-v1-13.sh` ends with `verify-v1-12.sh`, which cannot be green before that branch is merged into this one. The script also passed
`--aibox-release`, which the runner does not know; it now passes the workspace binaries built with the tags `twtest thtest`.


## Open work

- Merge `feat/v1-12-themes-prompts` when it is green, rerun J-PV-23 and `scripts/verify-v1-13.sh` (the chained V1-12 gate).
- A registry: build the sidecar image twice with `SOURCE_DATE_EPOCH=0`, push to the test registry, write the digest into `pins.json` (`preview-sidecar-image`) and the example compose file; fill the digests of the built executables from the gate build (J-PV-02 then goes green except `-release`). Decide SD-6 with the specification owner.
- Host journeys J-PV-30 to J-PV-38 (real terminal clipboard, browser, Docker, the example in a running workspace, x86_64 filter cases): not run; the host script never ran on a host.
- The Yazi x86_64 archive was verified by digest only (not run: this host is aarch64). `ya.image_show` is exercised by J-PV-31 on a host with an image-capable terminal.
- `aibox-tex` text output of `check` and `list` is a plain listing; the suite may pin more of its wording.
- The sidecar `Containerfile` location (R-10) may need to move to `features/src/workspace/preview/image/` if the suite looks there.
