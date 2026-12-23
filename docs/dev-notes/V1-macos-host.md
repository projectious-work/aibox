# v1.0 on macOS (Apple silicon)

v1.0 supports Linux amd64 and macOS on Apple silicon. This note records the
audit of the host code (`cmd/aibox` and what it imports) for macOS. Nothing
here was run on a Mac: the findings come from the code, from tests on Linux
with injected facts and from cross-compilation.

## 2026-12-23 Programs below a folder of the group `admin`

`operation-core@v1` OPC-083 refused every program below a folder that its group
can write. On macOS `/Applications` is `root:admin 0775`, so OrbStack's and
Docker Desktop's `docker` were refused. `operation-core@v2` accepts such a
folder, on macOS only, where root or the effective user owns it and its group
is 80. The exception is for folders; the file keeps OPC-082. The rules are in
`internal/process/resolve_unix.go` and decide every case of
`fixtures/executable-ancestors.json` from injected facts. The rule for the
policy file and its parents (LC-080) is unchanged.

Looked at as an attacker:

- A folder or file exchanged during the check: the walk and the open follow no
  link, a FIFO does not hold the open, and the folders and the name are
  examined again after the hashing. An exchange between this and the start of
  the program stays possible for an account that may write one of the folders:
  aibox starts a program by its path.
- Links on the way (`/usr/local/bin/docker`, `~/.orbstack/bin/docker`): the
  folders of the resolved path are examined, as OPC-083 says, not the folders
  that hold the links. Who can write such a folder chooses which program is
  run, among those that OPC-082 accepts: any program of root or of the user,
  a shell included. aibox starts the resolved path.
- The group of the file plays no part: a file that its group can write is
  refused, also with group `admin`.
- The owner of a folder that neither group nor others can write is not
  examined, so a folder of a third account is accepted, as in v1, although its
  owner can exchange what it holds.
- An access control list of macOS can give rights that the mode does not show.
  It is not read.

## 2026-12-23 Fixed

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

## 2026-12-23 Open: not verified without a Mac

- `internal/lifecycle/runtimechecks.go` compares the source of a bind mount
  as the engine reports it with the source in the definition. An engine that
  reports another path for the same folder (a `/host_mnt` prefix, for
  example) would make `up` stop the containers with `postcondition_failed`.
- What OrbStack and Docker Desktop put into `HostConfig` of a container that
  asks for nothing, against `forbiddenRuntime`.

Neither is answered by documentation: OrbStack's page on file sharing
(`https://docs.orbstack.dev/docker/file-sharing`) says nothing about what the
engine reports. A post on the Docker forum, not documentation, says that
Docker Desktop keeps `/host_mnt/...` internally and turns it back in
`docker inspect`
(`https://forums.docker.com/t/macos-docker-bind-mount-reports-incorrect-free-space/137982`).
The refusal now ends with the reported value and the expected one, so one run
on a Mac shows the cause.
- `fsync` of a directory on APFS (`internal/operation/record_unix.go`).

## 2026-12-23 Known limits

- The delegated children get `PATH` with the folder of the runtime and the
  system folders only (`internal/lifecycle/runtime.go`), without
  `/opt/homebrew/bin`: a `devcontainer` launcher that starts `node` through
  `/usr/bin/env` fails. The contract asks for a self-contained launcher.
- A release for macOS holds `cmd/aibox` and the host copy of `cmd/aibox-audio`
  (AU-051). The other commands run in the container. `aibox-copy`,
  `aibox-pdf-server`, `aibox-preview`, `aibox-tex` (all through
  `internal/preview`) and `aibox-sidebar` do not compile for darwin and must
  not be built for it.
- `docs-site/content/docs/harnesses/_index.md` still says linux/amd64: the
  sentence is pinned by the harness contract (`check-harness-docs.py`).

## 2026-12-23 Checked, no change

`flock`, the log file and record store (`O_NOFOLLOW`, private modes, the owner
by effective user ID), process groups and signals of a child, the terminal
check, the settings paths, the engine endpoint from the Docker context, the
default workspace mount with `consistency`, the creation of files in a
migration (a hard link instead of `renameat2`), no listening socket of the
host program, no `open` or `xdg-open` call.
