# Workspace review: acceptance journeys

Normative. `interfaces.json` prevails over this file. Journeys come in two kinds:

- **offline** journeys run in the gate image (`localhost/aibox-docs-build:go1.27.0`, git 2.47 or newer) from a clean checkout with the built `aibox-review`, local repositories built by `scripts/spec/workspace_review_reference.py` `build_repo` from `fixtures/diff/repos.json`, a **fake `gh`** and a **fake `gh-dash`** (executables that append their argv and the names, never the values, of their environment variables to a record file, answer the canned responses of the case and make no network connection), and the reference model. They need no container engine and no network. A pseudo-terminal is used where a journey says so.
- **host** journeys run on a disposable `linux/amd64` Docker host that a human confirmed to be disposable; the container is disconnected from every network before a tool of this version runs; the only credential is a per-run canary token; no host journey contacts or writes to a real forge. They write evidence that holds only booleans, versions and fixed identifiers (`schemas/host-evidence.schema.json`).

Test seams (the answer file of the gh-dash acknowledgement, a marker root) exist only in binaries built with the tag `rvtest`; the release binary has none (RV-123).

## Common setup

- `H` is a new temporary home with `HOME`, `XDG_CONFIG_HOME` and `XDG_STATE_HOME` set below it. No developer settings, credentials or network are used. `S` is `H/.config/aibox/generated/current/theme/selection.json` where a journey needs a theme.
- `R` is a repository built from the named entry of `fixtures/diff/repos.json`; placeholders of the fixtures (`<MARKER>`) are replaced by the journey.
- A fake `gh` or `gh-dash` that is started where the journey does not expect it fails the journey (RV-120).
- Outputs are compared as canonical JSON (sorted keys); text outputs are compared after replacing the temporary root.

## Journeys

### J-RV-01: Contract coherence

- **Kind:** offline.
- **Covers:** RV-001, RV-008, RV-110, RV-111, RV-120, RV-124.
- **Steps:** Run `uv run --script scripts/spec/validate-contracts.py` with `scripts/spec/workspace_review_checks.py` registered, and `python3 .standards/standards.py check-specs --base origin/main`.
- **Expected:** Every schema is a valid Draft 2020-12 schema with `$id` `https://github.com/projectious-work/aibox/blob/main/spec/workspace-review/v2/schemas/<name>`; every fixture validates and every `invalid` fixture is rejected; the goldens equal what the reference model computes (classification, remote and URL cases, credential categories, doctor reports, rendered files and manifests, diff summaries and statuses and the repository denylist built with real git); `interfaces.json` names every schema, fixture and journey that exists and nothing else; the inventory has a disposition and a reason for every row, every source has its git blob identifier and, where `origin/lts/v0` resolves, it equals `git rev-parse`; every requirement cites existing journeys and every journey is cited; `boundary.statements` ids equal the enums of `schemas/review-status.schema.json`; `check-specs` reports no error under `spec/workspace-review/` (errors of other specifications are not counted and not fixed here); no requirement text contains a version, option or code that `interfaces.json` lacks.

### J-RV-02: Local diff selectors

- **Kind:** offline.
- **Covers:** RV-010, RV-013, RV-017, RV-020, RV-022.
- **Steps:** In `R` (entry `basic`) run `aibox-review diff --format json` with no selector, with `--staged`, `--range v1 v2`, `--range v2 v1` and `--merge-base v1 v2`; run `aibox-review diff --side-by-side` once with a fake delta present and once without it; run `aibox-review diff` on a terminal (pseudo-terminal) and on a pipe, with and without a fake `delta` in `/usr/local/bin` of the test root.
- **Expected:** The JSON summaries equal the cases `working`, `staged`, `two-commits`, `two-commits-reverse` and `merge-base` of `fixtures/diff/cases.json` (schema `diff-summary`); the content child has `--color=always` on the terminal run and not on the pipe run, the summary children carry it in both and their output is equal, the pager of the terminal run is the fake delta (argv `delta`, or `delta --features sbs`), the fallback is `less -FRX`, the pipe run passes git output unchanged; the unknown command, a second selector and a missing argument give exit 2 or exit 3 with the error object of the case; `--side-by-side` without delta prints `delta_absent` and continues.

