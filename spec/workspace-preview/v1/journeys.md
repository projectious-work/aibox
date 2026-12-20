# Workspace preview: acceptance journeys

Normative. `interfaces.json` and the schemas prevail over this file. Journeys come in two kinds:

- **Offline** journeys (J-PV-01 to J-PV-23) run in the gate image (`localhost/aibox-docs-build:go1.27.0`) from a clean checkout with the built executables of `workspace/preview`, their `pvtest` test builds (the seams of `executables.testSeams`), and fake `glow`, `bat`, `chafa`, `resvg`, `rsvg-convert`, `gs`, `pdftoppm`, `mutool`, `pdftotext`, `ffmpeg`, `ffprobe`, `7z`, `csvlook`, `in2csv`, `sqlite3`, `timg`, `latexmk`, `lualatex`, `pdflatex`, `xelatex`, `tectonic`, `tmux`, `less` and `vim` executables that answer from case files and log every argument vector, environment and working directory. A fake that receives an argument vector outside its case fails the journey. They need no container engine, no network, no display and no TeX Live.
- **Host** journeys (J-PV-30 to J-PV-38) run on a disposable `linux/amd64` Docker host that a human confirms (Q7), with the pinned Dev Container CLI of native-starters@v1, native `docker`, the Feature test registry of `tool-catalog@v1` (`localhost:5000/aibox-features`, published with `scripts/v1-05-features.sh publish`, extended for `workspace/preview`) and the real tools of the catalog Features. Evidence follows `schemas/host-evidence.schema.json` and holds booleans, digests, counts, versions and fixed identifiers only (PV-228).

## Common setup (offline)

- `P` is a copy of `fixtures/project/` (or a case file) in a new temporary directory. Home, state, cache and environment of every run are temporary; no developer settings, credentials or network are used.
- Case files and goldens are compared as canonical JSON. A canary string `PV-CANARY-<random>` is generated per run, placed in file contents, file names, the environment and the clipboard payload, and scanned for in every log, result, error text and file that the specification says must not hold content.
- The source and home trees are hashed before and after each run (`PV-055`).

## Journeys

### J-PV-01: Contract coherence

- **Kind:** offline.
- **Covers:** PV-001, PV-225, PV-226, PV-227.
- **Steps:** Run `uv run --script scripts/spec/check-preview-fixtures.py check`, `python3 .standards/standards.py check`, `python3 .standards/standards.py check-specs --base origin/main` and `node scripts/spec/validate.mjs`. Search the specification, fixtures and reference model for product-specific names.
- **Expected:** Every schema is a valid Draft 2020-12 schema with `$id` of the form `https://github.com/projectious-work/aibox/blob/main/spec/workspace-preview/v2/schemas/<name>`. Every `valid` fixture validates and every `invalid` fixture is rejected. Every golden equals the output of `scripts/spec/workspace_preview_reference.py`. Requirements and journeys cite each other with no orphan on either side; each `v0Disposition` row cites existing requirements and every `v0Inventory` source has a row; `fixtures/INDEX.json` lists exactly the files on disk. `check-specs` reports no error for a path under `spec/workspace-preview/` (the 91 errors of environment-lifecycle@v2 and harness-state@v2 are upstream defects) and the other checks pass. The search finds no processkit-specific, harness-specific or product-specific name beyond the generic tools.

### J-PV-02: Feature package, pins and static install checks

- **Kind:** offline.
- **Covers:** PV-002, PV-003, PV-006, PV-007, PV-008, PV-009, PV-010, PV-011, PV-012, PV-135.
- **Steps:** On a clean checkout with the built executables and the Feature source: validate `pins.json` against `schemas/pins.schema.json` and the invalid pins fixtures; read `devcontainer-feature.json`; run the static checks of `install.sh` (unsupported target `debian-12` and `alpine`, corrupted `SHA256SUMS`, missing entry) in a scratch root with fake `dpkg`, `apt-get` and `/etc/os-release`; build each executable twice for each architecture; list the symbolic links. Statically check `image/Containerfile` (`FROM scratch`, one `COPY`, no `RUN`, `USER 65532:65532`, entrypoint `aibox-pdf-server`), the assets of `feature.assets` against `yaziRules` (regular files only, none executable, at most 64 files and 1 MiB, every file in `SHA256SUMS`), and that `install.sh` writes nothing under a home directory and no `/etc/profile.d` file. Validate the invalid pins fixtures for `yaziPin` (`v25.5.31`, `25.5.31 (a1b2c3d)`, null on a verified item, absent). Record the rebuilt gate image ID of `feature.gateImage` in the dev note.
- **Expected:** The manifest declares the option `version` only and none of `feature.forbiddenMetadata`, no `dependsOn`, no `requires` on tool Features, and `installsAfter` `workspace/terminal`. The valid pins file validates and each invalid one is rejected. The installer fails with `AIBOX_FEATURE_UNSUPPORTED_TARGET` before any change for an unsupported target and with `AIBOX_FEATURE_VERIFICATION_FAILED` for a corrupted or missing checksum. The installed path list equals `feature.installs`, the aliases are symbolic links of `executables.aliases`, `install.sh` and the Feature source contain no `curl`, `wget` or `git clone` and the only package installed is `vim`, and the two builds of each executable are byte-identical. `aibox-tex build` and `aibox-preview --version` print the Feature version. The pins file has eight items; every item is `verified` except `preview-sidecar-image-release`, and a copy with another unverified item is refused by the gate. The `yazi/` tree satisfies `yaziRules`; the marker holds `assetRoot` and `yaziPin`.

