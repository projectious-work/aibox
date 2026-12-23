#!/usr/bin/env bash
# Verify V1-19's offline gate (docs-matrix@v1): the frozen contract is unchanged, the checker's schema copies equal the spec,
# the checker unit tests, fixture conformance of scripts/docs-matrix against every spec fixture, the contract checker of the
# spec, the release-menu.js cases, the deployment against local bare repositories, the documentation matrix build (alpha,
# beta, preview root and the lts/v0 current site with the port patch applied), the lts/v0 port patch itself, the maintainer
# documentation obligations (J-DM-13), one theme version on this line and on lts/v0, then the V1-10 gate (which chains V1-06 and V1-07), and, when present,
# tests/acceptance/v1-19/run.sh. It runs in localhost/aibox-docs-build:go1.27.0 (with jq: see tools/docs-build/Containerfile)
# as the gate user. The full run, with the network-free journeys J-DM-10 to J-DM-13, is scripts/verify-v1-19-offline.sh.
# The host journeys J-DM-30 to J-DM-33 run separately (scripts/verify-v1-19-host.py).
set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib/frozen-spec.sh"

if [[ $# -ne 0 ]]; then
  printf 'usage: %s\n' "$0" >&2
  exit 2
fi
repo_root="$(git rev-parse --show-toplevel)"
cd "$repo_root"
if [[ -n "$(git status --porcelain --untracked-files=all)" ]]; then
  printf 'V1-19 candidate worktree must be clean before evidence capture.\n' >&2
  exit 2
fi
for tool in hugo go npm node python3 jq git; do
  command -v "$tool" >/dev/null 2>&1 || { printf 'V1-19 gate needs %s (rebuild the gate image: tools/docs-build/Containerfile)\n' "$tool" >&2; exit 2; }
done
evidence_dir="$(mktemp -d "${TMPDIR:-/tmp}/aibox-v1-19-offline.XXXXXX")"
candidate_sha="$(git rev-parse HEAD)"
contract_tag=spec/docs-matrix/v1
v0_base=a46343b13a25a26d7480547c018ffe4b2dc43197    # the lts/v0 commit the port patch was made against (v0.35.9)
step() { printf '\n== %s\n' "$*"; }

step "frozen contract"
(cd docs/specs/docs-matrix/v1 && sha256sum --quiet -c FREEZE.sha256)
git rev-parse "$contract_tag^{commit}" >/dev/null
frozen_spec_unchanged "$contract_tag" docs-matrix/v1 || exit 1
for schema in scripts/docs_matrix/schemas/*.json; do
  cmp "$schema" "docs/specs/docs-matrix/v1/schemas/$(basename "$schema")"
done

step "checker unit tests and fixture conformance"
python3 -B scripts/docs_matrix/tests/test_checker.py
python3 -B scripts/docs_matrix/conformance.py | tee "$evidence_dir/conformance.txt"
python3 -B scripts/docs_matrix/tests/test_release_order.py
python3 -B scripts/docs_matrix/tests/test_projection.py
python3 -B scripts/docs_matrix/tests/test_deploy_units.py
python3 -B scripts/docs_matrix/tests/test_record.py
node scripts/docs_matrix/tests/release-menu.test.mjs .

step "host journeys J-DM-30 to J-DM-33 end to end against local fixtures (selftest)"
python3 -B scripts/verify-v1-19-host.py --selftest 2>&1 | tee "$evidence_dir/host-selftest.txt" | tail -4
[[ "${PIPESTATUS[0]}" -eq 0 ]]

step "the contract checker of the spec (J-DM-01)"
if ! uv run --script scripts/spec/check-docs-matrix-fixtures.py > "$evidence_dir/contract-check.txt" 2>&1; then
  cat "$evidence_dir/contract-check.txt" >&2
  exit 1
fi

step "deployment against local bare repositories (J-DM-10)"
python3 -B scripts/docs_matrix/tests/test_deploy.py 2>&1 | grep -v '^  [AMD]\s' | tee "$evidence_dir/deploy-tests.txt" | tail -8
[[ "${PIPESTATUS[0]}" -eq 0 ]]

if [[ -n "${V119_MUTANTS:-}" ]]; then
  step "mutation check of the deployment's safety steps (V119_MUTANTS=1: every removed step must be caught)"
  python3 -B scripts/docs_matrix/tests/mutants.py --log "$evidence_dir/mutants.txt" | tee "$evidence_dir/mutants-stdout.txt"
  [[ "${PIPESTATUS[0]}" -eq 0 ]]
fi

step "one theme version on both lines (V1-02, DM-031)"
# Read from local Git objects only: this checkout, the lts/v0 commit built below, and the last fetched lts/v0.
theme_version() { git show "$1:docs-site/go.mod" | sed -n 's/.*brand-theme-hugo-vanilla \(v[^ ]*\).*/\1/p'; }
v1_theme="$(theme_version HEAD)"
[[ -n "$v1_theme" ]]
for ref in "$v0_base" origin/lts/v0; do
  v0_theme="$(theme_version "$ref")"
  if [[ "$v0_theme" != "$v1_theme" ]]; then
    printf 'the theme versions differ: this checkout %s, %s %s\n' "$v1_theme" "$ref" "${v0_theme:-unreadable}" >&2
    exit 1
  fi
done
printf 'theme %s on both lines\n' "$v1_theme"

step "the lts/v0 port patch (DM-074)"
V0_BASE="$v0_base" scripts/make-v1-19-v0-port.sh --check
v0_dir="$evidence_dir/v0-port"
git clone -q --no-hardlinks . "$v0_dir"
git -C "$v0_dir" checkout -q "$v0_base"
git -C "$v0_dir" apply "$repo_root/docs/dev-notes/V1-19-lts-v0-port.patch"
git -C "$v0_dir" add -A
git -C "$v0_dir" -c user.name=gate -c user.email=gate@localhost commit -qm "port applied"

step "documentation matrix build: alpha, beta, preview root and the lts/v0 current site (J-DM-11, J-DM-12)"
python3 -B scripts/docs_matrix/matrix_check.py --work "$evidence_dir/matrix" --v0-repo "$v0_dir" | tee "$evidence_dir/matrix-check.txt"
tail -1 "$evidence_dir/matrix-check.txt" | grep -Eq 'matrix check: ([0-9]+) of \1 checks ok'

step "maintainer documentation obligations (J-DM-13)"
for page in docs-site/content/docs/maintainers/_index.md docs-site/content/docs/maintainers/docs-matrix.md docs-site/content/docs/maintainers/deploy.md; do
  [[ -f "$page" ]]
done
maintainer_pages="$(cat docs-site/content/docs/maintainers/*.md)"   # a variable, not a pipe: grep -q closing early would fail the pipeline (pipefail)
for word in manifest candidate profile stamp immutab guard "dry run" withdraw migrat recover; do
  grep -qi -- "$word" docs-site/README.md || { printf 'docs-site/README.md does not cover: %s\n' "$word" >&2; exit 1; }
  grep -qi -- "$word" <<<"$maintainer_pages" || { printf 'the maintainer pages do not cover: %s\n' "$word" >&2; exit 1; }
done
grep -q 'docs-deploy' CONTRIBUTING.md
grep -q '\bjq\b' tools/docs-build/Containerfile
[[ -x tools/docs-build/prime.sh ]]
[[ ! -e .github/workflows ]]
if grep -n 'push --force\|push -f\|--force-with-lease' scripts/maintain.sh scripts/deploy-docs.sh scripts/docs_matrix/deploy.py; then
  printf 'a force push remains in the deployment path\n' >&2
  exit 1
fi
set +e
./scripts/maintain.sh docs-deploy --line v1.x --version v1.1.0-alpha.1 > "$evidence_dir/docs-deploy-no-candidate.txt" 2>&1
refused=$?
set -e
[[ "$refused" -eq 2 ]]
python3 scripts/docs-matrix --help >/dev/null
for command in manifest menu nav tree-digest archive preserve site match stamp build deploy; do
  python3 scripts/docs-matrix "$command" --help >/dev/null
done

step "chained V1-10 gate"
./scripts/verify-v1-10.sh > "$evidence_dir/verify-v1-10.txt"
tail -3 "$evidence_dir/verify-v1-10.txt"

step "V1-19 acceptance suite (tests/acceptance/v1-19)"
# The suite's journeys J-DM-10 to J-DM-13 need the offline gate: no network interface, primed Hugo, npm and Go caches and the
# gate image digest (R-1 in tests/acceptance/v1-19/READINGS.md). When this run has all of them (scripts/verify-v1-19-offline.sh
# provides them) every journey runs; otherwise only J-DM-01 to J-DM-09 and J-DM-14 run here and the four gate journeys are not
# claimed as passed: they run through scripts/verify-v1-19-offline.sh.
suite_aibox="$evidence_dir/aibox"
CGO_ENABLED=0 go build -trimpath -o "$suite_aibox" ./cmd/aibox
# The journeys deploy "the recorded lts/v0 commit", which has the port of DM-074. The port is not merged to lts/v0 yet, so the
# commit is the base with the port patch applied (made above); it goes into a copy of the repository the suite is given.
v0_port_commit="$(git -C "$v0_dir" rev-parse HEAD)"
suite_repo="$evidence_dir/suite-repo"
git clone -q --no-hardlinks . "$suite_repo"
# In the clone, origin/main would be the local branch main of this checkout, which may be old. J-DM-01 means the published main.
git -C "$suite_repo" fetch -q "$repo_root" '+refs/remotes/origin/main:refs/remotes/origin/main'
git -C "$suite_repo" fetch -q "$v0_dir" "$v0_port_commit:refs/heads/v0-port"
suite_args=(--docs-matrix scripts/docs-matrix --aibox "$suite_aibox" --evidence "$evidence_dir/acceptance" --repo "$suite_repo" --lts0-commit "$v0_port_commit"
  --node "$(command -v node)" --hugo "$(command -v hugo)" --go "$(command -v go)" --npm "$(command -v npm)")
if [[ -n "${AIBOX_GATE_IMAGE_DIGEST:-}" ]]; then
  suite_args+=(--gate-image-digest "$AIBOX_GATE_IMAGE_DIGEST")
fi
if [[ -n "${AIBOX_GATE_IMAGE_DIGEST:-}" && -z "$(ls /sys/class/net | grep -v '^lo$' || true)" ]]; then
  tests/acceptance/v1-19/run.sh "${suite_args[@]}"
else
  printf 'not an offline gate run (no AIBOX_GATE_IMAGE_DIGEST or a network interface): J-DM-10 to J-DM-13 are not run here\n'
  journeys=()
  for j in 01 02 03 04 05 06 07 08 09 14; do journeys+=(--journey "J-DM-$j"); done
  tests/acceptance/v1-19/run.sh "${suite_args[@]}" "${journeys[@]}"
fi

printf '\nV1-19 offline candidate SHA: %s\n' "$candidate_sha"
printf 'Evidence directory: %s\n' "$evidence_dir"
