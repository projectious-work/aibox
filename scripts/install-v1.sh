#!/usr/bin/env bash
# Install, check, update and uninstall the aibox v1 executable (F09). Published with every v1 release as aibox-install.sh.
#
#   aibox-install.sh install   [--version V] [options]   install V, or the newest v1 release
#   aibox-install.sh check     [options]                 show the installed and the newest version; changes nothing
#   aibox-install.sh update    [--version V] [options]   replace the installed version by V or the newest one
#   aibox-install.sh uninstall [options]                 remove the installed files; settings, logs, homes and projects stay
#
# Options:
#   --prefix DIR            installation prefix (default: ~/.local; the executable goes to DIR/bin)
#   --dry-run               print what would be done and change nothing
#   --replace-other         allow install to replace an aibox that this script did not install (for example v0);
#                           the old file is kept as DIR/bin/aibox.before-v1
#   --from DIR              use the release files in a local directory instead of GitHub
#   --allowed-signers FILE  also verify SHA256SUMS.sig with ssh-keygen against this allowed-signers file
#
# The newest release is the newest stable v1 release, or the newest prerelease while no stable one exists.
# Every download is checked against SHA256SUMS. Exit: 0 done, 1 refused or failed, 2 usage error.
set -euo pipefail

REPO="projectious-work/aibox"
PREFIX="${HOME:?HOME is not set}/.local"
VERSION=""
FROM=""
SIGNERS=""
DRY_RUN=0
REPLACE_OTHER=0
WORK=""

say()   { printf '%s\n' "$*"; }
die()   { printf 'aibox-install: %s\n' "$*" >&2; exit 1; }
usage() { [ "$#" -eq 0 ] || printf 'aibox-install: %s\n' "$*" >&2; sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 2; }
trap '[ -z "$WORK" ] || rm -rf "${WORK:?}"' EXIT

sha256() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -d ' ' -f 1
}

platform() {
  local os arch
  case "$(uname -s)" in Linux) os=linux ;; Darwin) os=darwin ;; *) die "unsupported operating system: $(uname -s)" ;; esac
  case "$(uname -m)" in x86_64|amd64) arch=amd64 ;; aarch64|arm64) arch=arm64 ;; *) die "unsupported architecture: $(uname -m)" ;; esac
  printf '%s-%s\n' "$os" "$arch"
}

valid_version() {
  grep -Eq '^1\.[0-9]+\.[0-9]+(-(alpha|beta|rc)\.[0-9]+)?$' <<<"$1"
}

# Versions on standard input, one per line: prints the newest stable one, or the newest prerelease if there is none.
newest() {
  awk -F'[.-]' '
    { rank = NF == 3 ? 4 : ($4 == "alpha" ? 1 : ($4 == "beta" ? 2 : 3))
      printf "%d %06d%06d%06d%d%06d %s\n", (NF == 3), $1, $2, $3, rank, (NF == 3 ? 0 : $5), $0 }' | sort | tail -n 1 | cut -d ' ' -f 3
}

# The versions for which an archive of this platform exists. The name of the archive tells v1 releases of this design from others.
available() {
  local pattern listing
  pattern="aibox-v1\.[0-9]+\.[0-9]+(-(alpha|beta|rc)\.[0-9]+)?-$(platform)\.tar\.gz"
  if [ -n "$FROM" ]; then
    listing="$(ls "$FROM")" || die "cannot read $FROM"
  else
    listing="$(curl -fsSL "https://api.github.com/repos/${REPO}/releases?per_page=100")" \
      || die "the release list cannot be read (offline, or the GitHub API limit is reached): name a version with --version"
  fi
  printf '%s\n' "$listing" | { grep -Eo "$pattern" || true; } | sed -e 's/^aibox-v//' -e "s/-$(platform)\.tar\.gz\$//" | sort -u
}

resolve_version() {
  if [ -z "$VERSION" ]; then VERSION="$(available | newest)"; fi
  [ -n "$VERSION" ] || die "no v1 release for $(platform) was found"
}

