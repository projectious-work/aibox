#!/usr/bin/env sh
# One V1-07 host run for linux/amd64 with Docker:
#   tests/acceptance/v1-07/run-host.sh debian-13-amd64 --output ABS_DIR [runner options]
# Meant for a fresh disposable Debian 13 amd64 machine (tests/acceptance/run-orbstack-amd64.sh V1-07
# --interactive). It installs the tools of the host journeys from a pinned Debian snapshot (apt verifies
# the signed Release files) and from checksum-verified downloads (Node) and the checked-in, checksummed
# Dev Container CLI 0.89.0 archive, records every version, then runs
#   scripts/verify-v1-07-host.py --confirm-disposable --evidence ABS_DIR ...
# J-CT-14 asks the human operator, on the terminal, to read the review card and type approve.
# Runner options are passed to the harness (see scripts/verify-v1-07-host.py --help). Own options:
#   --no-install   skip the installation (the tools are already there)
#   --reviewer NAME  who reviews the card (recorded as a hash only; default: the user name)
set -eu
usage() { echo "usage: $0 debian-13-amd64 --output ABS_DIR [--no-install] [runner options]" >&2; exit 2; }
[ $# -ge 1 ] || usage
target=$1; shift
[ "$target" = debian-13-amd64 ] || { echo "error: only the target debian-13-amd64 is qualified" >&2; usage; }
output=""; install=1; reviewer=""; pass=""
while [ $# -gt 0 ]; do
  case "$1" in
    --output) output=${2:?--output needs a path}; shift 2 ;;
    --output=*) output=${1#--output=}; shift ;;
    --no-install) install=0; shift ;;
    --reviewer) reviewer=${2:?--reviewer needs a name}; shift 2 ;;
    *) pass="$pass '$(printf '%s' "$1" | sed "s/'/'\\\\''/g")'"; shift ;;
  esac
