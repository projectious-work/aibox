# V1-22 host runs on linux/amd64, candidate c53e375e

| Field | Value |
| --- | --- |
| Phase | V1-22 |
| Source commit | `c53e375ecd51b2b2a5383dafc9547a44ce09aed0` |
| Target cell | T04: linux/amd64 host, Docker Engine 29.10.2, Dev Container CLI 0.89.0 |
| `aibox` | SHA-256 `d7c20f7acb27b67852ff86eb70ae72284fbc9b4b2ae28dbd7bdad76cb024b0c5` |
| `aibox-audio` | SHA-256 `401b60b2836be52f2161fca729234f87a3bb4afd754074224f2a3602205db477` |
| Date | 2026-12-31 |
| Actor | Claude (agent) |
| Disposable host | The owner confirmed on 2026-12-31 that the cloud machine is disposable, for all V1 host runs of that day. `--operator-is-human` was not used. |

Both executables are bit-identical to those of candidate `c55a370e`. Between the
two commits only `workspace/review/pins.json`, documentation, tests and harness
scripts changed. The results of V1-08, 09, 10, 14 and 15 in
[`../V1-22-c55a370e`](../V1-22-c55a370e/README.md) therefore carry over; they were
not repeated.

## Results

The harness scripts come from later commits of the branch than the candidate,
because the runs showed faults in them. The column names the commit.

| Run | Folder | Harness | Start and end (UTC) | Result |
| --- | --- | --- | --- | --- |
| V1-11 | `V1-11/first-run` | `71b15708` | 11:57:06 to 12:01:24 | failed: the script looked at tmux before the session existed |
| V1-11 | `V1-11` | `e8c63161` | 12:03:02 to 12:07:49 | 68 of 78 checks passed; 9 need a person; `wideTerminalBothRows` failed |
| V1-11 | `V1-11/repeat-J-TW-25` | `460c31d3` | 12:32:21 to 12:36:05 | J-TW-25 passed, all 46 checks |
| V1-13 | `V1-13` | `2ff776ca` | 12:10:47 to 12:30:17 | J-PV-30 to J-PV-35 passed; J-PV-36 and J-PV-37 passed all checks except one each that needs a person; J-PV-38 is not counted |
| V1-13 | `V1-13/repeat-J-PV-38` | the commit of this record | 12:31:02 to 12:32:04 | J-PV-38 passed |
| V1-16 | `V1-16` | before `460c31d3` | 12:14:25 to 12:15:12 | J-DR-30, J-DR-33, J-GD-30 and J-GD-32 passed; J-DR-31, J-DR-32 and J-GD-31 failed |
| V1-16 | `V1-16/repeat-J-DR-32` | `460c31d3` | 12:16:46 to 12:16:55 | J-DR-32 passed |
| V1-17 | `V1-17` | `c53e375e` | 11:45:14 to 11:56:23 | J-SB-18 failed one check; J-SB-20 failed one check |
| V1-17 | `V1-17/repeat-J-SB-20` | `e8c63161` | 11:56:58 to 12:07:11 | J-SB-20 passed |
| V1-18 | `V1-18` | `1cbb8440` | 11:43:39 to 11:48:37 | J-RV-18 and J-RV-20 passed; J-RV-19 failed `lazygit_starts` |
| V1-18 | `V1-18/repeat-J-RV-19` | `dc7fbb49` | 11:52:34 to 11:55:48 | J-RV-19 passed |

V1-12 ran on another cloud machine. Its record is `evidence/v1/V1-22-773e0902`.
The JSON files are the unchanged output of the scripts.

## Failed and not run

- J-TW-24 and J-TW-26: Ghostty and a real Claude session need a person (9 checks).
- J-TW-25, `wideTerminalBothRows`: the script searched the header in the last rows
  of the screen; PowerKit shows it in the first rows. The repeat checks the two
  header rows where they are.
- J-DR-31 failed and cannot pass on this machine. It has cgroup v1, and doctor reads
  the files of cgroup v2; it reports the resource check as `unavailable`, not as
  passed. The journey needs a host with cgroup v2.
- J-DR-32 failed in the first run because the script changed the definition before
  the build that it interrupts. aibox refuses such a build without a confirmation.
- J-GD-31 failed: a `dependsOn` on a local `./` key resolves in the right order, but
  the guide `adapt-feature.md` still says that the behaviour is not recorded. The
  owner of the release keeps the guide as it is for the beta.
- J-SB-18 failed only `terminal_journeys_unchanged`. That check needs passing evidence
  of V1-11 and V1-12, and both hold steps for a person. J-SB-19 needs a person.
- J-SB-20 failed at first because the script timed `docker exec` together with the
  sidebar: `docker exec` alone takes 119 ms (median) on this machine. The repeat times
  the command in the container, with the same bound.
- J-RV-19 failed at first, twice (the second time from 11:49:00 to 11:52:17 with the
  same result, to see the reason). The workspace writes the theme selection when it
  starts, so the next login shell renders the review files again (RV-087); the script
  took that for a change by lazygit.
- J-PV-36 `browserShowsPdfAndReloads` and J-PV-37 `clientForwardsPort` need a person.
- J-PV-38 in the folder `V1-13` says "pass" but does not count: the disk in memory was
  full during its last part and the script stopped (`no space left on device`) before it
  could record the failure. The script now records the failure first. The repeat with
  enough space passed.

## Known limitation

The tmux workspace starts in about 3.6 s on the idle machine and in up to 5.0 s under
load. The limit is 5 s (TW-271). See `docs/dev-notes/V1-11-terminal-workspace.md`.

## Deviations of the machine from a plain Docker host

- The deviations in the record of `c55a370e` hold here too: a wrapper around `runc`
  mounts the CA of the gateway, one engine per run, the HTTPS proxy of the machine.
- In the V1-13 runs the wrapper also set `UV_NATIVE_TLS=true` and the address of the
  proxy in every container.
- The Features of the candidate are not published. V1-16 and V1-17 took them from a
  local registry (`--feature-registry`); V1-11 and V1-13 publish them to a registry of
  their own.
- V1-16 ran through a small wrapper that only logs the commands of the script.
  `--upstream-version 0.50.15` and local copies of the k9s archives replaced a download.
- `strace` was added to the containers of V1-17 as a tool of the test.
- The disk of the machine was full. V1-13 and the repeat of J-TW-25 used a Docker data
  folder in memory (tmpfs). A first run of V1-13 was stopped for lack of space and is
  not counted. Nothing was removed for it.