### J-PV-03: Format matrix and classification

- **Kind:** offline.
- **Covers:** PV-030, PV-031, PV-043.
- **Steps:** Run `aibox-preview formats --format json`. Classify every case of `fixtures/matrix/classification.json` (name, first bytes, kind of path) with the `pvtest` build.
- **Expected:** The matrix output equals `fixtures/matrix/formats.golden.json`. Every classification equals its golden: extensions in any case and `tar.gz`; a `.png` that holds a ZIP header is `binary` with `magic_mismatch`; a `.db` without the SQLite signature is `binary` with `magic_mismatch`; a `.rar` and a `.docx` are `binary` with `unsupported_format`; an extensionless UTF-8 file is `text`; an extensionless file with a NUL is `binary`; a directory is `directory`.

### J-PV-04: Render chains with fake tools

- **Kind:** offline.
- **Covers:** PV-006, PV-033, PV-034, PV-035, PV-036, PV-039, PV-040, PV-041, PV-042, PV-043, PV-044, PV-045, PV-046, PV-047, PV-048, PV-049, PV-098.
- **Steps:** For every case of `fixtures/matrix/render-cases.json` run `aibox-preview render CASEFILE --format json` with the `pvtest` build, a fake `PATH` that holds only the fake tools of the case (each logs its argument vector and answers from the case) and the case's width, height, page and mode. Validate each result against `schemas/preview-result.schema.json`.
- **Expected:** Each result equals the golden of `fixtures/matrix/render-cases.golden.json`: status, previewer, tool, fallbackLevel, output kind, executed argument vector with placeholders resolved, and the sorted findings. Cases cover every format with the first tool present, with the first tool missing, with every tool missing (card or text head), a failing tool, a timing-out tool, `--page 3` for a PDF, `--mode text` for a PNG with and without `chafa`, a spreadsheet pipe, the SQLite query, and the video and audio chains with the `-protocol_whitelist file` argument. A fake that receives an argument vector outside its case fails the journey. `tool_missing` findings name the Feature of `formats[].chain[].feature`. Every `bat` argument vector holds `--theme=ansi`.

### J-PV-05: Bounds, output caps and sanitizing

- **Kind:** offline.
- **Covers:** PV-037, PV-038, PV-045, PV-059.
- **Steps:** Run the size cases of `fixtures/matrix/render-cases.json`, the output cap cases of `fixtures/matrix/bounds-cases.json` (a tool that prints 10 MiB, a 5000-line output, a 3000-column line) and the cases of `fixtures/sanitizer/cases.json` through `aibox-preview render` and `aibox-preview view`.
- **Expected:** A file above its format's bound starts no renderer and gives `input_too_large` with the text head or the card. Output is cut at the byte and line caps with `output_truncated`, and a tool that writes beyond the cap is killed. Sanitizer outputs equal the goldens: ESC `]52;c;` clipboard writes, OSC 8 hyperlinks, OSC title changes, DCS, CSI cursor moves, C1 controls and CR are removed or replaced in class `data`, and only SGR survives in class `sgr`.

### J-PV-06: Sandbox of renderers

- **Kind:** offline.
- **Covers:** PV-009, PV-049, PV-050, PV-051, PV-052, PV-053, PV-054, PV-062.
- **Steps:** With the `pvtest` build and a fake renderer that records its environment, working directory, standard input, session id, resource limits, children and the socket calls it attempts, run `aibox-preview render` for one case per format. Add a fake that sleeps 30 s and forks a child, a fake that ignores SIGTERM, a fake that tries to create an `AF_INET` socket and an `AF_UNIX` socket, and a case whose file name is `-rf`, `a b`, `a;b`, a name with a newline and a name of 300 bytes. Run `aibox-preview check` and a render with `PV_TEST_SECCOMP` set to ok and to fail. Run `aibox-preview`, `aibox-tex` and `aibox-copy` under `strace -f -e trace=socket,connect` of the gate image (and read `PV_TEST_CONNECT_LOG`). Add a fake that attempts `io_uring_setup` and one that attempts an x32-ABI `socket` call, and run every case of `fixtures/sandbox/filter-cases.json` through the filter (a test program that issues the call in a child process).
- **Expected:** Every renderer is started through `sandbox-exec` and then `execve` (no shell in the record), with the environment of `sandbox.environment.set` and nothing else (proxy, `DISPLAY`, `SSH_AUTH_SOCK`, `AIBOX_*` and `GH_*` variables are absent from the record), standard input `/dev/null`, the working directory below the cache, its own session, and the limits of `sandbox.rlimits`. The file argument is always absolute. With the filter installed the fake's `AF_INET` socket call fails with EPERM and its `AF_UNIX` call succeeds; with `PV_TEST_SECCOMP=fail` the render still succeeds, carries `sandbox_network_filter_unavailable`, and `check` reports it exactly once. The sleeping fake and its child are gone after the timeout plus one second and `timeout` is reported; the fake that ignores SIGTERM is killed. Hostile names are passed as one argument and never as an option. The strace output and the connect log of `aibox-preview`, `aibox-tex` and `aibox-copy` hold no `socket` call of a family other than AF_UNIX and no `connect`. No standard error text contains file content. The filter decisions equal `fixtures/sandbox/filter-cases.golden.json`: the `io_uring_*` calls and every x32 call number fail with EPERM, AF_UNIX stays allowed and another architecture is killed.