### J-RV-03: Binary, large, conflict and rename

- **Kind:** offline.
- **Covers:** RV-014, RV-015, RV-016, RV-017, RV-021.
- **Steps:** Run diff and status on entry `basic` (binary file `img.bin`, a rename, a mode change), on `large` with `--max-bytes 100000` and with `--max-bytes 10000000`, and on `conflict` (a merge with an unmerged path), in text and JSON form; build a path with an escape byte and a path that is not valid UTF-8.
- **Expected:** The binary file shows the git line `Binary files ... differ`, `binary` true and no content byte; the large diff with the small bound prints the stat summary and `diff_truncated`, exit 0, `truncated` true, and with the large bound the whole content and `truncated` false; the conflicted repository gives the status of `status-conflict` (`inProgress` merge, `f.txt` `UU`) and a diff summary of `conflict-working` (`f.txt` once with status `U`); the text form shows control characters as `\xNN` and the JSON form escapes non-UTF-8 bytes as `\xNN`.

### J-RV-04: Hostile repository and refs

- **Kind:** offline.
- **Covers:** RV-007, RV-011, RV-012, RV-021, RV-022, RV-023, RV-024, RV-025.
- **Steps:** Build entries `hostile`, `hostile-delta`, `hostile-filter` and `hostile-lazygit` with `<MARKER>` replaced by a path outside the repository (one marker per vector: `core.pager`, `diff.external`, a textconv driver, `core.fsmonitor`, a hook script behind `core.hooksPath`, `delta.pager`) and run `aibox-review diff` and `aibox-review status` in each, with a fake delta that records its argv; run `aibox-review diff --range -x v2`, `--range "--upload-pack=x" v2`, `--range v1 v2` with a ref `a..b`, a ref with a space, a ref with a control character, and `--git-dir`, `--pager`, `--config` flags; set every variable of `tasks.gitInvocation.environment.notPassed` and `GIT_DIR`, `GIT_PAGER`, `PAGER`, `GIT_EXTERNAL_DIFF`, `GIT_CONFIG_PARAMETERS`, `GIT_CONFIG_COUNT` with its key and value, `GIT_TRACE_CURL`, `LESSOPEN`, `DELTA_PAGER`, `BAT_PAGER` and `TMUX` to a marker command or a marker file, and set each variable that the allowlist passes (`XDG_CONFIG_HOME`, `COLORTERM`, the token variables, `GH_CONFIG_DIR`, `GH_HOST`, the proxy variables, `SSL_CERT_FILE`, `SSL_CERT_DIR`, `GIT_SSL_CAINFO`, `SSH_AUTH_SOCK`) to a canary value; run `aibox-review pr fetch 7` in every entry of `fixtures/diff/repos.json` that carries a marker for `tasks.repositoryDenylist` (`hostile-fetch`, `hostile-include`, `hostile-alternate`, `hostile-store`, `hostile-includeif-gitdir`, `hostile-includeif-hasconfig`) and in `benign-lfs`, which must not be refused; compare `tasks.repositoryDenylist` with every case of `fixtures/diff/denylist.json`.
- **Expected:** The recorded environment of every git, delta, less and tmux child equals the allowlist that applies to it, the fake credential helper of `pr fetch` records the names of the passed token, host, proxy and certificate variables, and no canary value of a passed variable appears in any output or log; no file appears at the marker path in any run of `hostile`, `hostile-delta` (delta started with `--config` naming the generated file) and the two `pr fetch` runs, which are refused with `repository_config_unsafe` (exit 3), name the keys and no value and start no git fetch; `hostile-filter` runs its filter and `diff` prints `repository_filter_driver` naming `evil`, and `pr fetch` there is refused; `hostile-lazygit` is observed with the pinned lazygit and the result is recorded (premise U9); every bad ref is refused with `invalid_input` (exit 3) and every refused flag with `usage_error` (exit 2), before any git command except `git rev-parse`; the environment variables change nothing and the recorded environment of every git, delta and less child equals the allowlist; the documentation and `tasks.knownLimits` name the filter-driver and the `.lazygit.yml` limits.