fetch() { # NAME: into $WORK
  if [ -n "$FROM" ]; then
    cp "$FROM/$1" "$WORK/$1" || die "cannot get $1 from $FROM"
  else
    curl -fsSL -o "$WORK/$1" "https://github.com/${REPO}/releases/download/v${VERSION}/$1" || die "cannot get $1 of v${VERSION}"
  fi
}

receipt() { printf '%s/share/aibox/install-receipt\n' "$PREFIX"; }
installed_version() { [ ! -f "$(receipt)" ] || sed -n 's/^version //p' "$(receipt)"; }

# source in the archive : destination below the prefix
FILES="bin/aibox:bin/aibox
LICENSE:share/aibox/LICENSE
THIRD-PARTY-NOTICES.md:share/aibox/THIRD-PARTY-NOTICES.md
completions/aibox.bash:share/bash-completion/completions/aibox
completions/_aibox:share/zsh/site-functions/_aibox
completions/aibox.fish:share/fish/vendor_completions.d/aibox.fish"

verify_signature() {
  local who
  fetch SHA256SUMS.sig
  who="$(ssh-keygen -Y find-principals -s "$WORK/SHA256SUMS.sig" -f "$SIGNERS" 2>/dev/null | head -n 1)" || true
  [ -n "$who" ] || die "SHA256SUMS is not signed by a key of $SIGNERS"
  ssh-keygen -Y verify -f "$SIGNERS" -I "$who" -n aibox-release -s "$WORK/SHA256SUMS.sig" < "$WORK/SHA256SUMS" >/dev/null 2>&1 \
    || die "the signature of SHA256SUMS is not valid"
  say "Signature of $who verified."
}

put_version() {
  local top archive want src dest entry printed other=0
  top="aibox-v${VERSION}-$(platform)"
  archive="$top.tar.gz"
  if [ -e "$PREFIX/bin/aibox" ] && [ ! -f "$(receipt)" ]; then
    other=1
    [ "$REPLACE_OTHER" -eq 1 ] || die "$PREFIX/bin/aibox was not installed by this script (perhaps aibox v0): choose another --prefix, or pass --replace-other to keep it as aibox.before-v1"
    [ ! -e "$PREFIX/bin/aibox.before-v1" ] || die "$PREFIX/bin/aibox.before-v1 exists: move it away first"
  fi
  if [ "$DRY_RUN" -eq 1 ]; then
    say "Would install aibox $VERSION for $(platform) below $PREFIX:"
    for entry in $FILES; do say "  $PREFIX/${entry#*:}"; done
    [ "$other" -eq 0 ] || say "Would keep the present $PREFIX/bin/aibox as $PREFIX/bin/aibox.before-v1"
    return
  fi
  WORK="$(mktemp -d "${TMPDIR:-/tmp}/aibox-install.XXXXXX")"
  fetch SHA256SUMS
  [ -z "$SIGNERS" ] || verify_signature
  fetch "$archive"
  want="$(awk -v name="$archive" '$2 == name { print $1 }' "$WORK/SHA256SUMS")"
  [ -n "$want" ] || die "SHA256SUMS does not name $archive"
  [ "$(sha256 "$WORK/$archive")" = "$want" ] || die "checksum mismatch for $archive: nothing was installed"
  tar -xzf "$WORK/$archive" -C "$WORK"
  printed="$("$WORK/$top/bin/aibox" version)" || die "the downloaded aibox does not run on this machine"
  [ "$printed" = "$VERSION" ] || die "the downloaded aibox prints version $printed, expected $VERSION"

  printf 'version %s\n' "$VERSION" > "$WORK/receipt"
  for entry in $FILES; do
    src="$WORK/$top/${entry%%:*}"; dest="${entry#*:}"
    mkdir -p "$PREFIX/$(dirname "$dest")"
    if [ "$dest" = bin/aibox ] && [ "$other" -eq 1 ]; then
      mv "$PREFIX/bin/aibox" "$PREFIX/bin/aibox.before-v1"
      say "Kept the earlier aibox as $PREFIX/bin/aibox.before-v1"
    fi
    # A rename within the directory: a running aibox keeps its file and nobody sees half of a new one.
    cp "$src" "$PREFIX/$dest.new-$$"
    mv -f "$PREFIX/$dest.new-$$" "$PREFIX/$dest"
    printf 'file %s %s\n' "$(sha256 "$PREFIX/$dest")" "$dest" >> "$WORK/receipt"
  done
  cp "$WORK/receipt" "$(receipt)"
  say "Installed aibox $VERSION as $PREFIX/bin/aibox"
  case ":$PATH:" in *":$PREFIX/bin:"*) ;; *) say "Add $PREFIX/bin to your PATH to run it by name." ;; esac
}

