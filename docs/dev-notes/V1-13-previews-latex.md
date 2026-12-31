# V1-13 restore previews and LaTeX

V1-13 implements `workspace-preview@v3` (`spec/workspace-preview/v3`, drafted on `spec/workspace-preview-v3` after verification round 2; the tag is made by the integration owner). Versions 1 and 2 stay frozen and unchanged; the text below that says v2 describes the state before round 2.
The specification was frozen against `terminal-workspace@v2`; version 3 (the base of this branch, implemented by V1-12) keeps
TW-290 to TW-292 unchanged and adds only background-work attention, so every "terminal-workspace@v2" of the specification is
read as `terminal-workspace@v3` (reading R-1). Implementation commits never change `spec/`. Branch: `feat/v1-13-impl`, based on
`feat/v1-12-impl` (implementation track; the acceptance suite `tests/acceptance/v1-13` is written by a separate track and was
not read here).

## 2026-12-20 Plan and status

| Package | Delivery | Where | Status |
|---|---|---|---|
| WP1 | opt-in Feature `workspace/preview`, pins, marker with `yaziPin`, Yazi assets and plugins, previewers for 19 formats, sandbox | `features/src/workspace/preview`, `internal/preview`, `cmd/aibox-preview`, `internal/previewassets` | done (see Open work) |
| WP2 | Vim defaults, clipboard, standalone viewers, edit, tree | `share/vim/aibox.vim`, `internal/previewcopy`, `cmd/aibox-copy`, `internal/preview/viewers.go` | done |
| WP3 | LaTeX multi-document build/watch/clean/check/logs/list, read-only browser preview server | `internal/tex`, `cmd/aibox-tex`, `internal/pdfserver`, `cmd/aibox-pdf-server` | done (see Open work) |
| WP4 | example, six documentation pages, generators and checkers, offline gate, this note | `examples/preview`, `docs-site/content/docs/workspace`, `scripts/gen-preview-*.py`, `scripts/spec/check-preview-docs.py`, `scripts/verify-v1-13.sh` | done |

## 2026-12-20 Requirement trace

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

## 2026-12-20 Readings

- **R-1 terminal-workspace version.** See the head of this note: v2 of the specification is v3 here.
- **R-2 test seams.** `PV_TEST_PATH`, `PV_TEST_CLOCK`, `PV_TEST_TTY`, `PV_TEST_CACHE_ROOT`, `PV_TEST_SECCOMP` and `PV_TEST_CONNECT_LOG` exist only under the build tag `pvtest`. The release build has no seam name at all (`Seam` takes the short name and the tag adds `PV_TEST_`; the embedded contract drops two prose notes that mention a seam), which the gate checks with grep. `PV_TEST_PATH` also becomes the renderer `PATH`, so fake tools must not call external commands. `PV_TEST_CLOCK` shortens the watch poll (the exact semantics are not specified).
- **R-3 JSON result text.** `aibox-preview render --format json` includes `output.text` so that the Yazi plugin needs no second call; PV-035 ("equal except path, bytes, timing") does not mention it.
- **R-4 image mediaType.** An image-native output has mediaType `image/*` as the golden says; a converted PNG is `image/png`.
- **R-5 server connections.** The server parses requests itself (so that every refusal is the JSON error of the specification, including a second `Host` header) and keeps connections alive within the idle timeout. An unparsable request line gets 400 `bad_request` and closes the connection.
- **R-6 events.** The event stream announces a revision only when it changes after the stream opened (two stable polls); it sends no initial event. `event: stopping` carries an empty data line.
- **R-7 Range.** A single satisfiable `bytes=a-b`, `a-` or `-n` gets 206; an unsatisfiable or multiple range is ignored (200, whole file), as `routes` says ("anything else is ignored").
- **R-8 `aibox-tex watch` without a name** needs exactly one document (the interface says so); the preview document is not used.
- **R-9 Compose analysis.** The analysis reads Compose YAML with a standard parser; `extends` and `include` are not followed (as specified). `preview_cache_dir_missing` and `optional_tool_missing` (biber) are reported by `check` as plain findings.
- **R-10 sidecar Containerfile.** The specification says `features/src/workspace/preview/image/Containerfile`; the Feature ships it as `share/image/Containerfile` (so that the package carries it with the assets and `SHA256SUMS` covers it). The sidecar image is built by the gate (`scripts/preview-image.py`, integration run 2) and pushed to a throwaway registry on loopback; it is published nowhere.
- **R-11 gate image.** `tools/docs-build/Containerfile` gains `vim` and `lua5.4` as `feature.gateImage` requires. The shared tag `go1.27.0` was not rebuilt or re-tagged here; the integrator rebuilds it. The integrator built it locally as `localhost/aibox-docs-build:v113` (this Containerfile: vim, lua5.4, less, p7zip-full, sqlite3, unzip and the pinned Yazi 26.9.1 whose archive is checked against the producer's SHA-256 before it is installed); the shared `go1.27.0` tag was not touched. Run it with `/home/aibox/worktrees/gorun-v113.sh`, which adds `--pid=host --cgroups=enabled` (without them `/proc/<pid>` of the container's processes does not resolve on the rootless podman of this host).