### J-PV-07: Write confinement and cache

- **Kind:** offline.
- **Covers:** PV-055, PV-056, PV-057, PV-127.
- **Steps:** Hash the file tree of a scratch home, a scratch workspace and the source file's directory before and after `aibox-preview render` for every format, `view`, `tree`, `cache prune` and an `aibox-tex build` of the fixture project. Then make the cache root a symbolic link, then a directory owned by another user (seam), then fill it above the bounds.
- **Expected:** The only paths that changed are below `sandbox.cache.root` (and, for `aibox-tex`, below `<cache_dir>`); the source file and the rest of home and workspace are byte-identical. Cache directories have mode 0700 and files 0600, names follow the key formula and no temporary name remains. With a symbolic-link or foreign root `cache_unavailable` is reported, nothing is written there, a text render still works and an image render is a card. A filled cache is pruned to at most 268435456 bytes and 2000 entries, oldest first, and `cache clear` removes only the root's content.

### J-PV-08: Hostile-file corpus

- **Kind:** offline.
- **Covers:** PV-031, PV-039, PV-042, PV-044, PV-047, PV-048, PV-050, PV-058, PV-059, PV-060.
- **Steps:** Render every file of the hostile corpus that the test track generates in its own test tree (never below `fixtures/` and never as a binary over 1 MiB in the specification): a FIFO, a symbolic link loop, a symbolic link to `/etc/passwd`, a PNG that is a ZIP, an SVG with `<script>`, an external `href` to `file:///etc/passwd` and to `http://127.0.0.1:<port>/`, a CSV with ESC sequences in cells, a SQLite file with a malicious view and a trigger, an archive with `../` and absolute entry names and a bomb header, a playlist file named `.mp4` that lists an `http://` URL, a PDF with JavaScript and a launch action, a notebook with a cell that would write a file, a spreadsheet with a macro name, a name `$(touch pwned).md`.
- **Expected:** No file named by an entry or by a name appears anywhere; the loopback listener records no connection; `pwned` is not created; the FIFO is refused with exit 4 and was never opened; the loop is refused; the link to `/etc/passwd` is rendered as text of the target (the link is followed as a read, as Yazi does) and nothing is written; the PNG that is a ZIP is a `binary` card with `magic_mismatch`; the SVG renders without running the script or reading the `href` resources; terminal escapes from cells and names are sanitized; archive entries are listed and never extracted; each result is `rendered`, `fallback` or `card` and `aibox-preview` exits 0 (or 4 for the refused ones) within the time bounds.

### J-PV-09: Yazi assets, plugins and harness

- **Kind:** offline.
- **Covers:** PV-032, PV-061, PV-070, PV-071, PV-072, PV-073, PV-074, PV-079.
- **Steps:** Verify the asset tree `<assetRoot>yazi/` and `SHA256SUMS` against `feature.assets.yaziRules` (with the seam `AIBOX_TEST_TW_PREVIEW_MARKER_ROOT` of terminal-workspace@v2). Parse `yazi.toml`, `keymap.toml` and `init.lua`. Run every plugin of `yazi.plugins` with `lua5.4` and `fixtures/yazi/harness/yazi-stub.lua` over the cases of `fixtures/yazi/harness/cases.json`, including a helper that exits 3, prints garbage, crashes and times out. Run `aibox-preview check` with and without a fake `yazi`. Search the install script and the executables for writes below a home directory.
- **Expected:** The written `yazi.toml` equals `yazi.settings`, `fetchers` and the previewer rows of `fixtures/yazi/previewers.golden.json`; `removedPlugins` do not exist; every file is in `SHA256SUMS` and no asset is a link or executable. Each plugin runs against the stub using only the API names that the stub defines and produces the recorded calls; the plugin calls the helper with an argument vector and shows the card `preview failed` for each failing helper. `check` reports `yazi_absent` only where Yazi is missing. No command of this phase writes a file under a home directory; no `git` argument that writes is used and `GIT_OPTIONAL_LOCKS=0` is set. The asset tree meets `yaziRules`: files owned by root, mode 0644, at most 64 files of at most 1048576 bytes, none named `yazi/theme.toml`.

### J-PV-10: Preview controls and helpers

