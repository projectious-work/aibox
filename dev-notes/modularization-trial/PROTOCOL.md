# Trial protocol: does a module tree help agents in aibox v0?

Issue #575, guide `docs/guides/modularization-trial.md` of the company standards
v3.4.0. Written and committed before any code was cut. A later change of this
file is a deviation and is listed in the report.

## Part, budget and base

- **Part:** `cli/src/config.rs`, `container.rs`, `mcp_registration.rs` and
  `hook_registration.rs` (21,802 lines with their tests).
- **Approved by the owner on 2026-12-20:** these four files, Claude Sonnet 5.5,
  28 runs (24 runs and up to 4 trial runs) and 1 agent that cuts the code.
- **Changed by the owner on 2026-12-22:** Claude Sonnet 5.6 for the agent that cuts
  the code and for all runs, and up to 3 more pilot runs with harder tasks.
- **Base commit:** `50c8df8713087b06e312695047aa975c384395f9` (v0.35.8).
  *before* is this commit. *after* is the cut on top of it.
- The cut is not merged before the owner has seen the results.

## Tasks

The agent sees exactly the text between the outer quotes.

**T1, inside one future module (reading of the settings).**
"aibox silently ignores settings that it does not know, so a misspelled name in
`aibox.toml` or `.aibox-local.toml` has no effect and nobody notices. Make every
command that loads these files report each unknown setting on standard error, one
line each and only once: ``unknown setting `<path>` in <file name>``, followed by
``, did you mean `<name>` `` where a setting with a similar name exists in the same
place. The path is the full dotted path as written in the file; an entry of a list
is written as `latex.documents[0]`, counted from 0. An unknown table is one unknown
setting. The exit status stays as it is. Everything that aibox accepts today must
stay without a report."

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

**T3, in the settings writer, with an effect on every section.**
"When `aibox apply` rewrites `aibox.toml`, all comments that the user wrote are
gone. Keep them: every comment of the user stays where it was, in front of or
behind the setting, table, list entry or value it belongs to, exactly once, also
settings that the user commented out and comments at the end of the file, and also
where aibox moves an older setting to its present place. The comments that aibox
itself writes must not appear twice, a second `apply` changes nothing, and a file
without comments of the user looks as before. This holds for
`--standardize-config` too."

**T4, across settings, settings writer and the files of all harnesses.**
"Add two optional settings to an extra MCP server, in `[[ai.mcp.servers]]` of
`aibox.toml` and in `[[mcp.servers]]` of `.aibox-local.toml`: `enabled` (default
true) and `harnesses`, a list of harness names. A server goes only into the files
of the listed harnesses, a disabled one into none. When a server is limited,
disabled or removed later, or renamed, the next `aibox apply` removes it from every
file where it no longer belongs, also when it was the last one; today removed
servers stay there. Servers and settings that the user wrote into those files stay.
Both settings survive when aibox rewrites `aibox.toml`, and do not appear where the
user did not set them. Refuse an unknown name, a duplicate and an empty list with a
one-line error that names the server and the setting. A listed harness that is not
enabled is allowed and gets no file."

T3 and the removal part of T4 are real defects of v0.35.8, found while preparing the
trial. The tasks name neither the structure nor the trial.

## Hidden tests

`hidden_tests.py` in this folder; it uses the command line only. State on the
base commit: no check for new behaviour passes, every `guard` check passes. A
run's score is the share of new checks that pass; a failed guard counts as a
broken existing behaviour. The script stays outside the copies.

**Pilot:** up to 7 runs (4, then 3 more), one task each, on the *before* code. If a task passes all
its checks at the first attempt, it is replaced or made harder before the cut, and
that change is committed here. Pilot runs do not count in the result.

Pilot log (before the cut):

| Pilot | Task | Hidden checks | Tokens read from the cache / written to it / output | Consequence |
|---|---|---|---|---|
| 1 | T4, first version: values that are rewritten without escaping | 12 of 12, guards 3 of 3 | 1.03 million / 55 thousand / 7 thousand | Too easy. Replaced by the T4 above. |
| 2 | T1, first version: report all invalid values in one run | 9 of 9, guards 7 of 7 | 5.03 million / 358 thousand / 44 thousand | Too easy. Replaced by the T1 above. |
| 3 | T3, first version: choose the harnesses that get attention hooks | 14 of 14, guard 1 of 1 | 1.92 million / 110 thousand / 25 thousand | Too easy. Replaced by the T3 above. |
| 4 | T4, second version: removed MCP servers stay in the harness files | 12 of 12, guards 3 of 3 | 2.31 million / 150 thousand / 24 thousand | Too easy. Replaced by the T4 above. |
| 5 | T3, second version: keep the comments of the user | 17 of 18, guard 1 of 1 | 19.07 million / 1.77 million / 91 thousand | Kept. The miss is a real defect: a second `apply` removes one blank line. |
| 6 | T1, second version: report unknown settings | 20 of 20, no guards | 8.34 million / 1.06 million / 51 thousand | Passed at the first attempt. Kept, see below. |
| 7 | T4, third version: `harnesses` and `enabled` for an extra MCP server | 18 of 18, guards 2 of 2 | 14.73 million / 1.81 million / 51 thousand | Passed at the first attempt. Kept, see below. |

