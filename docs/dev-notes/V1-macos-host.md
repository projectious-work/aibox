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

- A folder, link or file exchanged during the check: the way is walked and
  examined again after the hashing and compared. An exchange between this and
  the start of the program stays possible for an account that may write one of
  the folders: aibox starts a program by its path.
- Links on the way (`/usr/local/bin/docker`, `~/.orbstack/bin/docker`): after
  the review of `operation-core@v2` every folder in which a component is looked
  up is examined, a link belongs to root or the user and lies outside the
  project (OPC-083, OPC-086), and no mount may be or hold a link (OPC-087).
- Every such folder belongs to root or the user, also one that nobody else can
  write.
- The group of the file plays no part.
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

## 2026-12-23 Review, round 1

- `/System/Volumes/Data` is `/`; `/System`, `/System/Volumes`, `/private` and
  `/Volumes` are refused as sources like the other broad folders.
- A protected folder is met where the system finds the same folder, also below
  one that cannot be listed, and absent names are compared whatever their case.
  Absent names that are not ASCII are not compared in another Unicode form.
- A project root below the data volume is written as the system volume shows it.
- The refusal of a program of the policy names the path and the reason.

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
  system folders only, without `/opt/homebrew/bin`. A launcher finds `node` in
  its own folder first; a launcher that is configured by its resolved path
  below `lib/node_modules` finds none and is refused.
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

## 2026-12-23 operation-core@v2 and environment-lifecycle@v5 (frozen)

- Owners without an account are trusted (OPC-089): `internal/process/account*.go`.
  The Node of this dev container (owner 1001) starts the launcher.
- Interpreters and shims (OPC-097 to OPC-099): `interpreter.go`,
  `script_unix.go`. The launcher is started by the interpreter (LC-011).
- Mounts may not be or hold an interpreter, a link to it or a searched folder.
- LC-391 compares by file identity. Absent names are compared in NFD with
  `golang.org/x/text/unicode/norm`, a new direct dependency (catalogue updated).
- `..` in a configured path counts as a lookup in the folder that is left.

### Only a Mac can show (for the host script)

1. `docker` and `docker compose` of OrbStack and Docker Desktop are accepted:
   `admin` folders below `/Applications`, links in `/usr/local/bin` and
   `~/.orbstack/bin`, and a wrapper script, if one of them is one.
2. The CLI 0.89.0 installed with npm of Homebrew, nvm, asdf and Volta starts
   and answers `--version`; a shim of asdf or Volta is refused with the reason.
3. An owner without account is trusted and another account is not
   (`user.LookupId` of the static binary).
4. A program that the user may not execute is skipped in the search
   (`faccessat` with `AT_EACCESS`).
5. A mount of each of the five folders of LC-391, of the policy folder through
   `/System/Volumes/Data`, in another case and in NFD is refused; a project
   below `~/Documents` still works.
6. What `docker inspect` reports as bind source and `HostConfig`.
7. The login name of the principal, and `fsync` of a directory on APFS.

## 2026-12-23 Review, round 2

- A `#!` path is used as written; `..` behind a link is left to the system.
- LC-072 also holds where a source lies below a folder that is the root by file
  identity (another spelling, a link to the root), on every system.
- `/System/Volumes/Data` is removed from a root only where the short path is the
  same folder without links (folders of `synthetic.conf`).
- The policy file, `allowedRoots` and files below `/private/tmp` are compared
  with the root as protected paths are.

Limit of the contract: only the launcher and its interpreter are examined. A
`#!/bin/sh` wrapper that starts `node` itself finds it in the `PATH` of the
child, unchecked, and the other files of the CLI are neither in the input digest
nor protected as files (a mount of them needs approval).

For the host run, also: does the engine follow `../proj/data` and which
spelling does `docker inspect` report; is `/.vol/DEVICE/INODE` accepted as a
mount source; what `user.LookupId` answers while a directory server is away;
whether listing `~/Documents` asks for permission; a project below a folder of
`synthetic.conf`; the Volta layout with the real program.

### golang.org/x/text

| | |
| --- | --- |
| Version | v0.40.0 (`go.sum` pins it); it raises `golang.org/x/sync` to v0.22.0 |
| Use | `unicode/norm`: absent names that differ in Unicode form (LC-391) |
| Licence | BSD-3-Clause, The Go Authors; in `THIRD-PARTY-NOTICES.md` (the release archives do not carry it yet) |
| Weight | the normalization tables of one package; pure Go, no cgo |

- The escape rule of LC-389 is per file: `A=C:\new\0dir` without quotes is
  refused too where a double quote stands elsewhere in the file, as the
  contract says.