done
case "$output" in /*) ;; *) echo "error: --output must be an absolute path" >&2; usage ;; esac

here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
repo=$(CDPATH= cd -- "$here/../../.." && pwd -P)

# Pins. Node and the CLI archive are the ones scripts/verify-v1-04-host.py pins.
SNAPSHOT=20261028T000000Z
NODE_VERSION=20.19.5
NODE_SHA256=4eba5fbe1fb10753bc06e42f001a91c5cec16798b7764a3e9257adc59af47fe1
CLI_VERSION=0.89.0
CLI_SHA256=49c7d71d40058f89e1fd8b019a193ed4215b7fc773c0f6273f7032a46cd33f4b
CLI_ARCHIVE="$repo/tools/vendor/devcontainer-cli-$CLI_VERSION.tgz"
SOPS_URL_DEFAULT=https://github.com/getsops/sops/releases/download/v3.13.3/sops-v3.13.3.linux.amd64
SOPS_SHA256_DEFAULT=e5bec3346a873ae91d871550f3e698c1aad962aff462a080e40f25fde17fef6b
# Exact versions verified in the snapshot (with the dependency that must match, libzstd1); installed with
# --allow-downgrades because the OrbStack wrapper installed Docker, Git and Python from the live mirror first.
PINNED="docker.io=26.1.5+dfsg1-9+deb13u1 docker-buildx=0.13.1+ds1-3 openssh-client=1:10.0p1-7+deb13u4 age=1.2.1-1+b5 zstd=1.5.7+dfsg-1 libzstd1=1.5.7+dfsg-1"
# No version was verified for these: they stay as installed (from the live mirror) and are recorded as such.
UNPINNED="ca-certificates curl git python3 xz-utils iptables docker-cli"

say() { printf '\n==> %s\n' "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

[ "$(uname -s)" = Linux ] || die "this host run is for Linux"
[ "$(uname -m)" = x86_64 ] || die "expected x86_64, got $(uname -m)"
[ -r /etc/os-release ] && . /etc/os-release
[ "${ID:-}" = debian ] && [ "${VERSION_ID:-}" = 13 ] || die "expected Debian 13, got ${PRETTY_NAME:-unknown}"
[ "$(id -u)" != 0 ] || die "run as a normal user (the harness refuses root)"
mkdir -p "$output"
tools="$HOME/aibox-v1-07-tools"
mkdir -p "$tools/bin" "$tools/dl"
versions="$output/tool-versions.txt"
: > "$versions"

sudo_() { if command -v sudo >/dev/null 2>&1; then sudo "$@"; else die "sudo is needed to install packages"; fi; }

if [ "$install" = 1 ]; then
  say "Installing packages from the Debian snapshot $SNAPSHOT"
  list="$tools/snapshot.list"
  {
    echo "deb [check-valid-until=no] http://snapshot.debian.org/archive/debian/$SNAPSHOT/ trixie main"
    echo "deb [check-valid-until=no] http://snapshot.debian.org/archive/debian/$SNAPSHOT/ trixie-updates main"
    echo "deb [check-valid-until=no] http://snapshot.debian.org/archive/debian-security/$SNAPSHOT/ trixie-security main"
  } > "$list"
  apt_opts="-o Dir::Etc::sourcelist=$list -o Dir::Etc::sourceparts=- -o Acquire::Check-Valid-Until=false"
  # shellcheck disable=SC2086
  sudo_ env DEBIAN_FRONTEND=noninteractive apt-get $apt_opts update
  # shellcheck disable=SC2086
  sudo_ env DEBIAN_FRONTEND=noninteractive apt-get $apt_opts install -y --no-install-recommends --allow-downgrades $PINNED $UNPINNED
  # sops is not in the pinned Debian snapshot: the official release binary, checksum verified.
  # AIBOX_SOPS_URL and AIBOX_SOPS_SHA256 override both.
  SOPS_URL=${AIBOX_SOPS_URL:-$SOPS_URL_DEFAULT}
  SOPS_SHA=${AIBOX_SOPS_SHA256:-$SOPS_SHA256_DEFAULT}
  if [ ! -x "$tools/bin/sops" ]; then
    curl -fsSL "$SOPS_URL" -o "$tools/dl/sops"
    echo "$SOPS_SHA  $tools/dl/sops" | sha256sum -c -
    install -m 0755 "$tools/dl/sops" "$tools/bin/sops"
  fi
  if ! command -v docker >/dev/null 2>&1; then die "docker is not installed"; fi
  sudo_ systemctl enable --now docker 2>/dev/null || sudo_ service docker start || true
  groups | tr ' ' '\n' | grep -qx docker || sudo_ usermod -aG docker "$(id -un)"

  say "Node $NODE_VERSION (checksum verified)"
  if [ ! -x "$tools/bin/node" ]; then
    f="node-v$NODE_VERSION-linux-x64.tar.gz"
    curl -fsSL "https://nodejs.org/dist/v$NODE_VERSION/$f" -o "$tools/dl/$f"
    echo "$NODE_SHA256  $tools/dl/$f" | sha256sum -c -
    tar -xzf "$tools/dl/$f" -C "$tools/dl" "node-v$NODE_VERSION-linux-x64/bin/node"
    install -m 0755 "$tools/dl/node-v$NODE_VERSION-linux-x64/bin/node" "$tools/bin/node"
  fi

  say "Dev Container CLI $CLI_VERSION (checked-in archive, checksum verified)"
  echo "$CLI_SHA256  $CLI_ARCHIVE" | sha256sum -c -
  rm -rf "$tools/cli"; mkdir -p "$tools/cli"
  tar -xzf "$CLI_ARCHIVE" -C "$tools/cli"
  printf '#!/bin/sh\nexec "%s/bin/node" "%s/cli/package/devcontainer.js" "$@"\n' "$tools" "$tools" > "$tools/bin/devcontainer"
  chmod 0755 "$tools/bin/devcontainer"
fi

[ -x "$tools/bin/devcontainer" ] || die "the Dev Container CLI launcher is missing; run without --no-install"
PATH="$tools/bin:$PATH"; export PATH
say "Recording tool versions"
{
  echo "snapshot=$SNAPSHOT"
  for t in docker python3 node devcontainer ssh ssh-keygen ssh-add ssh-agent sops age age-keygen zstd git; do
    printf '%s=' "$t"
    case "$t" in
      ssh) ( ssh -V 2>&1 ) | head -1 ;;                       # prints to stderr; ssh has no --version
      ssh-keygen|ssh-add|ssh-agent)                           # no version flag: same package as ssh
        printf 'same package as ssh (openssh-client %s)\n' "$(dpkg-query -W -f='${Version}' openssh-client 2>/dev/null || echo unknown)" ;;
      *) ( "$t" --version 2>&1 || "$t" version 2>&1 || "$t" -V 2>&1 ) | head -1 ;;
    esac
  done
  docker buildx version 2>&1 | head -1
  for p in $PINNED; do printf 'pinned %s -> ' "$p"; dpkg-query -W -f='${Version}\n' "${p%%=*}" 2>/dev/null || echo missing; done
  for p in $UNPINNED; do printf 'live-mirror (not pinned) %s=' "$p"; dpkg-query -W -f='${Version}\n' "$p" 2>/dev/null || echo missing; done
} >> "$versions" || true
[ "$("$tools/bin/devcontainer" --version)" = "$CLI_VERSION" ] || die "the Dev Container CLI is not $CLI_VERSION"
docker info >/dev/null 2>&1 || die "docker does not answer for this user (log in again if the docker group was just added)"

[ -t 0 ] || echo "warning: no terminal on stdin; J-CT-14 needs one to read the card and type approve, and fails without it" >&2

say "Running the V1-07 host harness"
[ -n "$reviewer" ] || reviewer=$(id -un)
# shellcheck disable=SC2086
eval "set -- $pass"
# The run's own log goes into the evidence directory (stdin stays the terminal for the J-CT-14 human step).
fifo="$tools/run.fifo"; rm -f "$fifo"; mkfifo "$fifo"
tee -a "$output/run-host.log" < "$fifo" &
teepid=$!
status=0
set -- --confirm-disposable --evidence "$output" --devcontainer "$tools/bin/devcontainer" \
  --path-extra "$tools/bin" --reviewer "$reviewer" "$@"
if [ -t 0 ]; then
  # Foreground: the terminal is the harness's stdin; Ctrl-C reaches the whole process group.
  python3 "$repo/scripts/verify-v1-07-host.py" "$@" > "$fifo" 2>&1 || status=$?
else
  # No terminal: run in the background so that an INT sent to this script is passed on to the harness.
  python3 "$repo/scripts/verify-v1-07-host.py" "$@" > "$fifo" 2>&1 &
  pypid=$!
  trap 'kill -INT "$pypid" 2>/dev/null || true' INT TERM
  while kill -0 "$pypid" 2>/dev/null; do wait "$pypid" 2>/dev/null && status=0 || status=$?; done
fi
wait "$teepid" || true
rm -f "$fifo"
exit "$status"