**Decision after the pilots (2026-12-22, before the cut):** the approved pilots are used
up. T1 and T4 passed at the first attempt and would have to become harder by the rule
above; they stay, because a third round needs more pilots. Sonnet 5.6 solves such tasks
almost completely on the *before* code, so the share of hidden checks can hardly show an
improvement. The trial then decides by tokens and by broken existing tests. The decision
rule below stays as it is.

**Correction of a hidden check:** pilot 7 first scored 17 of 18. The check "and comes back
when it is enabled again" changed the first `enabled = false` of the file, which belongs to
another section. It now changes that of the server. Base commit after the correction: 0 of 18,
guards 2 of 2.

A first start of pilot 5 was stopped after
about a minute, because its copy was not complete; it does not count as a run.

In pilots 5, 6 and 7, 15, 18 and 3 end-to-end tests ran out of time or were not finished on the loaded machine. v0 tests that
run out of time leave recorded tmux sessions behind, which slow the machine further.
Before the measured runs: end such leftovers between runs, run fewer agents at once,
and repeat tests that ran out of time on a quiet machine before they count as broken.

Pilot 1 ran on Sonnet 5.5. Pilots 2 to 4 ran on Sonnet 5.6 by mistake, before the
owner changed the model. T2 has no pilot.

## Runs

- 4 tasks, 2 conditions, 3 repeats: 24 runs, Claude Sonnet 5.6, same effort,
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

## Start of the measured runs (2026-12-23, before the first run)

- *before* is `50c8df871`, *after* is `78399b973` on `chore/v0-modularization-cut`:
  87 modules, the same 1347 test names, and a boundary check that fails on a forbidden use.
- *after* also has three lines in `AGENTS.md` that name the module map (`ARC-078`); in a
  repository with the standards their agent instructions do this, and v0 does not have them.
- **Limit of the cut:** calls between the four trees and the rest of the code still form
  cycles that existed before. `standards.py check` cannot run on this line.
- **Existing tests on clean copies:** *before* passed completely. In *after*, three tests
  that depend on time failed on a loaded machine: two passed when repeated alone; the third,
  `visual_themes_produce_tmux_signature_colors`, failed under load on both copies.
- **Deviation:** the owner wants the trial finished in parallel with other work, so the
  machine is not quiet during the runs. A test counts as broken only if it also fails
  when it is repeated on a quiet machine, and passes there on the unchanged copy.
- The helper that hides the container engine now leaves the fake engines of tests visible.
  In the pilots it hid them, which made four existing tests fail.
- **Deviation:** on 2026-12-23 the owner allowed up to 10 agents at once, so more than 3 runs
  may share the machine, always from both conditions.
- **Deviation (2026-12-23, before run 5):** in runs 1 to 4 the agents spent most of their time waiting
  for the complete test suite, which was up to ten times slower than on a quiet machine. From
  run 5 on, the prompt asks for the unit tests and the integration tests that fit the change, and the
  scoring runs the complete suite. Runs 1 to 4 are two complete pairs (T1 and T2, one run for
  each condition), so every pair was made with one and the same prompt. Times and turns of runs
  1 to 4 are not comparable with those of later runs.
- **Correction of a hidden test (2026-12-23, after run 7):** T4 demanded the words "duplicate" and
  "empty" in the refusals, which the task text does not ask for. The test now also accepts "twice",
  "more than once", "repeat", "at least one" and "no harness". It applies to every run.
- **Shared folder for temporary files (2026-12-23, found after run 15):** the runs up to 17 kept logs and helper scripts in
  one shared folder. The transcripts of runs 2, 3, 5 and 7 to 17 show no access to another copy or to this plan, and no
  file name that two runs used at the same time (runs 13, 14, 16 and 17 were still going). From run 18 on, each
  instruction names a folder inside the run's own copy.
- Order: the condition that comes first changes from task to task and from repeat to repeat.
