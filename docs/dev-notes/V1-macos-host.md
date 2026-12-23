# v1.0 on macOS (Apple silicon)

v1.0 supports Linux amd64 and macOS on Apple silicon. This note records the
audit of the host code (`cmd/aibox` and what it imports) for macOS. Nothing
here was run on a Mac: the findings come from the code, from tests on Linux
with injected facts and from cross-compilation.

## Open: programs below a group-writable folder (needs the specification)

`operation-core@v1` OPC-083 refuses an executable one of whose parent
directories is writable by group or others, except a sticky directory owned by
root (`internal/process/resolve_unix.go`). On macOS `/Applications` is
`root:admin 0775`, so every program inside an application bundle there is
refused, OrbStack's and Docker Desktop's `docker` included: the links in
`/usr/local/bin` and `~/.orbstack/bin` resolve into the bundle. Homebrew's
folders are often group-writable by `admin` as well.

The rule is frozen, so the code is unchanged. Proposed wording for a new
version of `operation-core`:

> `ResolveExecutable` shall refuse an executable one of whose parent
> directories is writable by others, or writable by its group, except a sticky
> directory owned by root and, on macOS, a directory that is writable by its
> group and not by others, whose owner is root or the effective user and whose
> group is `admin` (gid 80).

Reasoning: a member of `admin` can become root with `sudo`, so refusing what
`admin` can write adds no boundary against that account. The exception gives no
right to group `staff` or any other group, none to others, and none for a
folder of a third user. What it gives up: another administrator of the same
Mac could replace the program without typing a password, and so could a process
of an administrator account that has not used `sudo`. Where the effective user
is that administrator, this is the trust that aibox already places in files
that the effective user owns. The file itself must still be owned by root or
the effective user and be writable by neither group nor others (OPC-082).
The rule for the policy file and its parents (LC-080) stays as it is.

## Fixed

- The login name (`principal`) came from `/etc/passwd`, which does not hold
  normal macOS accounts. It now comes from libSystem on darwin.
- Paths were compared as text. The default volume finds a name in any case and
  Unicode form, `/etc`, `/tmp` and `/var` are links to `/private`, and the
  data volume appears a second time below `/System/Volumes/Data`. So a
  definition could mount the folder of the policy, of the records or of a broad
  path under a second name, and `~/Proj` and `~/proj` were two environments.
  `internal/project/spelling.go` gives one form. A folder that cannot be listed
  keeps the spelling given. A grant and `allowedRoots` must name the project;
  `allowedRoots` is respelled, a grant's `projectRoot` is compared as written,
  so write it as the disk holds it.

## Open: not verified without a Mac

- `internal/lifecycle/runtimechecks.go` compares the source of a bind mount
  as the engine reports it with the source in the definition. An engine that
  reports another path for the same folder (a `/host_mnt` prefix, for
  example) would make `up` stop the containers with `postcondition_failed`.
- What OrbStack and Docker Desktop put into `HostConfig` of a container that
  asks for nothing, against `forbiddenRuntime`.
- `fsync` of a directory on APFS (`internal/operation/record_unix.go`).

## Known limits

- The delegated children get `PATH` with the folder of the runtime and the
  system folders only (`internal/lifecycle/runtime.go`), without
  `/opt/homebrew/bin`: a `devcontainer` launcher that starts `node` through
  `/usr/bin/env` fails. The contract asks for a self-contained launcher.
- `internal/preview` and `cmd/aibox-sidebar` do not compile for darwin. Both
  run in the container; a release must not build them for macOS.
- `docs-site/content/docs/harnesses/_index.md` still says linux/amd64: the
  sentence is pinned by the harness contract (`check-harness-docs.py`).

## Checked, no change

`flock`, the log file and record store (`O_NOFOLLOW`, private modes, the owner
by effective user ID), process groups and signals of a child, the terminal
check, the settings paths, the engine endpoint from the Docker context, the
default workspace mount with `consistency`, the creation of files in a
migration (a hard link instead of `renameat2`), no listening socket of the
host program, no `open` or `xdg-open` call.
