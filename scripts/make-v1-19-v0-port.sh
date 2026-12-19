#!/usr/bin/env bash
# Regenerate dev-notes/V1-19-lts-v0-port.patch: the docs-matrix checker, manifest handling, deploy script, layouts,
# release-menu.js and the v0 profile ported onto lts/v0 (DM-074). Nothing in lts/v0 changes; the integration owner applies
# the patch on a branch of lts/v0:   git apply dev-notes/V1-19-lts-v0-port.patch
#   scripts/make-v1-19-v0-port.sh [--check]      --check fails when the committed patch is stale
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BASE="${V0_BASE:-origin/lts/v0}"
PATCH="${ROOT}/dev-notes/V1-19-lts-v0-port.patch"
WORK="$(mktemp -d)"
trap 'rm -rf "${WORK}"' EXIT
base_commit="$(git -C "${ROOT}" rev-parse "${BASE}^{commit}")"
git -C "${ROOT}" archive "${base_commit}" | tar -x -C "${WORK}"
cd "${WORK}"
git init -q && git add -A && git -c user.name=port -c user.email=port@localhost commit -qm base
python3 - "${ROOT}" <<'PY'
import re, shutil, sys
from pathlib import Path
root = Path(sys.argv[1])
def copy(rel, dest=None):
    src, dst = root / rel, Path(dest or rel)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
shutil.copytree(root / "scripts/docs_matrix", "scripts/docs_matrix", ignore=shutil.ignore_patterns("__pycache__", "test_deploy.py", "*.pyc"))
for rel in ("scripts/docs-matrix", "scripts/deploy-docs.sh", "docs-site/static/js/release-menu.js", "docs-site/layouts/sitemap.xml",
            "docs-site/layouts/_default/rss.xml", "docs-site/content/search.md"):
    copy(rel)
for name in ("docs-matrix-meta", "announcement", "edit-link", "version-banner", "version-menu"):
    copy(f"docs-site/layouts/partials/{name}.html")
copy("spec/docs-matrix/v1/fixtures/profiles/aibox-v0.json", "docs-site/docs-matrix.json")

p = Path("docs-site/layouts/partials/head.html"); s = p.read_text()
p.write_text(s.replace('{{ partial "seo.html" . }}', '{{ partial "seo.html" . }}\n{{ partial "docs-matrix-meta.html" . }}', 1))
Path("docs-site/layouts/partials/hooks/scripts-end.html").write_text(
    '{{ if eq .Section "themes" }}{{ partial "script.html" (dict "src" "theme-chooser.js" "defer" true) }}{{ end }}\n'
    '{{- /* The enhancement script of the Releases dropdown loads whenever the build has release data (DM-033). */ -}}\n'
    '{{- if or hugo.Data.releases site.Params.versions -}}\n  <script src="{{ "js/release-menu.js" | relURL }}" defer></script>\n{{- end -}}\n')

# A tree links nothing outside itself except the repository (DM-026): the v0 content has ordinary external links and a CDN player,
# so the link hook names such a destination as text without a scheme and the recording shortcode renders its caption only.
Path("docs-site/layouts/_default/_markup").mkdir(parents=True, exist_ok=True)
Path("docs-site/layouts/_default/_markup/render-link.html").write_text(
    '{{- /* docs-matrix@v1 DM-026: a link outside the tree and below the repository URL is named as text without a scheme. */ -}}\n'
    '{{- $dest := partial "url.html" (dict "url" .Destination "page" .Page) -}}\n'
    '{{- $parsed := urls.Parse $dest -}}\n'
    '{{- $repo := printf "%s/" (strings.TrimSuffix "/" site.Params.github) -}}\n'
    '{{- if and $parsed.IsAbs (ne $parsed.Scheme "mailto") (not (strings.HasPrefix $dest $repo)) (ne $parsed.Host (urls.Parse site.BaseURL).Host) -}}\n'
    '{{ .Text | safeHTML }} ({{ printf "%s%s" $parsed.Host (strings.TrimSuffix "/" $parsed.Path) }})\n'
    '{{- else -}}\n'
    '<a href="{{ $dest | safeURL }}"{{ with .Title }} title="{{ . }}"{{ end }}>{{ .Text | safeHTML }}</a>\n'
    '{{- end -}}\n')