- **Kind:** offline.
- **Covers:** PV-041, PV-071, PV-072, PV-075, PV-076, PV-077, PV-078.
- **Steps:** Parse `keymap.toml` against `fixtures/yazi/keymap.golden.json`. Run `aibox-preview edit FILE` with and without `TMUX` and a fake `tmux` that records its argument vector, with file names `a b`, `a;b`, `$(touch pwned)` and a name starting with `-`, `aibox-preview tree` on a fixture tree (with an unreadable directory and a symbolic link), and the option-flag toggles through the plugin harness.
- **Expected:** The keymap holds exactly the 25 bindings with their descriptions, `J` and `K` seek by 5, and the keys `g s` and `g c` set `GIT_OPTIONAL_LOCKS=0`. `edit` calls `tmux display-popup -E -w 100% -h 100% -d <dir> <editor> <file>` inside tmux with the editor and the file as separate arguments (the recorded vector holds no shell string and `pwned` is never created) and `exec`s `${EDITOR:-vim}` otherwise. `tree` prints the header and rows of `yazi.treeFormat` with directory totals, does not follow the link, skips the unreadable directory with a message on standard error, and prints `... truncated` after 20000 rows. Toggling `numbers` and `wrap` creates and removes the flag files of `yazi.optionFlags` and nothing else. `--mode text` of `w h` returns text for a PDF, SVG and EPS case.

### J-PV-11: Vim configuration

- **Kind:** offline.
- **Covers:** PV-090, PV-091, PV-095, PV-097, PV-098.
- **Steps:** Run `vim -es -N -u /etc/vim/vimrc` (or the scratch `vimrc.local`) with the installed `aibox.vim` and read each option, mapping, autocommand and variable of `vim`; re-run the installer's block edit on a `vimrc.local` that has other content, that has the block, and that is absent; start vim with a user `~/.vimrc` that sets `tabstop=8`; yank with a fake `aibox-copy` that fails with exit 3 and with exit 4. The gate image carries `vim` (`feature.gateImage`). Run Vim with `XDG_CONFIG_HOME` pointing at a scratch tree whose `generated/current/theme/selection.json` is each case of `fixtures/vim/background-cases.json` (and absent), and read `&background`; repeat with a user `~/.vimrc` that sets `background=light`.
- **Expected:** Every option and mapping of `vim` is effective and none of the `excluded` lines exists. The block is added once, replaced in place and leaves other content byte-identical. The user's `tabstop=8` wins. The yank stays in the register for every exit code; exit 3 shows one warning line, exit 4 shows none. `&background` equals `fixtures/vim/background-cases.golden.json` for each case (`dark` for every file that is absent, invalid or of another value), `colors_name` is unset, and the user's `~/.vimrc` wins.

### J-PV-12: aibox-copy

- **Kind:** offline.
- **Covers:** PV-092, PV-093, PV-094.
- **Steps:** Run every case of `fixtures/clipboard/cases.json` with the `pvtest` build (terminal device and `tmux` replaced by recorders): payloads of 0, 1, 74999, 75000 and 75001 bytes, binary and multi-byte text, `TMUX` set and unset, a terminal present and absent, `tmux` failing.
- **Expected:** Each case's recorded destinations, sequences and exit code equal the golden: inside tmux with a working `tmux`, only the tmux buffer is loaded (`tmux load-buffer -w -`) and nothing is written to the terminal; where `tmux` is absent or fails and a terminal exists, the DCS-wrapped form with doubled ESC is written; without `TMUX` the direct sequence `ESC ] 52 ; c ; <base64> BEL` is written; nothing is written to standard output or standard error on success; nothing is sent for an empty payload (exit 0) and for an oversized one (exit 3 with `payload_too_large`); `--max-bytes 80000` exits 2; exit 4 is `no_destination` when neither destination exists and `destination_failed` when `tmux` failed and there is no terminal. No `?` query, no `xclip`, `xsel`, `pbcopy`, `wl-copy` and no read of `DISPLAY` or `WAYLAND_DISPLAY` is ever recorded.

### J-PV-13: Standalone viewers and watch

- **Kind:** offline.
- **Covers:** PV-110, PV-111, PV-112.
- **Steps:** Run `aibox-preview view` in each mode and on each v0 alias with fake `glow`, `bat`, `chafa`, `less`; run `aibox-preview watch FILE --once` and a watch loop (test clock) on a fake PDF that is rewritten, rewritten partially and left unreadable, with fake `mutool`, `timg`, `resvg`, `gs`; run with a tool missing; send SIGINT; run on a `.txt`.
- **Expected:** `view` writes the chains and pager of `viewers.view`, accepts the v0 aliases, exits 2, 4 and 0 as stated and prints only sanitized text. `watch --once` renders once; the loop re-renders only after two stable polls, prints `waiting for a readable file...` for the unreadable file, exits 3 with Feature ids before any output where a tool is missing, exits 2 for another format, and removes its temporary directory on exit and SIGINT.

### J-PV-14: LaTeX configuration

- **Kind:** offline.
- **Covers:** PV-120, PV-121, PV-122, PV-129, PV-133.
- **Steps:** Validate every file of `fixtures/latex/valid` and `fixtures/latex/invalid` with `aibox-tex list --project` on a scratch project, through the definition's JSONC; add the configuration with `preview.port` and with a document without `name`. Run the cases of `fixtures/latex/invalid-cases.json` that name forbidden options (`-e`, `-r`, `-latex=`, `-pdflatex=`, `-lualatex=`, `-xelatex=`, `-norc`, `-usepretex`) and a case with `-shell-escape`.
- **Expected:** Valid configurations (two documents; a single document; defaults only; tectonic; a document with an explicit `output_dir`) give the normalized documents of `fixtures/latex/normalized.golden.json`. Each invalid file gives exit 4, `latex_config_invalid` and exactly the expected sorted rule identifiers (every rule of `latex.validation.rules` is exercised, including the shared default of v0, nested output directories, `..`, an absolute path, an option `-outdir=x`, and `preview.port`). Nothing is written. `list --format json` is deterministic and no file of the project root, in particular `AGENTS.md`, is written. Options with `-shell-escape` give `shell_escape_enabled`. Each forbidden option gives `option_forbidden`; `-shell-escape` is accepted and reported as `shell_escape_enabled`; `plans.golden.json` holds `-no-shell-escape` for every latexmk plan without it.

