---
title: "Sidebar metrics and freshness"
description: "What context, usage, fiveHour and weekly mean, when a value is fresh, stale or expired, and every reason for unavailable."
weight: 92
---

# Sidebar metrics and freshness

`harness-sidebar@v2`, Feature `workspace/sidebar` 1.0.0.

A metric is shown only if a documented local source supplied it, the source is qualified for that metric, the record is valid, fresh and of this pane or this account. Otherwise it reads `unavailable` and says why. A metric is **never estimated**: aibox computes nothing from a price, a transcript, a count of requests or keystrokes, a process figure or a provider API, and shows no zero, no percentage and no empty value for an unavailable metric.

## The four metrics

| Metric | Label | Scope | Meaning |
|---|---|---|---|
| `context` | `ctx` | one pane | Tokens now in the context window of the session of this pane (the sum of the input, cache-creation and cache-read tokens of the latest response) over the full window size of its model, and their ratio. This is not the provider's own `used_percentage`, which is relative to the auto-compact window, so the two numbers differ. The ratio is rounded half up and capped at 100. |
| `usage` | `use` | one pane | Tokens used by the session of this pane since it started. No source of this version provides it, so it is always `unavailable` with `no_source`. |
| `fiveHour` | `5h` | account | Share of the five-hour allowance of the account of the harness that the provider reports as used (rounded down, so 99.5 percent shows 99), and when the window resets. |
| `weekly` | `wk` | account | Share of the seven-day allowance, rounded down, and when the window resets. Same availability as `fiveHour`. |

`fiveHour` and `weekly` are **account-wide**: shared by every pane and every device of the account. They appear once per harness, however many panes run it, in the section `Accounts (all panes)`; where two records exist, the later observation wins. The provider reports them for some subscriptions only and only after the first reply of a session.

A figure shows a numerator and a denominator only where both are known, for example `12.3k/200k 6%`, and an allowance shows the time to its reset, for example `42% resets in 1h50m`.

## Freshness

Every state and every metric shows its age, counted from the time the source recorded the value, never from the time of reading.

| What | Rule |
|---|---|
| Collection | the header reads `Harnesses stale <age>` (the strip `HS!`) once the last successful collection is more than 10 seconds old, and never earlier; the last frame stays, with every age, stale flag, expiry and reset time recomputed |
| A `working` state | with no signal for more than 600 seconds it reads `no signal <age>` and the row is marked stale (a long tool run is legitimate, so it stays `working`); no other state is stale by age |
| A pushed metric | stale after more than 300 seconds: it shows the word `stale` and its age |
| A pushed metric | `unavailable` with `expired` after more than 3600 seconds |
| A clock | an observation more than 5 seconds in the future is `unavailable` with `clock_skew` (a state shows `unknown`, reason `clock differs`) |

The time of a metric is the **last change** of its values (or of the provider version), not the last time the status line ran: a status line that runs again with the same numbers never makes them look fresher. The boundaries are exact: age 300 is fresh and 301 stale, 3600 stale and 3601 expired.

## Why a metric is unavailable

The reason is the first check that fails, in this order:

| Reason | Means |
|---|---|
| `no_source` | no source of this version provides the metric for this harness (every harness but claude, and `usage` for all) |
| `source_not_qualified` | a source exists but this metric is `unverified` in the pins of the Feature |
| `not_configured` | no record: you have not wired the source, or the pane has not reported yet |
| `invalid_record` | the record is not valid |
| `version_not_qualified` | the provider version that wrote the record is not the verified major.minor, or is unknown |
| `clock_skew` | the record is dated in the future |
| `expired` | the record is older than 3600 seconds |
| `not_provided` | the record exists and the provider did not supply this metric (for example no `rate_limits` on an API-key account) |
| `window_reset` | the window of an allowance has reset since the record was written (a reset time that is not later than the clock) |

Two metrics of one row with the same reason share one line. A metric that is available never shows the word `unavailable`.

## What the state means

The state of a pane is the attention state that `aibox-agent-signal` already records in the pane options of the terminal workspace; the sidebar adds no hook and no signal. A pane with no signal is `unknown` (`no signal yet`), never `idle`. `waiting for you` comes only from a recorded `question`, never from low CPU, a stopped process, a prompt pattern or a transcript. A pane is `stopped` where it is dead (`pane ended`) or where a shell is in its foreground and it did not record `working` or a question (`process exited`, or `exited with error` after a recorded `error`); a pane that recorded `working` is never stopped by its foreground command.