Path("docs-site/layouts/shortcodes").mkdir(parents=True, exist_ok=True)
Path("docs-site/layouts/shortcodes/asciinema.html").write_text(
    '{{- /* docs-matrix@v1: the player is loaded from a CDN, and a tree may load nothing from another host; the caption stays. */ -}}\n'
    '<p class="cast-note"><em>Terminal recording{{ with .Get "title" }}: {{ . }}{{ end }} (not part of an archived page).</em></p>\n')

# The Markdown projections carry the source text, so an external URL in it is named without its scheme as well (DM-025); and an
# image destination that starts with a slash resolves against the base path like a link (the theme emits it verbatim, DM-026).
Path("docs-site/layouts/partials/docs-matrix-md.html").write_text(
    '{{- /* docs-matrix@v1 DM-025: an absolute URL of a Markdown projection starts with the base URL or the repository URL; any other loses its scheme. */ -}}\n'
    '{{- $s := replaceRE `https?://` "@@SCHEME@@" . -}}\n'
    '{{- $s = replace $s (printf "@@SCHEME@@%s" (replaceRE `^https?://` "" site.BaseURL)) site.BaseURL -}}\n'
    '{{- $s = replace $s (printf "@@SCHEME@@%s" (replaceRE `^https?://` "" site.Params.github)) site.Params.github -}}\n'
    '{{- return (replace $s "@@SCHEME@@" "") -}}\n')
Path("docs-site/layouts/_default/single.md").write_text(
    '# {{ .Title }}\n{{ with .Description }}\n> {{ . }}\n{{ end }}\n{{ partial "docs-matrix-md.html" .RawContent }}\n\n---\n{{ i18n "source" }}: {{ .Permalink }}\n')
Path("docs-site/layouts/_default/list.md").write_text(
    '# {{ .Title }}\n{{ with .Description }}\n> {{ . }}\n{{ end }}\n{{ partial "docs-matrix-md.html" .RawContent }}\n'
    '{{ range .Pages.ByWeight }}\n- [{{ .LinkTitle }}]({{ .Permalink }}){{ with .Description }} \u2014 {{ . }}{{ end }}\n{{- end }}\n')
Path("docs-site/layouts/_default/_markup/render-image.html").write_text(
    '{{- /* The theme render hook with one change (DM-026): a destination that is no page resource resolves through url.html. */ -}}\n'
    '{{- $src := .Destination -}}\n{{- $url := $src -}}\n{{- $dark := "" }}{{ $w := 0 }}{{ $h := 0 -}}\n'
    '{{- if not (urls.Parse $src).IsAbs -}}\n'
    '  {{- $url = partial "url.html" (dict "url" $src "page" .Page) -}}\n'
    '  {{- $res := or (.Page.Resources.GetMatch $src) (resources.Get $src) -}}\n'
    '  {{- with $res -}}\n    {{- $url = .RelPermalink -}}\n    {{- if reflect.IsImageResourceWithMeta . }}{{ $w = .Width }}{{ $h = .Height }}{{ end -}}\n  {{- end -}}\n'
    '  {{- $ext := path.Ext $src -}}\n  {{- $darkPath := printf "%s-dark%s" (strings.TrimSuffix $ext $src) $ext -}}\n'
    '  {{- $dark = or (.Page.Resources.GetMatch $darkPath) (resources.Get $darkPath) -}}\n{{- end -}}\n'
    '<figure class="figure">\n'
    '  {{- if $dark -}}\n  <span class="imgswap">\n'
    '    <img class="imgswap__light" src="{{ $url }}" alt="{{ .Text }}"{{ with .Title }} title="{{ . }}"{{ end }}{{ if $w }} width="{{ $w }}" height="{{ $h }}"{{ end }} loading="lazy" decoding="async">\n'
    '    <img class="imgswap__dark" src="{{ $dark.RelPermalink }}" alt="{{ .Text }}"{{ if $w }} width="{{ $w }}" height="{{ $h }}"{{ end }} loading="lazy" decoding="async">\n  </span>\n'
    '  {{- else -}}\n'
    '  <img src="{{ $url }}" alt="{{ .Text }}"{{ with .Title }} title="{{ . }}"{{ end }}{{ if $w }} width="{{ $w }}" height="{{ $h }}"{{ end }} loading="lazy" decoding="async">\n'
    '  {{- end -}}\n  {{ with .Title }}<figcaption>{{ . }}</figcaption>{{ end }}\n</figure>\n')

