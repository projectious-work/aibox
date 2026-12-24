# workspace-review@v3: changes from v2

RV-018 said that no task writes through a symbolic link at `.git/index`. On a stat-dirty index `git diff` did: it
refreshes the stat data and rewrites the target of the link, with the argument prefix and `GIT_OPTIONAL_LOCKS=0`
(git 2.47.3). Every `git diff` child now reads a private copy of the index. Commands, output and formats do not change.

| Change | Requirements |
|---|---|
| Every `git diff` child reads a private copy of the index (`tasks.gitInvocation.privateIndex`, `GIT_INDEX_FILE`) | RV-018, RV-025 |
| The exception for the stat data of a stat-dirty index is gone: the bytes of the git directory stay equal (git still sets the time of `.git/sharedindex.*` when it reads a split index, as before) | RV-018 |
| J-RV-05 gives the files different times for each stat-dirty step, adds a binary file and a negative control that shows git without the copy rewriting the link target (`hz-split-index`) | RV-018 |

`-c diff.autoRefreshIndex=false` was tried and not taken: the patch is the same, but `--raw` lists files whose time
alone changed, and `--numstat` lists such a binary file as changed.

## Files that differ from v2

`SPEC.toml`, `CHANGES.md`, `requirements.md`, `interfaces.json`, `journeys.md`, `overview.md` (version name),
`fixtures/INDEX.json` (version name), `fixtures/diff/hazards.json`, `schemas/diff-summary.schema.json`, `schemas/generation-manifest.schema.json`, `schemas/host-evidence.schema.json`, `schemas/log-event.schema.json`, `schemas/pins.schema.json`, `schemas/repo-status.schema.json`, `schemas/review-error.schema.json`, `schemas/review-status.schema.json`, `schemas/web-result.schema.json` (version name in `$id` and title).
`FREEZE.sha256` lists every file of this version.

The copy is bounded (`bound_exceeded` beyond 512 MiB, only a file that starts with `DIRC`), and three limits are new in
`knownLimits`: a `/tmp` that cannot be written, a copy that a signal outside RV-127 leaves, and `diff` with
`splitIndex.sharedIndexExpire=now` beside a writer.
