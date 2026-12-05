#!/bin/sh
# ai/pi: the npm package @earendil-works/pi-coding-agent, installed from the committed package-lock.json
# with npm ci into the private prefix /usr/local/lib/aibox-pi (harness-state@v1 ownedFeatures[ai/pi]).
# The lockfile fixes the whole dependency tree by sha512 integrity; no --before date is used.
set -eu
feature_dir=$(cd "${0%/*}" && pwd)
. "$feature_dir/lib/catalog.sh"
. "$feature_dir/lib/aibox-feature.sh"
af_init

case "$AF_VERSION" in
  1.8.0) integrity=sha512-0ZsEDc+/Gl/ag6TNpPGecIWfC0DGsaVJonAT/8erGfBbSBwd8y/MQHZ+27uKT6SdWRsNjORQgcOz+dBILLep5g== ;;
  *) af_die "no pinned integrity for $AF_VERSION" ;;
esac

af_npm="$AF_ROOT/usr/local/bin/npm"
af_node="$AF_ROOT/usr/local/bin/node"
[ -x "$af_npm" ] && [ -x "$af_node" ] || af_die "node or npm is missing although node/node is a required Feature"

# The wrapper package and its lockfile are staged in a build directory.
stage="$AF_TMP/stage"
install -d "$stage"
cp "$feature_dir/package.json" "$feature_dir/package-lock.json" "$stage/"

# The lockfile must pin the exact version with the catalog integrity, and every package must carry
# a registry URL and a sha512 integrity.
if ! AF_LOCK="$stage/package-lock.json" AF_PIN="$AF_VERSION" AF_INTEGRITY="$integrity" "$af_node" -e '
const lock = JSON.parse(require("fs").readFileSync(process.env.AF_LOCK, "utf8"));
const root = lock.packages["node_modules/@earendil-works/pi-coding-agent"];
if (lock.lockfileVersion !== 3 || !root || root.version !== process.env.AF_PIN || root.integrity !== process.env.AF_INTEGRITY) process.exit(1);
for (const [path, entry] of Object.entries(lock.packages)) {
  if (path === "") continue;
  if (entry.link || !/^https:\/\//.test(entry.resolved || "") || !/^sha512-/.test(entry.integrity || "")) process.exit(1);
}'; then
  af_fail VERIFICATION_FAILED "file=package-lock.json algorithm=sha512 expected=$integrity"
fi

npm_config_cache="$AF_TMP/npm-cache" npm_config_logs_dir="$AF_TMP/npm-logs" \
  npm_config_update_notifier=false npm_config_fund=false npm_config_audit=false \
  "$af_npm" ci --prefix "$stage" --ignore-scripts --omit=dev --no-audit --no-fund \
  || af_fail DOWNLOAD_FAILED "source=npm lockfile=package-lock.json"

prefix="$AF_ROOT/usr/local/lib/aibox-pi"
cli="$prefix/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js"
rm -r -f "$prefix"
install -d "$prefix"
cp -a "$stage/." "$prefix/"
chmod 0755 "$cli"
install -d "$AF_ROOT/usr/local/bin"
ln -sfn "${cli#"$AF_ROOT"}" "$AF_ROOT/usr/local/bin/pi"

af_finish