### J-PV-15: LaTeX build with fake engines

- **Kind:** offline.
- **Covers:** PV-122, PV-123, PV-124, PV-125, PV-126, PV-127, PV-129, PV-134, PV-135, PV-180.
- **Steps:** Build the fixture project (two documents, `pdflatex`, then `lualatex`, then `xelatex`, then `tectonic`) with the `pvtest` build, a fake `latexmk` and fake engines that record argument vector, environment and working directory, write a stage PDF or fail or sleep. Run `build`, `build overview`, `build nope`, `build` with one failing document, with a timeout (`--timeout 10` and a fake that sleeps), with a missing source, with a damaged PDF (no `%%EOF`), and `logs`.
- **Expected:** Argument vectors, environment and working directory equal `fixtures/latex/plans.golden.json` for each engine. Documents build sequentially in definition order and a failure does not stop the next. A success publishes `<output_dir>/<name>.pdf` atomically and writes the manifest of `schemas/preview-site.schema.json`; a damaged PDF is not published. A failure or timeout leaves the earlier PDF, manifest and last-good entry byte-identical, kills the engine's process group, and records status `failed` or `timeout`. Logs and state follow `latex.files` (modes, cap with the truncation marker, overwritten per attempt). Exit codes follow `latex.build.exit` (an unknown name is 4, a missing source is 1 with the status `missing_source`). `--format json` validates against `schemas/tex-result.schema.json`. `aibox-latex-build` behaves as `aibox-tex build`. `logs` prints sanitized tail lines. No file outside `<cache_dir>` changes. A tectonic plan holds `--only-cached`; a latexmk plan holds `-no-shell-escape` unless the options enable escape; `TEXINPUTS`, `BIBINPUTS`, `BSTINPUTS`, `TEXMFHOME` and `SOURCE_DATE_EPOCH` set in the parent reach the engine unchanged.

### J-PV-16: LaTeX watch

- **Kind:** offline.
- **Covers:** PV-124, PV-128.
- **Steps:** Run `aibox-tex watch` with the test clock for every case of `fixtures/latex/watch-cases.json` (a burst of saves, a save during a build, a failing build then a fixing save, an included file changed, a file under `<cache_dir>` changed, deletion of the source) and send SIGINT and SIGTERM during a build; run `watch` without a name with two documents and with `tectonic`.
- **Expected:** The sequence of build starts equals the golden schedule (immediate build, debounce 750 ms, one build at a time, one follow-up build for changes during a build, changes under `<cache_dir>` ignored, INPUT files of the previous run watched). A failing build keeps the last good PDF byte-identical and the next success replaces it. SIGINT and SIGTERM kill the running build's process group, change no published file and exit 0. `watch` without a name with two documents exits 2; `tectonic` exits 2 with `watch requires a latexmk engine`.

### J-PV-17: TeX absent, check and clean

- **Kind:** offline.
- **Covers:** PV-126, PV-130, PV-131, PV-132.
- **Steps:** With a `PATH` that has no `latexmk` (then no engine, then only `tectonic` for a `lualatex` project) run `build`, `watch`, `check` and `clean` on a project that already holds a published PDF, a stage directory, logs and state; run `clean --all`, `clean --deep NAME`, `clean` without arguments and `clean` where `output_dir` is a symbolic link to `/tmp`.
- **Expected:** `build` and `watch` start no process, create no stage, exit 3 with `toolchain_missing`, every document `not_attempted`, `missingTools` with the Feature ids (`latex/recommended`, `latex/fonts`, `latex/core`; none for `tectonic`), and leave the PDF, logs, state and manifest byte-identical. `check` writes nothing, lists missing tools, the optional `biber`, missing sources, `shell_escape_enabled` and the exposure analysis, and exits 0 (4 for an invalid configuration). `clean` removes the stage only, `--deep` also the published PDF, logs, state and texmf directories and rewrites the manifest, `clean` without selection exits 2, and the symbolic link case deletes nothing, reports `clean_outside_cache` and exits 4. No source file is ever deleted.

### J-PV-18: Preview server routes and headers

