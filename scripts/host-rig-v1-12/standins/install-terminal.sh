#!/bin/sh
# Installs the files of the workspace/terminal package as its install.sh does, without the downloads (its pins are not verified yet,
# so the real install.sh refuses to run). The plugins are directories with the .aibox-pin of a made-up commit and an entry script that does nothing; Yazi and lnav are
# stand-ins (standins/yazi, standins/lnav). The marker has exactly the lines that install.sh writes (kinds, values, the built item).
set -eu
pkg=$1
arch=$(dpkg --print-architecture)
version=$(sed -n 's/^  "version": "\(.*\)",$/\1/p' "$pkg/devcontainer-feature.json" | head -n 1)
asset_root=/usr/local/share/aibox/$version/terminal
yazi_version=25.5.31
lnav_version=0.12.4
zero=0000000000000000000000000000000000000000000000000000000000000000
for n in aibox aibox-tmux aibox-agent-signal aibox-status; do install -m 0755 "$pkg/bin/$n-linux-$arch" "/usr/local/bin/$n"; done
install -d -m 0755 "$asset_root/tmux/plugins" "$asset_root/tmux/powerkit-plugins" "$asset_root/harness"
install -m 0644 "$pkg/harness/aibox-attention.entries.json" "$asset_root/harness/"
for f in "$pkg"/tmux/powerkit-plugins/*.sh; do install -m 0755 "$f" "$asset_root/tmux/powerkit-plugins/"; done
commit() { printf '%s' "$1" | sha1sum | cut -d ' ' -f 1; }
for d in tmux-powerkit:tmux-powerkit.tmux vim-tmux-navigator:vim-tmux-navigator.tmux tmux-sensible:sensible.tmux tmux-yank:yank.tmux; do
  entry=${d#*:}
  d=${d%%:*}
  install -d -m 0755 "$asset_root/tmux/plugins/$d"
  printf '#!/bin/sh\nexit 0\n' > "$asset_root/tmux/plugins/$d/$entry"
  chmod 0755 "$asset_root/tmux/plugins/$d/$entry"
  printf '%s\n' "$(commit "$d")" > "$asset_root/tmux/plugins/$d/.aibox-pin"
done
install -m 0644 "$pkg/profile.d/aibox-tmux.sh" /etc/profile.d/aibox-tmux.sh
sum_of() { awk -v want="$1" '$2 == want { print $1; exit }' "$pkg/SHA256SUMS"; }
install -d -m 0755 /usr/local/share/aibox/terminal
{
  printf '{\n'
  printf '  "featureVersion": "%s",\n' "$version"
  printf '  "configPath": "%s",\n' ""
  printf '  "assetRoot": "/usr/local/share/aibox/%s/terminal/",\n' "$version"
  printf '  "items": [\n'
  printf '    {"name": "tmux", "kind": "debian-package", "value": "%s", "sha256": ""},\n' "$(dpkg-query -W -f '${Version}' tmux)"
  printf '    {"name": "yazi", "kind": "release-archive", "value": "%s", "sha256": "%s"},\n' "$yazi_version" "$zero"
  printf '    {"name": "lnav", "kind": "release-archive", "value": "%s", "sha256": "%s"},\n' "$lnav_version" "$zero"
  for item in powerkit vim-tmux-navigator tmux-sensible tmux-yank; do
    case "$item" in powerkit) d=tmux-powerkit ;; *) d=$item ;; esac
    printf '    {"name": "%s", "kind": "git-archive", "value": "%s", "sha256": "%s"},\n' "$item" "$(commit "$d")" "$zero"
  done
  for name in aibox aibox-tmux aibox-agent-signal aibox-status; do
    printf '    {"name": "%s", "kind": "executable", "value": "%s", "sha256": "%s"},\n' "$name" "$version" "$(sum_of "bin/$name-linux-$arch")"
  done
  printf '    {"name": "aibox-attention.entries.json", "kind": "data", "value": "%s", "sha256": "%s"}\n' "$version" "$(sum_of harness/aibox-attention.entries.json)"
  printf '  ]\n'
  printf '}\n'
} > /usr/local/share/aibox/terminal/feature.json
chmod 0644 /usr/local/share/aibox/terminal/feature.json