### J-RV-05: Read-only and offline proof

- **Kind:** offline.
- **Covers:** RV-006, RV-010, RV-018, RV-083, RV-120.
- **Steps:** Hash every file of the git directory and the work tree of entry `basic`, a native `~/.config/git/config`, lazygit and gh-dash files, and `~/.netrc`; point `http_proxy`, `https_proxy` and `GIT_SSH_COMMAND` at a loopback listener and an executable that records its start; run `aibox-review diff` (all selectors), `status`, `web --repo`, `doctor` and `classify`; repeat the run in a copy of the repository whose tracked files were touched so that the index is stat-dirty.
- **Expected:** All hashes, modes and owners are equal after the run (on the stat-dirty index every byte other than the stat data of the index entries is equal and the index lists the same paths, modes and object ids); the listener received no connection and the recorder did not start; the fake `gh` and `gh-dash` were not started; the process had no network.

### J-RV-06: Local review of a pull request

- **Kind:** offline.
- **Covers:** RV-019, RV-023, RV-025, RV-053, RV-054.
- **Steps:** Create a bare repository `B` with a branch `main` and a ref `refs/pull/7/head` for a commit that `main` lacks, clone it to `R` with remote `origin`; run `aibox-review pr fetch 7`, `pr fetch 7 --remote nope`, `pr fetch 0`, `pr fetch 7 --remote file:///tmp/x`, `pr fetch 99`, and `aibox-review diff --merge-base origin/main refs/aibox/review/pr/7 --format json`; run once more with a remote URL `https://user:AIBOX-CANARY-<hex>@example.invalid/o/r.git` that cannot be reached.
- **Expected:** The ref `refs/aibox/review/pr/7` exists and equals the commit; no other ref or file of the repository changed; the three bad invocations are refused with `invalid_input`; the missing PR `99` and the unreachable URL give exit 1 with `fetch_failed`, a message with `://<redacted>@` and no canary; the diff summary lists the files of the pull request; the recorded git argv equals `tasks.prFetch.argv` (with `transfer.credentialsInUrl=die`) and the environment equals the allowlist with `GIT_TERMINAL_PROMPT=0` and `SSH_AUTH_SOCK`; a repository whose local configuration sets a key of the denylist is refused before any git fetch (J-RV-04).

### J-RV-07: Classification of invocations

- **Kind:** offline.
- **Covers:** RV-040.
- **Steps:** For each case of `fixtures/classify/cases.json` run `aibox-review classify --tool T --format json -- ARGV...`; run a tool that is not listed.
- **Expected:** Every output equals the case (`class`, `reason`) and validates against `classification.output`; the tools are not run (the fake `gh`, `gh-dash` and a recording `git` are not started); an unknown tool is `unclassified`.

### J-RV-08: No write capability

- **Kind:** offline.
- **Covers:** RV-001, RV-006, RV-041, RV-047, RV-057.
- **Steps:** List the subcommands of `aibox-review` and compare them with the synopsis; run every subcommand of the synopsis (except `dash` and `lazygit`) with a recording `git`, a fake `gh` and a fake `gh-dash` first on `toolSearchPath`; classify every recorded argv with the model; read the operator registry (tools, commands, scopes, log sources) of operator-interface@v3 with and without the Feature installed in the test root; scan the tool names for push, pull request, review, merge and comment.
- **Expected:** The subcommands equal the synopsis; no recorded argv is `network_write`; the fake `gh` and `gh-dash` were not started; the registry is byte-equal with and without the Feature and has no name that matches; the generated files hold none of `render.forbiddenEverywhere`; `aibox-review` made no call to a socket or an operator endpoint.

### J-RV-09: Launch acknowledgement of gh-dash