- **Kind:** offline.
- **Covers:** PV-170, PV-175, PV-176, PV-177, PV-180, PV-182, PV-183, PV-184, PV-185.
- **Steps:** Start `aibox-pdf-server serve --root <scratch> --bind 127.0.0.1 --port <free>` on a tree that holds a valid manifest and PDFs and send each request of `fixtures/server/cases.json` (method, target, headers, body) over a socket; validate the manifest fixtures; compare the response to the golden.
- **Expected:** Every case's status, content type, error id, presence and values of the headers of `previewSite.server.headers` and absence of `headers.never` equal the golden: the routes of `previewSite.server.routes`; 404 `not_built` for a listed but missing PDF and for a symbolic link that leaves the root; 404 `not_a_pdf`; `HEAD`; a single range gives 206; 405 with `Allow` for POST, PUT, DELETE, OPTIONS and TRACE; 400 for `..`, `%2e%2e`, `%2f`, `//`, a backslash, NUL, a long header, a request body and two Host headers; 403 for `Host: evil.example` and for a missing Host; 200 for `localhost`, `127.0.0.1`, `[::1]` with any port. The viewer and index pages load nothing from another origin. Errors are the JSON of `errorBody`. The log line has no query, header or client address. No route starts a process (the server's process tree stays empty) and the server holds no file open for writing (checked with the seam that logs `open` flags). A request with a `Sec-Fetch-Site` value other than `same-origin` or `none` gets 403 `cross_site_refused`; absent, `same-origin` and `none` are served. `Sec-Fetch-Site: same-site` and any value other than `same-origin` or `none` get 403 `cross_site_refused`.

### J-PV-19: Preview server behaviour over time

- **Kind:** offline.
- **Covers:** PV-178, PV-179, PV-181, PV-182, PV-186.
- **Steps:** With the real server: write a PDF in two steps, replace it, delete it; open 33 event streams; flood 200 connections; send SIGTERM during an open stream and an in-flight download; run `healthcheck` against a running and a stopped server; start the server on a root with a manifest that names `../x` and an absolute path.
- **Expected:** The `revision` event comes only after two stable polls and never for a partially written file, a keepalive comment appears every 15 seconds (test clock), the 33rd stream gets 503 `too_many_streams`, connections beyond the limit are closed, SIGTERM sends `event: stopping`, finishes the download within 5 seconds and exits 0, `healthcheck` exits 0 and 1 as stated, and manifest entries that leave the root are served as `not_built` and never read. No file was created or modified under the root.

### J-PV-20: Recipes and exposure analysis

- **Kind:** offline.
- **Covers:** PV-121, PV-170, PV-171, PV-172, PV-173, PV-174, PV-187, PV-189.
- **Steps:** Validate `fixtures/recipes/compose-loopback.json`, `compose-loopback-port-18765.json`, `compose-loopback-test-registry.json` and `compose-forward-port.json` and every file of `fixtures/recipes/invalid` (including a recipe with `security_opt`); render the YAML of the recipes with the reference renderer; run `aibox-tex check` on every Compose case of `fixtures/recipes/exposure-cases.json` (public bind, short-syntax port, writable mount, workspace mounted, privileged, `security_opt`, docker socket, unpinned image, environment set, extra port, root user, absent service).
- **Expected:** Valid recipes validate (a published port other than 8765 is valid, `security_opt` is not) and each invalid one is rejected. The YAML equals `fixtures/recipes/rendered/*.yml`. Each Compose case's findings equal `fixtures/recipes/exposure.golden.json`; the recipes give no finding of class error, the printed line `preview exposure: loopback, read-only` and the notice `preview_lifecycle_approval`; any error finding prints `preview exposure: not read-only loopback`. `aibox-tex` writes no Compose file. `latex.preview.bind` or `port` in the customization is `unknown_member`. A lifecycle fixture states that a service with `security_opt` is classified `privileged` and a relative bind `bind_mount:sensitive` by environment-lifecycle@v2 (read from its classification table).

### J-PV-21: Documentation pages

- **Kind:** offline.
- **Covers:** PV-030, PV-096, PV-113, PV-129, PV-183, PV-184, PV-210, PV-211.
- **Steps:** Build the v1 site with the pinned Hugo module in the gate image and run the page checker of the implementation track against the six pages.
- **Expected:** The build has no warning for the pages. Each page has its sections in order; the tables equal the projections of `interfaces.json`; the snippets equal the fixtures and recipes; the statements of `docs.statements` are present (untrusted files and bounds, OSC 52 and terminals, project code in builds, no authentication and loopback default and how to stop); no v0 command that this version drops (`aibox set addon`, `aibox apply`, `[latex.preview]` keys of `aibox.toml` beyond the migration note) is shown as current; the viewers page names the direct tools.

### J-PV-22: v0 mapping, roadmap and example

- **Kind:** offline.
- **Covers:** PV-001, PV-133, PV-220, PV-222, PV-223, PV-230.
- **Steps:** Run the v0 mapping check of the checker; read `roadmap.yaml` phase V1-13; inspect `examples/preview` and search the examples, starters and templates.
- **Expected:** Every inventory row has a disposition, a reason and existing requirements, and every source path exists in `origin/lts/v0` (checked with `git cat-file`). V1-13 names `workspace-preview@v2` and the demo path of `demo.cli`, and no other field differs from `main`. `examples/preview` has the properties of `demo.example`; no other example, starter or template selects `workspace/preview` or has a `latex` customization; no AGENTS.md or project-root file is written by any command of this phase.

### J-PV-23: Refresh with the preview part and result schemas