Path("docs-site/layouts/index.searchindex.json").write_text(
    '{{- /* The theme search index with one change (DM-025): the page text goes through docs-matrix-md.html. */ -}}\n'
    '{{- $out := slice -}}\n{{- $pages := where site.RegularPages "Params.private" "!=" true -}}\n'
    '{{- range $i, $p := $pages -}}\n'
    '  {{- $crumb := slice -}}\n'
    '  {{- range $p.Ancestors.Reverse -}}{{- if not .IsHome -}}{{- $crumb = $crumb | append .LinkTitle -}}{{- end -}}{{- end -}}\n'
    '  {{- $headings := partial "headings-flat.html" (dict "headings" $p.Fragments.Headings) -}}\n'
    '  {{- $out = $out | append (dict\n      "id" $i\n      "title" $p.LinkTitle\n      "href" $p.RelPermalink\n      "crumb" (delimit $crumb " \u00b7 ")\n'
    '      "section" $p.Section\n      "description" (or $p.Description "")\n      "tags" (or $p.Params.tags slice)\n      "headings" $headings\n'
    '      "content" (partial "docs-matrix-md.html" ($p.Plain | truncate 2000 ""))) -}}\n'
    '{{- end -}}\n{{- $out | jsonify -}}\n')
p = Path("docs-site/layouts/_default/rss.xml"); t = p.read_text()
old = "{{ or .Description .Summary | plainify | truncate 400 }}"
assert old in t
p.write_text(t.replace(old, '{{ partial "docs-matrix-md.html" (or .Description .Summary | plainify | truncate 400) }}'))

p = Path("docs-site/hugo.yaml"); s = p.read_text()
s = s.replace("enableGitInfo: true", "# No alias redirect pages and no git dates: every page of a tree belongs to the documentation and the same tree builds to the same bytes (docs-matrix@v1).\ndisableAliases: true\nenableGitInfo: false")
s = s.replace("section: [HTML, RSS, Print, Markdown]", "section: [HTML, RSS, Markdown]")
s = s.replace("  Print:\n    mediaType: text/html\n    baseName: print\n    isHTML: true\n    notAlternative: true\n    permalinkable: true\n", "")
s = s.replace("pagination:\n  pagerSize: 8", "pagination:\n  pagerSize: 1000   # one page per list: the canonical link of a paginated page names the first page, and every page of a tree must name itself\n  disableAliases: true")
s = s.replace("      target: assets/tabler-icons/outline", "      target: assets/tabler-icons/outline\n    - source: static\n      target: static")
s = s.replace('  github: "https://github.com/projectious-work/aibox"', '  github: "https://github.com/projectious-work/aibox/"')
p.write_text(s)

# Page references the theme resolves through its link hook (a relref output would receive the base path twice).
for rel, old, new in (("docs-site/content/docs/customization/themes.md", '({{< relref "/themes" >}})', "(/themes/)"),
                      ("docs-site/content/themes/_index.md", '({{< relref "chooser" >}})', "(chooser.md)"),
                      ("docs-site/content/themes/_index.md", '({{< relref "tool-support" >}})', "(tool-support.md)")):
    p = Path(rel); t = p.read_text(); assert old in t, rel; p.write_text(t.replace(old, new))