- **Kind:** offline.
- **Covers:** RV-022, RV-042, RV-043, RV-044, RV-052, RV-054, RV-064, RV-120, RV-123.
- **Steps:** Build `aibox-review` with the tag `rvtest`. In a pseudo-terminal, with a canary token variable `GH_TOKEN` set and a fake `gh-dash` installed at its path, run `aibox-review dash` (also with `-- --debug`, which is refused) and answer: `yes`, `y`, `YES`, an empty line, end of input; run it without a terminal (stdin a pipe); run it with no credential variable and no credential file; run it with the fake `gh-dash` missing; run the release binary with `AIBOX_TEST_RV_ANSWER_FILE` set; read `review.log`.
- **Expected:** Only `yes` starts the fake gh-dash, once, with `--config` naming the generated file (or the native file where it exists), the allowlisted environment of `boundary.dash.child` (plus `GH_PAGER`, `GH_NO_UPDATE_NOTIFIER=1`, no `BROWSER`), and its exit code is returned; `--debug` is refused with `usage_error`; every other answer, the missing terminal and the release seam attempt give exit 3 `write_not_authorized` with the reason (`answer_not_yes`, `no_tty`, `eof`) and `nextAction` `use_web_fallback`, and the fake is not started; no credential gives `no_credential`; a missing tool gives `tool_missing` (exit 4); the prompt text equals `boundary.dash.prompt` with the categories filled in; `review.log` holds one `review.dash_acknowledged` or `review.dash_refused` per run, valid against `schemas/log-event.schema.json`, with no canary; nothing is stored between runs (a second run prompts again); a second program on the pseudo-terminal master types `yes` and starts the fake: the test records that the acknowledgement is not identity (boundary `terminal_confirmation_not_identity`).

### J-RV-10: Credential report and doctor

- **Kind:** offline.
- **Covers:** RV-005, RV-045, RV-046, RV-051, RV-064, RV-077, RV-090, RV-091, RV-092, RV-094.
- **Steps:** For each case of `fixtures/credentials/cases.json` and `fixtures/doctor/cases.json` build the state in `H` (set variables, create the files with mode 0000 where the case says a file exists, a socket, a git configuration with helpers, a remote) and run `aibox-review doctor --format json` and the text form; time the run.
- **Expected:** Every JSON report equals the case and validates; the categories do not change when the credential files are unreadable (mode 0000); no output holds the canary, a path of a credential file or key or a helper value; `networkWritePossible` is `yes` or `unknown` and never `no`; `lazygitConfigApplied` follows `LG_CONFIG_FILE` of the doctor process; the findings are sorted; doctor exits 0 in every state, finishes within 5 seconds, starts only the version probes and the git reads of `doctor.gitReads` and writes only `review.doctor`; the text form prints the statements of `boundary.statements` and the fallback command or its reason.

### J-RV-11: Canary absence

- **Kind:** offline.
- **Covers:** RV-050, RV-052, RV-053, RV-065.
- **Steps:** Set the canary of `fixtures/credentials/cases.json` (all of its forms) in `GH_TOKEN`, in a fake `hosts.yml`, in a remote URL, in a helper value and in an SSH key file; run render, diff, status, doctor, web, pr fetch (against a failing remote), classify and one refused dash launch; scan `$XDG_CONFIG_HOME/aibox/review`, `review.log`, every stdout and stderr and every error object in raw, hex and base64 forms (the scanner of credential-transfer@v2 `canary`).
- **Expected:** The canary is found nowhere; the scanner finds each planted form in its self-test first.

### J-RV-12: Web fallback