## 2026-12-20 Spec defects

- **SD-1 (`interfaces.json` `feature.pinnedItems`/`fixtures/delivery/pins.verified-example.json` against Debian).** The verified example writes the Vim version `3:9.1.1230-2`; the Debian trixie indexes list `2:9.1.1230-2+deb13u2` (main and security, amd64 and arm64). The example is an example; `pins.json` records the version that the indexes show.
- **SD-2 (PV-035 against the Yazi plugin).** See R-3: the plugin needs the text; the equality statement does not name it.
- **SD-3 (`executables.testSeams` prose in `sandbox.network` against PV-004/the release-seam rule).** Two prose fields of the contract name `PV_TEST_SECCOMP`; embedding them would put the seam name into release executables. They are dropped from the embedded copy only.
- **SD-4 (`previewSite.server.routes` `/events` HEAD).** The route table lists `methods: [GET]` only for `events` while `server_decide` and its golden answer `HEAD` with 405 `Allow: GET`; the code follows the golden.

## 2026-12-20 Third-party pins

- **Yazi 26.9.1** (`yazi-assets.yaziPin`): the assets were written against stubs; the integration run installs the real program in the gate image (see the logbook). Both gnu archives (`yazi-aarch64-unknown-linux-gnu.zip` `02807f08…0b3a`, `yazi-x86_64-unknown-linux-gnu.zip` `a02fe91d…6ad2`) were downloaded and their SHA-256 equals the digest of the release API; the image build checks it. Earlier note: `yazi-aarch64-unknown-linux-musl.zip` of the GitHub release was downloaded and its SHA-256 `dd569dae…24f2e` equals the digest that the GitHub release API lists; `yazi --version` prints `26.9.1`. The x86_64 digest from the API (`9b9c39de…f5d`) was not downloaded. The Yazi pin of `workspace/terminal` is not mine (PV-002) and stays `unverified`; `yaziPin` must equal what terminal-workspace observes.
- **vim `2:9.1.1230-2+deb13u2`**: read from the Debian trixie `Packages` indexes; the apt Release signature is verified by apt at the image build, not by this note. amd64 `.deb` `6ac5ca33…3b88`, arm64 `548ef412…cc57`.
- **yazi-assets digest** is computed from the shipped files by `scripts/preview-pins.py` and verified by `install.sh` against `SHA256SUMS`.
- **Built executables** (`aibox-preview`, `aibox-tex`, `aibox-copy`, `aibox-pdf-server`) and **preview-sidecar-image**: `verified` in the tree since integration run 2, with the digests of the gate's own build (see there); the component tests still use a test pins file. **preview-sidecar-image-release** stays `unverified` until V1-23 (PV-007).