- **Kind:** offline.
- **Covers:** PV-005, PV-035, PV-073, PV-074, PV-126, PV-221.
- **Steps:** With the offline fake tmux and the marker root seam (`AIBOX_TEST_TW_PREVIEW_MARKER_ROOT`) of terminal-workspace@v2, run the cases of its `fixtures/refresh/preview-cases.json` and `fixtures/refresh/yazi-version-cases.json` with this Feature's marker and assets, then `aibox refresh --project examples/preview --format json` twice and through MCP `refresh_workspace`: with a valid marker, with an asset whose checksum is wrong, with a `yaziPin` that differs from the observed Yazi, with a null `yaziPin`, with an asset named `yazi/theme.toml`, with no marker where the definition does not select `workspace/preview`, and with no marker where it does; validate result objects of every `--format json` command of this phase.
- **Expected:** With a valid marker the generation's `yazi/` directory holds the assets byte-identically and CLI and MCP results are equal as terminal-workspace@v2 defines; a wrong checksum, a different or null `yaziPin`, or an asset named `yazi/theme.toml` skips the part with `preview_part_skipped` (TW-292) and does not refuse the refresh; no marker where the Feature is not selected skips it silently; no marker where the definition selects `workspace/preview` gives `rebuildRequired` true (TW-194, TW-292) and no part, and the part is gone after a rebuild of a definition that no longer selects the Feature; no scope, member or error is added to the terminal-workspace result and no file is written below `~/.config/yazi`. Every JSON result of `aibox-preview`, `aibox-tex` and `aibox-pdf-server` validates against its schema.

### J-PV-30: Feature install, absence and tampering

- **Kind:** host.
- **Covers:** PV-002, PV-003, PV-004, PV-005, PV-008, PV-009, PV-011, PV-012, PV-090, PV-228.
- **Steps:** On a disposable `linux/amd64` Docker host that a human confirms (Q7), with the pinned Dev Container CLI of native-starters@v1, native `docker` and the Feature test registry of tool-catalog@v1 (extended for `workspace/preview`): build a workspace that selects `workspace/terminal` and `workspace/preview`, one that selects only `workspace/preview`, one that selects neither, and one with a corrupted `SHA256SUMS`; try Debian 12.
- **Expected:** The installed files equal `feature.installs`, the marker exists with `assetRoot` and `yaziPin`, the executables print the Feature version, `/etc/vim/vimrc.local` holds the block once, `vim` starts with the defaults, and no file exists under a home directory that the Feature wrote. With neither Feature none of the paths exists and `vim` has no block. The corrupted package fails with `AIBOX_FEATURE_VERIFICATION_FAILED` before any change; Debian 12 fails with `AIBOX_FEATURE_UNSUPPORTED_TARGET`. No process of the Feature runs at container start and none opens a network connection (an engine network created with `--internal` and the packet counters of its bridge show no traffic from the container during install, and `strace -f -e trace=connect` of the executables shows none). Evidence follows `schemas/host-evidence.schema.json`.

### J-PV-31: Real previews of a corpus with the catalog tools

- **Kind:** host.
- **Covers:** PV-032, PV-040, PV-041, PV-061.
- **Steps:** In the workspace with `preview/archive/all`, `preview/enhanced/all` and `data/preview/all`: render every small file of the corpus (one per format, plus uppercase names) with `aibox-preview render` and in Yazi driven through a pseudo-terminal (peek on each file and `J`, `K`, `w n`, `w l`, `w h`, `w v`, `p`, `z m`).
- **Expected:** Every format reaches status `rendered` with its first tool and the expected output kind, in time; the image modes work; Yazi shows each preview without error and `aibox-preview.yazi` is used for exactly the helper formats; the keys behave as PV-075 to PV-078; uppercase extensions are routed; the SQLite, CSV, spreadsheet and archive previews show the expected schema, rows and entries; video shows a frame or the metadata; the `Enter` and `e` openers start the editor. Evidence holds booleans and counts only.

### J-PV-32: Fallbacks without the catalog tools

- **Kind:** host.
- **Covers:** PV-006.
- **Steps:** In a workspace that selects `workspace/preview` and no tool Feature: render the corpus and run `aibox-preview check`.
- **Expected:** Every format ends in the text head or the card with `tool_missing` naming the Feature ids; Yazi stays responsive; `check` shows `degraded` or `text-only` for each format and the missing Features; no render exits non-zero except the refused cases.

### J-PV-33: Real isolation and limits

- **Kind:** host.
- **Covers:** PV-052, PV-054.
- **Steps:** In a workspace with the tools: render the hostile corpus of J-PV-08 with the real tools; start a loopback listener on the host side of the container and an engine-internal listener; run a renderer that tries `connect`; run a renderer that allocates 4 GiB, one that writes 1 GiB and one that forks; run on a kernel setting that forbids unprivileged user namespaces. Run on a default Docker host (premise U13) and on a host that allows user namespaces. Include an io_uring attempt (`io_uring_setup`, then `IORING_OP_SOCKET`) and an x32-ABI socket call in the real-tool hostile corpus run.
- **Expected:** No listener records a connection. Where the filter is installed, a `socket(AF_INET)` attempt inside a renderer fails with EPERM and the real tools still render the corpus; where it is not installable, `sandbox_network_filter_unavailable` is reported and the listeners still see no connection from the real tools. The allocation, the oversized write and the fork are stopped by the limits or the timeout, no process remains, and Yazi stays responsive. Nothing outside the cache is modified.