- **Kind:** offline.
- **Covers:** RV-009, RV-010, RV-053, RV-057, RV-060, RV-061, RV-062, RV-063, RV-064, RV-065.
- **Steps:** For each case of `fixtures/web/remotes.json` set the remote of a repository, a fake `tmux` that records its argv (which must be `-S $HOME/.tmux/aibox.sock show-options -gqv @powerkit_plugin_forge_github_hosts`) and prints the hosts of the case space-separated as the golden of terminal-workspace@v2 (`github.com ghe.example.org`), or fails or prints nothing for the default (`doctor` then reports `github_hosts_default`) and the option `sshAliases` of the marker, and run `aibox-review web --repo --format json`; for each case of `fixtures/web/urls.json` run the matching `web` command; check that `aibox-review` has no `open` subcommand (exit 2) and that the environment of a login shell has no `BROWSER` from the Feature; run with `BROWSER`, `xdg-open` and `gh` replaced by recorders.
- **Expected:** Results equal the goldens; the printed URL is one line, `https`, without userinfo, port, query or fragment; a remote with a credential prints the URL without it, the warning `remote_url_has_credentials` without the userinfo and `remoteHadCredentials` true; an invalid argument prints nothing on stdout; `open` is an unknown command; no recorder was started, no connection was made.

### J-RV-13: Theme rendering

- **Kind:** offline.
- **Covers:** RV-033, RV-047, RV-048, RV-049, RV-056, RV-070, RV-071, RV-072, RV-073, RV-074, RV-075, RV-076, RV-079, RV-081, RV-111.
- **Steps:** For each case of `fixtures/theme/inputs.json` write the input to `S` (and the delta presence), run `aibox-review render --format json`, and compare the three files and the manifest with `fixtures/render/<case>/`; run the cases of `fixtures/theme/invalid-inputs.json`; parse every generated file and check its keys against `render.allowedKeys` and `render.forbiddenEverywhere`; run without `S` and with a record whose `id` is not in the catalog and whose other members validate, and with a record that does not validate against `selection-record.schema.json`.
- **Expected:** Files and manifests equal the goldens byte for byte; the neutral case has no colour literal, no `dark`, `light`, `syntax-theme` or `gui` key; the no-colour case has no colour literal and the markers; the invalid inputs are refused with `invalid_input` and the previous generation stays selected; every key is allowed and none is forbidden (no push, credential, url or remote key, no key binding, no token, no custom command); `git.autoFetch` is false and `update.method` is `never`; the lazygit pager is `delta --paging=never` only with delta; no `include` of a credential file exists; running without the Feature `workspace/theme` renders neutral and `doctor` reports no finding about it; an unknown id renders neutral, exits 0 and `doctor` reports `theme_unknown`; a record that does not validate is refused with `invalid_input`.

### J-RV-14: Generation, staleness and native overrides

- **Kind:** offline.
- **Covers:** RV-013, RV-024, RV-055, RV-070, RV-077, RV-078, RV-080, RV-082, RV-083, RV-084, RV-085, RV-086, RV-087, RV-088, RV-126.
- **Steps:** Render twice with equal input and once with changed input; kill `render` after the staging directory exists and again after the temporary link exists; make `review/current` a link to a foreign directory, make the review directory group-writable, make a generation directory not match its manifest; place native `~/.config/git/config`, `lazygit/config.yml` and `gh-dash/config.yml` with canary content; run `render --if-stale` before and after changing `S`, the delta presence and a native path; run the profile hook in an interactive login shell, a non-login shell and the recovery shell; run the hook with the native lazygit file absent, present, a directory and a dangling link, and with the generated file absent; create the native file after the hook ran; run `aibox-review lazygit` with a fake lazygit that records its environment; repeat render, the hook and doctor with `XDG_CONFIG_HOME=/tmp/x`.
- **Expected:** Equal inputs give equal bytes and one `generationId`, `changed` false on the second run; the crash leaves the previous generation selected and the next run removes the leftovers; the unsafe states are refused with `target_not_owned` before any change; the native files have equal hashes, modes and owners after all runs and `doctor` reports `layered` or `replaces`; `--if-stale` does nothing when nothing changed and renders when an input changed; the hook prints nothing, never fails and stops after 2 seconds, exports `LG_CONFIG_FILE` (generated file first, native file last, each only where it is a regular file or a link to one when the hook runs, nothing where neither is; a native file created after the login is not in the variable of that shell) only where it is unset and only in interactive login shells, and exports nothing else; its file name sorts before `aibox-tmux.sh`; the fake lazygit receives the environment of the caller plus `LG_CONFIG_FILE` (the native file listed because it exists when the task starts), and the arguments after `--`, and no confirmation is asked; with `XDG_CONFIG_HOME=/tmp/x` the generations, `current`, the include and the `--config` of delta all stay under `$HOME/.config/aibox/review` and nothing is written below `/tmp/x/aibox`.