## 2026-12-20 Logbook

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
**Withdrawn in integration run 2:** this paragraph and SD-6 below read J-PV-02 (`every item is verified except preview-sidecar-image-release`) as red "on purpose"/"by design". That reading came from a brief to the integration track, it was not a decision of the owner, and it was wrong: PV-007 requires the digests, so the gate must produce them. Run 2 does.

Spec defects found: **SD-5** the plugin stub models `Image.show`, real Yazi has `ya.image_show` (the contract says "with Image"); **SD-6** (restated in run 2 below: the pins gate needs a build, a push and a registry, which the offline journey is said not to need);
**SD-7** `text-head` against `output_truncated` for an oversize file (golden vs `sanitizer.linesAndColumns`; reading PV-R22); **SD-8** J-PV-29 asks `aibox-tex list` for
`shell_escape_enabled` while `interfaces.json` lists the findings under build, watch and check only (the product reports it in `list` as well); **SD-9** "image kinds as the card"
of J-PV-07 does not say which kinds (reading PV-R16).

**V1-12 chain.** J-PV-23 needs the V1-12 commit `32c652e2` (`AIBOX_TEST_TW_PREVIEW_MARKER_ROOT` in the settings seam list); without it `aibox` exits 2 `unknown_environment_name`.
Fixed in run 2 by merging `feat/v1-12-themes-prompts` (88d64316). `scripts/verify-v1-13.sh` ends with `verify-v1-12.sh`. The script also passed
`--aibox-release`, which the runner does not know; it now passes the workspace binaries built with the tags `twtest thtest`.


### Integration run 2 (INTEGRATOR, same branch, gate image `localhost/aibox-docs-build:v113`)

Decisions in this section are the integration owner's. A line of run 1 that called a result "by design" or the owner's came from a brief to the integration track and is withdrawn above.

**Merge.** `origin/feat/v1-12-themes-prompts` (88d64316) is merged (15b640b5). One conflict, `tools/docs-build/Containerfile`: both pins stay (Yazi 26.9.1 for V1-13, Starship 1.28.0 for V1-12); `docker-registry` (Debian trixie) is added for the digests step. The image is built again as `localhost/aibox-docs-build:v113` only; no other tag was touched. J-PV-23 passes with the V1-12 seam (see the gate below).

**Digests (PV-007, J-PV-02).** What the contract says: PV-007 and `feature.pins.rule` make an unverified or null entry fail the gate except `preview-sidecar-image-release`; `sidecarImage.test.use` says the committed digest of `preview-sidecar-image` is the digest of the reproducible build that the gate pushes; `install.sh` itself refuses a package whose pins are unverified or whose digest differs from the shipped executable, so a package built from a tree with null digests cannot be installed at all. What the tree now does:
- `scripts/preview-digests.sh` (run by `verify-v1-13.sh`): hashes the four executables for both architectures, builds the sidecar image twice with `SOURCE_DATE_EPOCH=0` (`scripts/preview-image.py`), compares the two layouts byte for byte, starts a throwaway `docker-registry` on a free loopback port, pushes the image and reads the digest back from the registry, and writes a copy of `pins.json` filled with those digests (`pins.filled.json`, never into the tree). The gate fails unless the committed `pins.json` equals that copy, checks the vim version against the gate image's package, and runs the acceptance suite with `AIBOX_V113_PINS_FILE` naming the copy, so J-PV-02 is evaluated against a file filled with the run's digests.
- The committed `pins.json` therefore claims `verified` only for what the gate re-checks in every run: the four executables (both architectures), `yazi-assets` (digest of the shipped files), `vim` (the package of the gate image), `preview-sidecar-image`. `preview-sidecar-image-release` stays `unverified` with null digest (V1-23). Nothing is published to any real registry.
- The gate image has no container engine and a nested one is refused (rootless Podman in the gate container: `opening /proc/<pid>/setgroups: permission denied`); the host Podman 5.4.2 has no `--source-date-epoch`/`--rewrite-timestamp`. So `scripts/preview-image.py` reads `share/image/Containerfile` (only `FROM scratch`, one `COPY --chmod`, `USER`, `EXPOSE`, `ENTRYPOINT`; anything else is refused) and writes the OCI image index (linux/amd64 and linux/arm64, one uncompressed layer each, canonical JSON, every time `SOURCE_DATE_EPOCH`). The host's Podman pulls it and reads its config (user 65532:65532, entrypoint, port); the image was not started (the sandbox refused `podman run --network none`). It is not the image that `podman build` would give: the digest is the digest of this builder's output, which is what the gate pushes.
- Consequence to know: the digests are those of the repository at the commit, so any commit that changes a package of the four executables must refresh `pins.json` (`scripts/preview-digests.sh BINDIR OUT`, then copy `OUT/pins.filled.json`); the gate says so when it differs.