### J-PV-34: Vim and clipboard in tmux

- **Kind:** host.
- **Covers:** PV-092, PV-094, PV-095.
- **Steps:** In the workspace with `workspace/terminal`: start the tmux session, run `aibox-copy` and a Vim yank in a pane, and read the tmux buffer and the bytes that reach the outer pseudo-terminal; repeat outside tmux; repeat with no controlling terminal (`setsid`, no tty).
- **Expected:** Inside tmux the tmux buffer holds the payload and the outer terminal receives exactly one OSC 52 with the base64 payload (the one that tmux itself sends because of `-w`, and no second write from `aibox-copy`); with `tmux` made to fail the DCS passthrough reaches the outer terminal; outside tmux the direct sequence is written to the terminal; with no terminal and no tmux the exit code is 4; no desktop clipboard program is started in any case; the Vim yank is unchanged by failure.

### J-PV-35: Real LaTeX build, watch and clean

- **Kind:** host.
- **Covers:** PV-123, PV-129, PV-130.
- **Steps:** In a workspace with `latex/recommended` (and `latex/fonts` for `lualatex`): build the two-document fixture with each of `pdflatex` and `lualatex`; introduce a TeX error in one document and rebuild; run `watch` for one document, save a good change, a bad change and a good change, stop it with SIGINT; remove the TeX Features and rebuild; run `clean`.
- **Expected:** Both PDFs are produced with pages and text equal to the fixture's expectation (checked with `pdftotext`), published atomically; the error keeps the earlier PDF byte-identical and the log holds the TeX error with file and line; `watch` rebuilds after each save once, retains the last good PDF over the bad change and stops with exit 0; without the Features the build exits 3 and leaves everything; `clean` follows PV-131. A build with `-shell-escape` in the options reports `shell_escape_enabled`; without it a document that calls `\write18` is refused by `-no-shell-escape`; a tectonic build with a cold cache fails without any network traffic.

### J-PV-36: Browser preview sidecar (Q5)

- **Kind:** host.
- **Covers:** PV-172, PV-173, PV-176, PV-179, PV-186, PV-188, PV-189.
- **Steps:** Build the sidecar image from `image/Containerfile` twice with `SOURCE_DATE_EPOCH=0`, push it to the test registry (`localhost:5000`), write its repository digest into the pins item `preview-sidecar-image` and the example's Compose file, and start the example with the host approval of LC-082 for `latex-preview/bind_mount:sensitive`; request the preview from the host loopback, from another host interface address (the engine host's non-loopback address) and from inside the workspace container; start a second project with the same published port and one with `published` 18765; inspect the service with `docker inspect`; request with a wrong Host header, a rebinding name and `Sec-Fetch-Site: cross-site`; try to write through the mount from the service; build a document while connected; `docker compose stop` and `down`. Compare the pushed repository digest with the committed pins item.
- **Expected:** The two builds give one digest (or the difference is recorded: U15); `aibox up` without the approval is refused and with it succeeds; the preview answers on `127.0.0.1:<published port>` of the engine host and refuses on every other address; the second project with the same published port fails to start and the one with 18765 starts; the service has read-only root and mount of the cache directory only, user 65532, no capabilities, the limits of PV-172, and no shell; a wrong Host and a cross-site request get 403; the browser page shows the PDF and reloads after the build; no file is created in the mount; stop and down end the container within 10 seconds and no process remains on the host.

### J-PV-37: Forward-port and in-container variants (U14)

- **Kind:** host.
- **Covers:** PV-174.
- **Steps:** Generate the devcontainer members and Compose service of the `forward-port` variant and compare them with `previewSite.variants`; with the Dev Container CLI start a definition without Compose, run `docker exec <container> aibox-tex preview` and reach it through a user-made forward; a human confirms with a client that implements port forwarding (VS Code or another) that `forwardPorts` shows `latex-preview:8765`.
- **Expected:** The generated members equal the variants exactly. The in-container variant listens on `127.0.0.1:8765` only inside the container, serves the same routes through the forward, and ends with the foreground command. The Dev Container CLI is recorded as not forwarding `forwardPorts`; the client check is recorded as confirmed by a human or as unverified until V1-22.

### J-PV-38: Demo (Q5)

- **Kind:** host.
- **Covers:** PV-221, PV-223, PV-224, PV-228.
- **Steps:** In a disposable workspace started from `examples/preview` with the test-registry image and the host approval of PV-189: run `aibox refresh --project examples/preview --format json` and the MCP call `refresh_workspace`; then `aibox-preview render docs/diagram.svg --format json`, `aibox-tex build --format json`, open the preview from the host, remove the TeX Features and run `aibox-tex build` again.
- **Expected:** The refresh results meet PV-221 (the generation holds the Yazi assets); the SVG is `rendered` with its first tool; both documents build and the browser preview serves a PDF on loopback only; after the Features are removed the build exits 3 with `toolchain_missing` and the workspace keeps running and keeps serving the last PDF. Evidence follows `schemas/host-evidence.schema.json`. A definition that selects `workspace/preview` before its marker exists refreshes with `rebuildRequired` true and no part.