### J-RV-15: Feature delivery and absence

- **Kind:** offline.
- **Covers:** RV-002, RV-003, RV-004, RV-005, RV-008, RV-009, RV-063, RV-079, RV-082, RV-087, RV-095, RV-123.
- **Steps:** Statically check `features/src/workspace/review/` (`devcontainer-feature.json`, `install.sh`, `pins.json`, `lib/`): the options, `installsAfter`, the install paths of `delivery.feature.installs`, the marker and its members; run the install in a test root with the real pins file and with a test pins file for amd64 and arm64; run it with invalid `sshAliases` and with the removed option `githubHosts`; validate `examples/customized` with the Feature, `git-ui/lazygit` and `git-ui/gh` against workspace-customization@v1 and compare its plan with the plan before the change; run it twice; build a root without the Feature; build the release binary and the `rvtest` binary; run `git config --system --list` before and after.
- **Expected:** The real pins file is refused with `AIBOX_FEATURE_VERIFICATION_FAILED` before any file is installed while it is unverified, the test pins file installs and the SHA-256 mismatch is refused; invalid options fail with a message that names the option and `githubHosts` is not an option; `examples/customized` validates, sets `workspace.review`, and the outcomes of TW-277 and of the workspace-theme host journeys are unchanged; the second install adds no second `include.path`; the root without the Feature has none of the items of `delivery.feature.absence`; the release binary has none of the seams; `workspace/runtime`, `workspace/terminal`, `workspace/theme` and `git-ui/*` are byte-equal to their frozen versions; two builds of one commit give equal SHA-256; a user setting in `~/.gitconfig` overrides the generated one; with `delta` absent `core.pager` is `less -FRX`; the tasks that need an absent tool fail with `tool_missing` (exit 4) and the others work.

### J-RV-16: Keys, popups and collisions

- **Kind:** offline.
- **Covers:** RV-030, RV-031, RV-032, RV-033, RV-055.
- **Steps:** Compare the managed tmux generation of terminal-workspace (its `keymap.json` and every file) with and without the Feature; check each suggested key of `fixtures/keys/suggested.json` against `fixtures/keymap/default.json`, `variants.json`, `plugin-owned.json` and `theme.json` of terminal-workspace@v2, the layout chooser key and its `fixtures/render/tmux-default-bindings.json`; check that the generated lazygit and gh-dash files hold no key binding; check that `collisionsInTools` entries have a status and a check step; check the plan of a definition that selects `git-ui/lazygit` and the Feature (window `lazygit`, key `g`).
- **Expected:** The generation is byte-equal; no suggested key collides; the tool files hold no binding; every collision is `unverified` with a check step; the plan equals the plan of terminal-workspace without the Feature; the documentation snippets use exactly the suggested keys.

### J-RV-17: Documentation

- **Kind:** offline.
- **Covers:** RV-032, RV-042, RV-046, RV-056, RV-077, RV-100, RV-101, RV-102, RV-103.
- **Steps:** Build the v1 site with `./scripts/build-docs.sh`; compare the pages with `fixtures/docs/required.json`; run every command that the pages show and that needs no network and no credential in the gate against the fixture repository; compare `network-writes.md` with `boundary.statements`.
- **Expected:** The site builds without a broken link; the pages exist and name the specification and the Feature version; every statement is on `network-writes.md` verbatim and in order; the three tiers, the classification table, the accessibility limitation, the known collisions, the filter-driver, repository `.lazygit.yml`, classifier and `gh --web` limits, the credential recipes and the premises with their status are present; the shown commands behave as written; the page of credentials adds no mode and shows `gh auth setup-git` as a user step.

