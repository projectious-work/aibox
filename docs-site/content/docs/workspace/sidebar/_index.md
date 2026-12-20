---
title: "Harness sidebar"
description: "An optional narrow tmux pane that lists the harness panes of the current session with their state, how old it is and, where a qualified local source provides them, the context use and the account allowances."
weight: 90
---

# Harness sidebar

Specification `harness-sidebar@v2`, Feature `workspace/sidebar` version 1.0.0.

The harness sidebar is an optional, collapsible pane at the left of a tmux window. It lists the harness panes of the **current tmux session** and shows, for each, its state (`working`, `waiting for you`, `done`, `idle`, `error`, `stopped` or `unknown`), how old that state is and where it came from. Where a qualified local source provides them it also shows the context-window use of a pane and the account allowances of a harness (five-hour and weekly). Everything else says `unavailable` and why.

It is **observational**: the helper `aibox-sidebar` sends no prompt, no input, no signal and no key to any pane other than its own, approves no permission and starts, stops or manages no harness, container or workflow. It opens no network connection, starts no program but `tmux` and reads no credential, transcript, prompt or provider file.

## Turn it on

The sidebar is off by default. Two things turn it on, both:

1. Select the Feature in the Dev Container definition: `ghcr.io/projectious-work/aibox-features/workspace/sidebar:1`. It installs after `workspace/runtime` and `workspace/terminal`, depends on nothing and has one option, `version`.
2. Set `customizations.aibox.workspace.sidebar.enabled` to `true` (the key `workspace.sidebar.enabled` of the definition). The other keys of the section are `width` (20 to 60, default 30) and `showUnknown` (default true). The section is closed: any other key, a value of another type or a width below 20 is `definition_invalid`.

`examples/customized` does both. A changed setting applies at the next `open` (or `once`), not before.

Without the Feature there is no `aibox-sidebar`, no sidebar directory below `/usr/local/share/aibox`, no pane with the role `sidebar` and no option `@aibox_sidebar_*`. Without the terminal workspace Feature every command except `ingest`, `once` and `--version` exits 4 with `terminal_feature_missing`.

## Try it

In a started workspace (for the roadmap demo: `aibox up --project examples/customized --format json`, then, inside it):

```sh
aibox-sidebar once --format json
```

The document lists the harness panes, every metric as `available` or `unavailable` with a reason, and a `setup` member that says whether the Feature, the setting, the key snippet and the sources are in place. Without a reachable tmux it reports `harnesses` empty and `collection.ok` false and exits 0. `aibox-sidebar once --format text --width 40` prints what the pane would show.

## Pages

- [Controls](controls.md): the commands, the keys, the snippet, the width and the narrow-window behaviour.
- [Metrics](metrics.md): what each number means, when it is fresh, stale or expired, and every reason for `unavailable`.
- [Sources](sources.md): what each harness can tell the sidebar, how to wire the one metric source and what is not delivered.

## What v0 had

v0 had no harness sidebar; its word "sidebar" meant the Yazi pane at the left. It had a live status bar, an agent count, per-pane attention state and opt-in billable quota polling. The sidebar replaces the first three by the state of the harness panes; the quota polling (a billable request with an API key) and the admin usage rollup are not carried over, because a number that costs money to ask for or that is guessed does not belong in a status pane (see [Metrics](metrics.md)).
