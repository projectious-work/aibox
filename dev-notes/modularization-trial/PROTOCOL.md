# Trial protocol: does a module tree help agents in aibox v0?

Issue #575, guide `docs/guides/modularization-trial.md` of the company standards
v3.4.0. Written and committed before any code was cut. A later change of this
file is a deviation and is listed in the report.

## Part, budget and base

- **Part:** `cli/src/config.rs`, `container.rs`, `mcp_registration.rs` and
  `hook_registration.rs` (21,802 lines with their tests).
- **Approved by the owner on 2026-12-20:** these four files, Claude Sonnet 5.5,
  28 runs (24 runs and up to 4 trial runs) and 1 agent that cuts the code.
- **Base commit:** `50c8df8713087b06e312695047aa975c384395f9` (v0.35.8).
  *before* is this commit. *after* is the cut on top of it.
- The cut is not merged before the owner has seen the results.

## Tasks

The agent sees exactly the text between the outer quotes.

**T1, inside one future module (validation of the settings).**
"When `aibox.toml` holds several invalid values, aibox reports only the first
one, so users fix and rerun again and again. Make every command that loads
`aibox.toml` report all invalid values of the file in one run on standard error,
each on its own line and only once, and exit with a status other than 0. This
includes several problems in one section and several wrong entries in one list.
The text of each single message stays as it is today."

**T2, across settings, settings writer, MCP files of all harnesses.**
"Extra MCP servers (`[[ai.mcp.servers]]` in `aibox.toml`, `[[mcp.servers]]` in
`.aibox-local.toml`) can only be started by a command. Support remote servers:
`url` (http or https) and optional `headers` (a table of strings). Write them as
`{"type": "http", "url", "headers"}` to `.mcp.json`, `{"url", "headers"}` to
`.cursor/mcp.json`, `{"httpUrl", "headers"}` to `.gemini/settings.json`, `url` and
`http_headers` to `.codex/config.toml`, and `{"name", "type": "streamable-http",
"url", "headers"}` to `.continue/mcpServers/<name>.json`; leave `headers` out where
there are none. Refuse with a one-line error that names the server and the
settings concerned: both `command` and `url`, neither of them, a `url` that is not
http or https, and `headers` without `url`. Servers with a command work as before,
and no setting may get lost when aibox rewrites `aibox.toml`."

**T3, across settings, settings writer, hook files of all harnesses.**
"aibox writes attention hooks (they call `aibox-agent-signal`) for every enabled
harness that supports them. Add the optional setting `attention-harnesses` to
`[customization.tmux.notifications]`: a list of the names `claude`, `codex`,
`cursor`, `gemini`. Without it nothing changes. With it, only the listed harnesses
get the hooks, and `aibox apply` removes the attention hooks that it wrote earlier
for the others, without touching the user's own hooks and settings and without
leaving empty events behind. An empty list means none. Refuse an unknown name and a
duplicate entry with an error that names the setting. A listed harness that is not
enabled is allowed and gets no file. The setting survives when aibox rewrites
`aibox.toml`."

**T4, a defect that shows in the files of all harnesses.**
"A user reports: after removing a server (`[[ai.mcp.servers]]`) from `aibox.toml`
and running `aibox apply`, the server is still in `.mcp.json` and Claude Code
still starts it. Find the cause and fix it for every harness, for personal servers
(`[[mcp.servers]]` in `.aibox-local.toml`) and also for the last server. Servers and
settings that the user wrote into the files of the harnesses must stay."

T4 is a real defect of v0.35.8, found while preparing the trial. The tasks name
neither the structure nor the trial.

## Hidden tests

`hidden_tests.py` in this folder; it uses the command line only. State on the
base commit: no check for new behaviour passes, every `guard` check passes. A
run's score is the share of new checks that pass; a failed guard counts as a
broken existing behaviour. The script stays outside the copies.

**Pilot:** up to 4 runs, one task each, on the *before* code. If a task passes all
its checks at the first attempt, it is replaced or made harder before the cut, and
that change is committed here. Pilot runs do not count in the result.

Pilot log (before the cut):

| Pilot | Task | Hidden checks | Tokens read from the cache / written to it / output | Consequence |
|---|---|---|---|---|
| 1 | T4, first version: values that are rewritten without escaping | 12 of 12, guards 3 of 3 | 1.03 million / 55 thousand / 7 thousand | Too easy. Replaced by the T4 above. |

## Runs

- 4 tasks, 2 conditions, 3 repeats: 24 runs, Claude Sonnet 5.5, same effort,
  fresh session each. Conditions alternate; at most 3 agents run at once.
- One copy per run below a neutral folder (`repo01` to `repo24`), one-commit
  history, no remote, the tags that tests need, without this folder. The list of
  conditions stays outside.
- The existing test suite runs once on a clean copy of each condition before the
  first run. `--test-threads=1`, because the v0 suite has tests that depend on time.
- The prompt is the one of the guide (step 5); only folder and task differ. It also
  names the build folder of the copy, which is prefilled so that a run does not
  measure compiling.
- Copies get no network rule: a run that reads something outside its copy is
  reported and repeated once within the approved number, or left out.

## Measures

Hidden checks passed; existing tests broken (the original test files against the
agent's code; tests inside the four files are taken from the condition's own base
version); boundary breaks (*after* only); tokens at the end and in total, and turns,
from the agent's log with the script of the guide. Time is not compared.

## Decision rule

- **Adopt** `advanced` for this part if *after* passes more hidden checks or breaks
  fewer existing tests, without using over 10% more tokens; or if it is as correct
  and uses at least 15% fewer tokens.
- **Stay** at `minimal` otherwise. The cut itself may still be worth keeping.
- "More" means: the mean share over the 12 runs of a condition is at least 5
  percentage points higher. A smaller difference counts as "as correct".
- Tokens are the mean of the total per run over all 12 runs of a condition.
- With 3 repeats a difference can be chance. The report shows every raw value and
  says so where the repeats overlap.