b = (root / "scripts/build-docs.sh").read_text()
b = b.replace('DOCS_BASE_URL="${DOCS_BASE_URL:-https://projectious-work.github.io/aibox/v1.x/}"', 'DOCS_BASE_URL="${DOCS_BASE_URL:-https://projectious-work.github.io/aibox/}"')
b = b.replace(' || ! -f "${DOCS_ROOT}/node_modules/mermaid/dist/mermaid.min.js" ]]; then', ' ]]; then')
b = b.replace("(default: the v1 preview root)", "(default: the v0 current root)")
b = b.replace('\nHUGO_DATADIR="${DATA_DIR}" hugo', '\nnode "${PROJECT_ROOT}/scripts/generate-theme-catalog.mjs"\n# The generated theme catalog is authored Hugo data: keep it next to the manifest and profile of this build.\ncp -a "${DOCS_ROOT}/data/." "${DATA_DIR}/" 2>/dev/null || true\ncp -- "${PROFILE}" "${DATA_DIR}/docsmatrix.json"\n[[ -z "${DOCS_RELEASES_MANIFEST:-}" ]] || cp -- "${DOCS_RELEASES_MANIFEST}" "${DATA_DIR}/releases.json"\n\nHUGO_DATADIR="${DATA_DIR}" hugo')
Path("scripts/build-docs.sh").write_text(b)

cur = (root / "scripts/maintain.sh").read_text()
fn = re.search(r"# docs-deploy publishes one documentation line.*?\n}\n", cur, re.S).group(0)
p = Path("scripts/maintain.sh"); lines = p.read_text().split("\n")
start = next(i for i, l in enumerate(lines) if l.startswith("# Retained temporarily"))
end = next(i for i in range(start, len(lines)) if lines[i] == "}")
del lines[start:end + 2 if lines[end + 1] == "" else end + 1]
s = "\n".join(lines)
s = s.replace('cmd_docs_deploy() {\n  "${PROJECT_ROOT}/scripts/deploy-docs.sh" "$@"\n}\n', fn)
s = s.replace("  docs-deploy --line <v0.x|v1.x> [--version vX.Y.Z] [--dry-run]", "  docs-deploy --line LINE (--version V --candidate RECORD | --withdraw V | --unlist V | --candidate RECORD)\n                           [--yes] [--dry-run]; --version without --candidate exits 2")
s = s.replace("#   docs-deploy       Build Hugo/projectious.work and push HTML to gh-pages", "#   docs-deploy       Publish a docs line to gh-pages from a candidate record (docs-matrix)")
s = s.replace('    cmd_docs_deploy --line "${docs_line}" --version "v${version}"', '    local docs_candidate="${DOCS_CANDIDATE:-${DIST_DIR}/candidate-${tag}.json}"\n    [[ -f "${docs_candidate}" ]] || die "Missing candidate record ${docs_candidate}; set DOCS_CANDIDATE to the record of ${tag}."\n    cmd_docs_deploy --line "${docs_line}" --version "v${version}" --candidate "${docs_candidate}"')
p.write_text(s)
PY
chmod +x scripts/docs-matrix scripts/deploy-docs.sh scripts/build-docs.sh
git add -A
git -c core.fileMode=true diff --cached --binary HEAD > "${WORK}.patch"
if [[ "${1:-}" == "--check" ]]; then
  cmp -s "${WORK}.patch" "${PATCH}" || { echo "dev-notes/V1-19-lts-v0-port.patch is stale: run scripts/make-v1-19-v0-port.sh" >&2; rm -f "${WORK}.patch"; exit 1; }
  rm -f "${WORK}.patch"; echo "port patch is current (base ${base_commit})"
else
  mv "${WORK}.patch" "${PATCH}"; echo "wrote ${PATCH} (base ${base_commit})"
fi