**Spec defects (SD-6 restated, SD-10).** *SD-6.* (a) PV-007 wants verified committed digests of executables that "exist only after the reproducible build" (`feature.build`): a committed digest is stale after every source change, and a file with nulls cannot be installed. Smallest proposal: PV-007 says "the committed `pins.json` holds the digests of the commit that contains it; the gate rebuilds and fails on any difference". (b) `overview.md` says the offline journeys need no engine and no network, and J-PV-02 expects a pushed image: the pins step is a gate step with a builder and a registry, not a journey. Smallest proposal: J-PV-02 reads the pins file named by the gate; the build and push belong to the gate (done here); say that the builder may be engine-less (`podman build --timestamp 0` is in the Containerfile comment only). (c) `sidecarImage.test.use` names `rewrite-timestamp` (premise U15): not available in the host Podman here, not needed by the engine-less builder. *SD-10.* J-PV-30 "a corrupted `SHA256SUMS`": the publish step writes `SHA256SUMS` from the files, so a corrupted source copy of it is overwritten; the host script corrupts the pins digest of an executable instead (same error code, `install.sh` compares it with the shipped `SHA256SUMS`), and the rig corrupts `SHA256SUMS` of the staged package.

**Lessons of V1-12 applied.**
- *CFG-045 (settings-and-logging@v2).* The preview Feature, its four executables, the Yazi and Vim files and `examples/preview` place no `AIBOX_*` name in any environment (the Feature has no `containerEnv`, no profile.d file; the executables set none; the only `AIBOX_` names there are the installer's own `AIBOX_FEATURE_*` and the test seam `AIBOX_PREVIEW_PINS_FILE`, which are variables of the script, not exported). The scan of `internal/settings/cfg045_test.go` now reads these areas and also Compose `environment:` blocks, Vim `let $NAME` and Lua `setenv`; `TestCFG045PreviewFeatureEnvironmentsHoldNoUnregisteredName` (areas) and `TestCFG045ScannerSeesComposeVimAndLua` (the scanner is not blind to the three kinds). In the rig the real `aibox refresh` runs in the container that the Feature created and succeeds.
- *Markers of the real installer.* `aibox refresh` read the real Yazi 26.9.1 wrongly: its `--version` is a block whose first line is `Yazi`, the marker observer took that line and refused every workspace ("yazi is installed at \"Yazi\", but its pin is \"26.9.1\""). Found only by running the real program in the rig; fixed in `internal/terminal/refresh/marker.go` (the version token, as the preview part reads it), with a test of the block and a test that feeds the marker that `install.sh` of this Feature writes (kinds `executable`, `data`, `debian-package`; the preview part ignores `items`). The kinds of the terminal marker were the V1-12 fix.
- *Host script against the real product.* `scripts/verify-v1-13-host-rig.sh` (precedent `verify-v1-12-host-rig.sh`) builds the release binaries and the staged packages, installs the real `workspace/preview` (its `install.sh`, the committed pins) and the files and marker of `workspace/terminal` (as in V1-12; its Yazi item is 26.9.1), real tmux, the real Yazi of the gate image, user `aibox` without sudo, and runs the host script's own methods `j30` and `j38` in rootless Podman (no nested engine: Podman of the host). The product passes J-PV-30 (15 checks) and J-PV-38 (6 checks; `incomplete`: the rendering, TeX and browser steps need the catalog tools and the sidecar, a named gap). Six single-defect variants each fail their named check and nothing else that is expected to pass (Vim block twice, marker without `yaziPin`, a file below `~/.config/yazi`, another version of `aibox-tex`, an asset changed after the install, another Yazi than the pin). Defects of the host script found by the rig: check names with `_` (the evidence schema refuses them: every version check threw), a corrupted `SHA256SUMS` that the staging overwrites (SD-10), `aibox refresh` run on the host (refused outside a container, exit 4) instead of in the workspace, `data.generationId` that the result does not have, and a result validator that cannot resolve `$ref` (the V1-11 validator can). J-PV-38 now also checks that the generation's `yazi/` is byte-identical to the asset root, that nothing is below `~/.config/yazi`, and that a definition that selects the Feature before its marker exists gets `rebuildRequired` true and no part.

**Gate runs of integration run 2** (image `localhost/aibox-docs-build:v113`, id `0c18f1ed601e`, `ACCEPTANCE_JOBS=3`, `GOFLAGS=-p=3`, clean committed tree; logs `logs/v113-int2-gate1-*.log`, `logs/v113-int2-gate2-*.log`):
1. Candidate `b2e17225`: everything before the acceptance suite passed (spec freeze, gofmt, vet, tests, race, pvtest, dependency families, both builds twice, digests step: committed `pins.json` equals the run's digests and the pushed image digest `sha256:88ccdc5d…7d2b`). Acceptance 21 of 23: **J-PV-23** (33 checks: the V1-11 harness pins and prints Yazi 25.5.31, the Feature pins 26.9.1, so the harness skipped every compatible case; PV-R25) and **J-PV-18** (one run in six on an idle host, empty server log after the kill; PV-R26). Both fixed in the suite without changing an expectation (`241ae7a0`); J-PV-18 then passed 14 of 14.
2. Candidate `241ae7a0`: the V1-13 part is green: acceptance **23 of 23** (J-PV-02 against the filled pins, J-PV-23 with the V1-12 seam), then the chained V1-12 gate: **47 of 48**. **J-TH-01 fails and the run stops there** (`set -e`), so the v0 check and `evidence.json` did not run. Cause: `check-specs --base origin/main` now reports 170 errors (environment-lifecycle@v2 88 and harness-state@v2 3, the known upstream ones, and **workspace-review@v2 79**) because `origin/main` moved on after this branch's base: V1-12 was squash-merged (#572) and workspace-review@v2 was frozen (#571). The V1-12 suite lets only the two upstream specs through (TH-R17). This is not a defect of V1-13 or of V1-12's code; it cannot be fixed on this branch without merging current `main` into it (not done: V1-12 arrives there as one squash commit, so the merge would conflict widely, and it was not asked for). Not rerun: the cause is deterministic.
**Needed from the integration owner:** bring the branch to the current `main` (or run the gate against the `origin/main` of its base), then rerun `scripts/verify-v1-13.sh` once.

## 2026-12-20 Verification round 1: findings, fixes, proofs

Every blocking and major finding has a permanent test in `tests/acceptance/v1-13/pv13/hardening.py` (run by the journey named in the table, with the **release** build of the product, never the `pvtest` seams) and a negative control in the same test (the unsafe act done by plain git, raw tmux, a plain directory ...). Every fix also has a mutant in `tests/acceptance/v1-13/mutants/run_mutants.py` (`R-*`) that the test catches.

| Finding | Fix | Proof (journey, case) |
|---|---|---|
| B1 git runs hostile repository configuration | `internal/preview/gitsafe.go`: configuration read as text, an allowlist of keys, owner checks, fixed environment; Yazi keys and plugin call `aibox-preview git-status` | J-PV-08, J-PV-09: four hostile repositories (fsmonitor, filter, include.path, info/attributes) and real Yazi |
| B2 tmux format injection by a directory name | `escapeTmuxFormat`, real path of a link | J-PV-10 real tmux with a pty client (also A19) |
| B3, M4 descendants survive | `internal/procctl` (pipe wait delay, `KillDescendants`, subreaper), used by preview and tex | J-PV-06, J-PV-15 |
| B4 host script and rig | J-PV-31 to J-PV-37 run the product's real functions; the rig runs J-PV-30 to J-PV-38 | rig, see below |
| M1 to M3, M5 to M8 (tex, preview) | locks, link-safe atomic writes, regular-file reads, `--deep` clean confined, compose checks, per-render `tmp/<renderId>` | J-PV-15, J-PV-05 |
| M9, M10, M11, M12, M13 | option allowlist; pixel bounds; sanitizer on every path (view, tree, Compose name, server log); manifest read as a regular file; strict Yazi version | J-PV-04, 05, 15, 18, 23; Go unit tests |
| m1 to m9 | see the commits; m3 J-PV-15 (deleted include), m8 J-PV-05 (limit that cannot be set), m5 server fixtures v60 to v64 | |

Mutants: 48 `R-*` mutants. The first full run caught 27 of 29 and let two survive (R-M3 shared render directory, R-M11 path sanitizer); both got a sharper test (eight distinct renderer directories; a Compose file named with an escape and a bell) and are caught.

**Rig (B4).** `scripts/verify-v1-13-host-rig.sh` runs J-PV-30 to J-PV-38 in rootless Podman against real executables with Debian stand-ins for catalog tools (sqlite3, 7z, poppler, chafa, rsvg-convert, latexmk with pdflatex and lualatex). Each journey passes on the correct product and fails for one defect each (`VARIANTS`). Named gaps (`GAP_CHECKS`, result `incomplete`, never `passed`): no ffmpeg, glow, bat, resvg (J-PV-31); no tectonic Feature (J-PV-35); no port publishing under rootless Podman here, no second address, no aibox CLI or Dev Container engine, no human or port-forwarding client (J-PV-36, J-PV-37).

**Spec points for the integration owner.** (1) The chafa text-mode step has no pixel check in the contract. (2) The v1 text says `image/Containerfile`; the file is `share/image/Containerfile`. (3) tectonic is an engine but no catalog Feature installs it. (4) The pinned sidecar digest is the OCI index digest of `preview-image.py`; a single-architecture `docker build` push cannot equal it. (5) Yazi version rule and `checkedArchitectures` of pins (vim is checked on arm64 only).

## 2026-12-20 Verification round 2: findings, fixes, proofs

Source: `reviews/v113-verify-r2.md` (F1 to F19). The specification question of the round is answered in `workspace-preview@v3` (decisions of the integration owner, delegated approval of 2026-12-04; `spec/workspace-preview/v3/CHANGES.md`). Tests first: each fix has a test that failed on the code before it.

| Finding | Fix | Test |
| --- | --- | --- |
| F1 older processes signalled | `procctl.MarkBaseline` records the descendants (pid and start time) before the first child; `KillDescendants` never signals them, nor anything below them, and re-checks the start time before each signal; the mains call it next to `SetSubreaper` | `internal/procctl/baseline_test.go` (`TestProcessesThatExistedBeforeTheFirstChildSurvive`, `TestAProcessIsIdentifiedByIdAndStartTime`) |
| F2 build order | `Contract.Build` builds in the order of the names given, a repeated name once at its first place | `TestBuildOrderIsTheOrderGiven` (two documents in reverse order, a repeated name, no names) |
| F3 view and watch | `view` and `watch` handle SIGTERM, SIGHUP and SIGINT: the renderer and the pager are stopped, `tmp/view-<pid>` and `tmp/watch-<pid>` are removed, `view` exits 128+n, `watch` 0 | `pv13/round2.py` `preview_round2` (F3, X5; real signals, pid files prove that the tools started) |
| F4 two false sentences | `yazi.md` no longer says that git runs without the global configuration (it says that it does read it, and why a filter of the user's own runs); `preview.md` says that without the socket filter the renderer runs without it and carries the finding | docs gate (`scripts/gen-preview-docs.py check`) |
| F5 host script J-PV-36 | manifest `aibox.preview-site/v1` with one document; checks that `/document.pdf` and `/` are served; the first container uses 8765, a second project with the same port fails and one with 18765 starts and serves; a build while connected (host replaces the PDF, a second `revision` event arrives); gaps named for the write through the mount (no shell in the image) and for the request from the workspace container (no Compose network in the script's sidecar) | `scripts/verify-v1-13-host.py --selftest`; rig: the new check ids are in `GAP_CHECKS` of J-PV-36 where the published port cannot be reached |
| F6 mutants | seven new tests, mutants `R2-X2` to `R2-X14` and `R2-F3` in `tests/acceptance/v1-13/mutants/run_mutants.py`; the m4 test now fakes `mutool` and checks that it started | `pv13/round2.py`, `pv13/hardening.py` (m4); Go: `gitsafe_test.go`, `gitsafe_pvtest_test.go` |
| F7 Yazi version | the preview part reads the version with `ParseYaziVersion` (TW-290); the strict reader and its fixtures are gone | `TestPreviewPartReadsTheYaziVersionByTheRuleOfTheTerminalWorkspace` |
| F8 ordinary repositories | `DecideGit` rewritten to the v3 contract: `gitdir:` links, `commondir`, `config.worktree`, families of the allowlist, `--git-dir`/`--work-tree`, `GIT_COMMON_DIR`; `core.fsmonitor` and `core.hooksPath` are allowed because `-c` overrides them | 72 goldens through real directory trees; real clones (shallow, partial), linked worktree, submodule, sparse checkout, tool keys; marker tests with negative controls |
| F9 tmux style directories | a run of `#` before `[` is not doubled | `TestEscapeTmuxFormat`; real tmux in `round2.py` `tmux_round2` |
| F10 pruned watch directory | `watch` makes its directory before every render | `round2.py` (F10) |
| F11 JPEG `FF 00` | `FF 00` is skipped like a non-marker | `TestJpegFF00AfterSOIDoesNotHideTheHeader` |
| F12 control bytes | the option text of `aibox-tex`, the editor name and every `ExitError` message are sanitized | `round2.py` (F12) |
| F13 manifest through a linked directory | `<root>/preview` is opened with `O_NOFOLLOW|O_DIRECTORY`, the manifest with `openat` | `TestManifestIsNotReadThroughALinkedPreviewDirectory` |
| F14 silent watch and preview | both print `aibox-tex: cache_unavailable`; `watch` emits the finding | `TestWatchWithAnUnusableCacheSaysSo` |
| F15 lock | the wait counts against `--timeout`, one line after 2 s, `timeout` status and finding when the budget is spent, no stage and no engine; `clean` takes the lock of each selected document (30 s) and does not clean one it did not get | `TestBuildWaitForTheLockCountsAgainstTheTimeout`, `TestBuildWaitUnderTwoSecondsSaysNothingAndTheEngineGetsTheRest`, `TestCleanDoesNotCleanADocumentThatIsLocked` |
| F16 foreign PID namespace | the scan and the baseline are made only where `/proc/self` names the process's own pid | `TestNoScanWhereProcIsNotTheOwnNamespace`, `TestRealPrivatePidNamespaceWithHostProc` |
| F17 `latex-preview: null` | an empty service is analysed as a service without restrictions | `TestEmptyPreviewServiceIsAnalysedAsAServiceWithNoRestrictions` |
| F18 temporary cache name | `os.CreateTemp` in the entry directory | `TestStoreImageUsesAnExclusiveTemporaryName` |
| F19 config parser | the Go parser is a token parser like git's `config.c`; fuzz against `git config --list` | `TestParseConfigKeysAgreesWithGit` (600 random files); the Python reference was fuzzed 3 x 3000 files |

**Known limits after round 2.** A child that a process of the baseline starts later (after the baseline was taken) cannot be told from the engine's own and is not stopped; where `/proc` is not the own PID namespace nothing is scanned. The host script cannot write through the mount from the service nor request from the workspace container (named gaps). `tests/acceptance/v1-13/unit` has two failures that exist before round 2 (`test_argv_equal_can_fail`, `test_summary_is_partial...`, also at `671a9231d`).

**Proofs of round 2** (clean committed tree `e32a4936`, gate image `v113`): `go vet ./...` (also with `-tags pvtest`), `go test ./...`, the pvtest tests of the changed packages and `go test -race` pass; acceptance J-PV-01 to J-PV-23 **23 of 23** (an earlier run on the same code had three timing failures under load, J-PV-10 and J-PV-19, and one environment failure, the stale generated skill views of `standards.py check`, fixed by `standards.py sync`); J-TW-29 passes; `scripts/verify-v1-19.sh` passes. Mutants of round 2: `R2-X2`, `X3`, `X4`, `X5`, `X8`, `X11`, `X14`, `F3`, `F9`, `F10`, `F13` and the changed `R-B2`, `R-M12` are all caught. Not run: `scripts/verify-v1-13.sh` (needs the tag of v3), the host journeys. `workspace-preview@v3` is a draft on the new layout (basis `architecture@v1`, still a draft): the suite accepts a draft without `FREEZE.sha256` and ignores the one expected basis error of `check-specs`.

## 2026-12-20 Open work

- Host journeys on a real Docker host: the rig covers the runnable parts; the named gaps above remain (tool Features, TeX Live with tectonic, browser, port forwarding, `aibox up` approval).
- A SIGKILL of `aibox-preview` or `aibox-tex` cannot clean up: a descendant that started its own session may survive (documented).
- `aibox-tex` text output of `check` and `list` is a plain listing; the suite may pin more of its wording.
- The third-party pins of `workspace/terminal` stay unverified (not this phase).

## 2026-12-31 Vim on the starter snapshot, sidecar

- **Built executables.** The digest of `aibox-tex` on `main` is older than its source, so the installer refuses the packaged Feature. The release-flow change (pull request 626) renews all built digests for Go 1.27.5 and carries that correction.
- **Open: vim.** The pin `2:9.1.1230-2+deb13u2` is not in the starter snapshot 20261028T000000Z, whose candidate is `2:9.1.1230-2`. On the starters the Feature therefore stops with `AIBOX_FEATURE_PACKAGE_UNAVAILABLE`; on the current Debian indexes it installs (linux/amd64). Either the starters move to a newer snapshot or the pin goes back. The snapshot 20261230T000000Z offers every version that the starters, tmux and vim pin, for amd64 and arm64. Moving needs a new version of v0-migration, though: MG-043 copies the starter Dockerfile byte for byte, and the frozen goldens of v0-migration@v1 hold its content and its SHA-256 (four cases of `TestGoldenPlansAndOutputsMatchByteForByte` and 11 checks of `check-v0-migration-fixtures.py` fail in a trial).
- **Sidecar.** `preview-sidecar-image-release` stays `unverified` until the image is published. With Go 1.27.0 the image index built twice equals the test pin of `main`; Go 1.27.5 changes it (pull request 626). After the publication read the digest back from ghcr.io, compare it, then set the entry and replace the zero digest of the Compose recipe.