### J-RV-18: Demo on Docker (host)

- **Kind:** host.
- **Covers:** RV-092, RV-093, RV-095, RV-121, RV-122.
- **Steps:** On the disposable host start `examples/customized` (with the Feature `workspace/review` and `git-ui/lazygit`, `git-ui/gh` selected) with `aibox up --project examples/customized --format json` and with the MCP tool `start_environment` for the same request; run `docker exec` `aibox-review doctor --format json` in the started container; disconnect the container from every network; run `aibox-review diff --format json`, `status` and `web --repo` in a repository inside the workspace.
- **Expected:** The two `up` results are equal as environment-lifecycle@v2 says and equal to the results without the Feature; doctor shows `localDiff.ready` true, `lazygitConfigApplied` true in a login shell, `prReview.optional` true, the three boundary lists, `scopeVerified` false and `fallback.available` true; the local tasks work without a network; evidence validates and has `realForgeContacted` false.

### J-RV-19: Tool qualification on Docker (host)

- **Kind:** host.
- **Covers:** RV-004, RV-031, RV-049, RV-076, RV-121, RV-122, RV-125, RV-126.
- **Steps:** In the container of J-RV-18 with no network: compare `delta --version` and `gh-dash --version` with the pins; render a diff of the fixture repository with the generated gitconfig; start `lazygit` in a tmux pane (tmux 3.5a, key `g`) and confirm that it loads the generated file (U1, U2, U3); for each of the seven generated `lazygit.yml` of `fixtures/render`, with and without delta on `PATH` and with the native file present and absent, hash the generated file, start the pinned lazygit in a tmux pane with `LG_CONFIG_FILE` as the hook sets it, look at the screen, quit, hash the file again and run `aibox-review render`; start a plain `lazygit` in a login shell of a workspace without a native file and with one; look at the diff pane of a changed file; start `aibox-review dash` in a pty with `GH_TOKEN` set to a canary, confirm and keep the process for 3 seconds, then send `q` within 5 seconds; send `C-l` and `C-k` to a lazygit pane and observe whether the pane focus moves; run `delta --list-syntax-themes` and `lazygit --config`; run `aibox-review dash` without a terminal; set `workspace.tmux.status.forge.github-hosts` to two hosts and run `aibox-review web --repo` for each.
- **Expected:** The versions equal the pins (the pins are then set `verified` by the release host run); the delta rendering equals the expectation of the fixture; lazygit starts with the generated configuration without a migration or unknown-key message, the SHA-256 of the generated file is equal before and after every start and equals the one of its manifest, `render` does not refuse and reports `changed` false, a plain `lazygit` starts with and without a native file, the diff pane shows the delta rendering where the file lists delta and git's own diff where it does not; gh-dash starts, stays alive and quits; the canary is in no file; the non-terminal run is refused; the results of the premises U1 to U6 and U8 to U12 (delta `--config`, a repository `.lazygit.yml`, a missing listed lazygit file, the gh-dash configuration precedence, the tmux option read) and of the two collisions are recorded as booleans in the evidence; every name of `theme.syntaxTable` is in the delta list.

### J-RV-20: Credential delivery of a canary by credential-transfer (host)

- **Kind:** host.
- **Covers:** RV-050, RV-102, RV-121, RV-122.
- **Steps:** Use the example `examples/credential-env` of credential-transfer@v2 with `GH_TOKEN` set to a canary and the Feature `workspace/review`; start the container, run `aibox-review doctor --format json`, `render`, `diff`, `web` and one refused `dash` launch (no terminal); scan the image layers, the container filesystem, the home volume, `review.log` and every output for the canary in all forms (the scanner of credential-transfer@v2); then remove the variable and restart.
- **Expected:** Doctor reports `env_token_variable` with the name `GH_TOKEN` and `networkWritePossible` `yes`; the canary is nowhere; after the restart without the variable doctor reports no credential and `dash` is refused with `no_credential`; the recipe pages of credential-transfer are the only description of the delivery.

