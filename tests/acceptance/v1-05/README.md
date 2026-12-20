# V1-05 AC-TOOLS acceptance suite: host run

Acceptance tests for every `AC-TOOLS/*` item in
[chapter 5](../../../docs/product/v1/05-acceptance.md#ac-tools--complete-optional-tool-matrix),
planned from [the catalog](../../../docs/specs/tool-catalog/v1/catalog/v1-05-features.json) and
evaluated as [chapter 8](../../../docs/product/v1/08-native-artifacts.md#tool-feature-interface)
defines. Acceptance needs one run on each supported target in the default
sampled scope; `--scope full` builds every Feature for the error items and runs
on the owner's command.

## Prerequisites

- **Docker**: a working `docker` CLI and daemon whose architecture is the
  target you run (`amd64` for `debian-13-amd64`, `arm64` for
  `debian-13-arm64`). A run makes about 184 container builds per target, or
  466 with `--scope full`, up to `--jobs` at once, and needs tens of gigabytes
  of image space. Port 5000 on localhost must be
  free.
- **Python 3.10 or later.**
- **Dev Container CLI 0.89.0 and Node.** The runner starts them itself by
  default. It unpacks `tools/vendor/devcontainer-cli-0.89.0.tgz` and downloads
  Node 20.19.5, checking both SHA-256 digests the same way as the V1-04 host
  verifier. It then puts them first on `PATH` as `devcontainer` and `node` for
  the publish script. To use your own installation instead, pass
  `--cli-from-path`. The runner checks that `devcontainer --version` prints
  `0.89.0`.
- **Registry image**: `registry:2.8.3` by default. Use `--registry-image` for
  another OCI Distribution image. The image and its digest are recorded in the
  evidence.
- **aibox binary for `AC-TOOLS/inspect`**: built from this checkout in
  `golang:<go.mod version>` unless you pass `--aibox PATH`.
- **Publish script**: `scripts/v1-05-features.sh` from the implementation
  branch. The run fails if it is missing.
- **Network access**: Docker Hub (base images), ghcr.io (upstream Features),
  snapshot.debian.org, the producer download sites in the catalog, and
  nodejs.org when the CLI is bootstrapped.

## Run

From a clean checkout of the integration branch, run one command per
architecture:

```sh
tests/acceptance/v1-05/run-host.sh debian-13-arm64   # on an arm64 Docker host
tests/acceptance/v1-05/run-host.sh debian-13-amd64   # on an amd64 Docker host
```

Each run does the following:

1. Starts a registry on `localhost:5000`.
2. Runs `scripts/v1-05-features.sh publish --registry localhost:5000/aibox-features`.
3. Builds each planned workspace from `docs/specs/tool-catalog/v1/fixtures/v1-05-base`, or from
   an unsupported-target fixture.
4. Runs the checks as the remote user (`devcontainer exec`) and as root
   (`docker exec --user root`).
5. Removes that run's containers, images, workspaces and registry.

The exit status is 0 only when every planned test passed and cleanup
succeeded. If the selected target does not match the Docker daemon, the run
is refused.

## Evidence

Each run writes a new directory, by default
`$HOME/aibox-v1-05-evidence/<target>-<UTC time>`; `--output ABS_DIR` sets
another location. The directory contains:

| File | Content |
|---|---|
| `evidence.json` | Source commit, host, target, Docker version and architecture, CLI and Node runtime, registry image and digest, publish result, and one result per test ID |
| `summary.txt` | Counts per item and every test that did not pass |
| `cli-runtime.json` | Pinned CLI and Node identity |
| `publish.log`, `host.log` | Publish and setup transcripts |
| `builds/<key>.log`, `tests/*.log` | Per-build Dev Container CLI, probe and inspection transcripts |

## Partial runs and planning

```sh
tests/acceptance/v1-05/run.sh --list --target debian-13-amd64      # every planned test ID
tests/acceptance/v1-05/run.sh --dry-run --item stack                # builds with their Feature selections
tests/acceptance/v1-05/run-host.sh debian-13-arm64 --item present,version --feature 'python/*'
tests/acceptance/v1-05/run.sh --item trace                          # offline, no Docker
```

`--item` takes AC-TOOLS items, `--feature` takes glob patterns for Feature or
smoke IDs, and `--test` takes glob patterns for full test IDs. A partial run
is diagnostic only; acceptance needs a run of every item.

`--jobs` sets how many builds run at once; the default comes from the host's
CPUs and memory, with at most 4. Parallel builds share the engine's image store
and remove their images at the end of the run, so a run needs more space than
with `--jobs 1`. The run stops before its next build, and fails, when a container
cannot be removed or the cgroup reaches 80% of its `pids.max`, which counts
threads. A build that takes a Feature step from the Podman layer cache
fails, because a small Podman 5.4.2 build reused a `RUN --mount` layer built from
other content. Temporary build
data goes to the system temporary directory unless you pass `--work-dir`, so give
it room for several builds at once.

### Time limits, a stalled engine and resuming

Every command has a time limit: a `devcontainer` build, `up` or `exec` 1800 s
(`--build-timeout`; the slowest passing amd64 build under translation took
610 s), a probe run 120 s plus 610 s per probe, an ordinary engine command
300 s, a cleanup command 120 s, publishing 1800 s. A command that runs over
is killed with its whole process group and its tests fail.

A watchdog asks the engine `info` once a minute with a 30 s limit. After three
misses in a row the run aborts: it kills the commands in progress, marks the
tests of those builds `not-run`, writes the misses and host facts (disk,
memory, load, the engine service and its journal) to `engine-stall.log`,
skips engine cleanup and fails. Discard the machine after such a run. The
2026-11-11 amd64 run lost five hours to an engine that stopped answering
while four builds were in progress; with these limits it would have stopped
after about four minutes.

Each result is appended to `results.jsonl` when it exists, and `run.json`
names the run, commit, target, scope and engine. `--resume DIR` takes the
passed records of the earlier run in `DIR` for every build whose tests all
passed there, and rebuilds the rest. It refuses an earlier run of another
commit, target, scope or engine kind, or from a dirty checkout. A taken record
keeps `carriedFrom` with the run that produced it, and `evidence.json` names
the earlier run under `resumedFrom`; hand in both evidence directories.
Through the OrbStack scripts the Mac's evidence folder is visible in the
machine, so pass the earlier run directory after `--`:

```sh
./run-amd64-acceptance.sh V1-05 --branch main -- \
  --resume "$PWD/amd64-evidence/v1-05/<time>/<run directory>"
```

`--feature` filters the sampled plan, so a Feature outside the sample may plan
no error tests; add `--scope full` to select it. `AC-TOOLS/guards` runs the
component tests in `features/test/` and also fails when any aibox Feature lacks a
guard test or a test is skipped. It needs the same Node as the CLI, so `--item
guards` still bootstraps it unless you pass `--cli-from-path`.

## Unit tests

```sh
cd tests/acceptance/v1-05 && python3 -m unittest discover -s unit -t .
```