cmd_install() { resolve_version; put_version; }

cmd_check() {
  local now
  now="$(installed_version)"
  resolve_version
  say "installed: ${now:-none}"
  say "newest:    $VERSION"
  if [ -z "$now" ]; then say "Run install."; elif [ "$now" = "$VERSION" ]; then say "aibox is up to date."; else say "Run update to change to $VERSION."; fi
}

cmd_update() {
  local now asked="$VERSION"
  now="$(installed_version)"
  [ -n "$now" ] || die "no aibox installed by this script below $PREFIX: run install"
  resolve_version
  if [ "$now" = "$VERSION" ]; then say "aibox $now is up to date."; return; fi
  # Without --version an update never goes back, for example from a prerelease of the next version to the last stable one.
  if [ -z "$asked" ] && [ "$(printf '%s\n%s\n' "${now%%-*}" "${VERSION%%-*}" | newest)" != "${VERSION%%-*}" ]; then
    say "aibox $now is newer than the newest release $VERSION; pass --version $VERSION to go back."; return
  fi
  say "aibox $now is replaced by $VERSION."
  put_version
}

cmd_uninstall() {
  local want path kept=0 kind
  [ -f "$(receipt)" ] || die "no aibox installed by this script below $PREFIX"
  while read -r kind want path; do
    [ "$kind" = file ] || continue
    case "$path" in bin/?*|share/?*) ;; *) die "the receipt names an unexpected path: $path" ;; esac
    case "$path" in *..*) die "the receipt names an unexpected path: $path" ;; esac
    [ -f "$PREFIX/$path" ] || continue
    if [ "$(sha256 "$PREFIX/$path")" != "$want" ]; then
      say "Kept $PREFIX/$path: it was changed after the installation."; kept=1
    elif [ "$DRY_RUN" -eq 1 ]; then
      say "Would remove $PREFIX/$path"
    else
      rm -f "${PREFIX:?}/${path:?}"
    fi
  done < "$(receipt)"
  if [ "$DRY_RUN" -eq 1 ]; then return; fi
  rm -f "${PREFIX:?}/share/aibox/install-receipt"
  [ "$kept" -eq 1 ] || rmdir "$PREFIX/share/aibox" 2>/dev/null || true
  say "Removed aibox from $PREFIX. Settings, logs, container homes and projects were not touched."
  [ ! -e "$PREFIX/bin/aibox.before-v1" ] || say "The earlier aibox is still at $PREFIX/bin/aibox.before-v1; rename it to aibox to use it again."
}

[ "$#" -gt 0 ] || usage
command="$1"; shift
while [ "$#" -gt 0 ]; do
  case "$1" in
    --version|--prefix|--from|--allowed-signers)
      { [ "$#" -ge 2 ] && [ -n "$2" ]; } || usage "$1 needs a value"
      case "$1" in --version) VERSION="${2#v}" ;; --prefix) PREFIX="$2" ;; --from) FROM="$2" ;; --allowed-signers) SIGNERS="$2" ;; esac
      shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    --replace-other) REPLACE_OTHER=1; shift ;;
    -h|--help) usage ;;
    *) usage "unknown argument: $1" ;;
  esac
done
[ -z "$VERSION" ] || valid_version "$VERSION" || usage "$VERSION is not a v1 version"
case "$PREFIX" in /*) ;; *) usage "--prefix needs an absolute path" ;; esac
case "$command" in
  install) cmd_install ;;
  check) cmd_check ;;
  update) cmd_update ;;
  uninstall) cmd_uninstall ;;
  -h|--help|help) usage ;;
  *) usage "unknown command: $command" ;;
esac
