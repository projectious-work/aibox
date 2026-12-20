#!/usr/bin/env bash
# Regenerate docs/dev-notes/V1-19-lts-v0-port.patch: the docs-matrix checker, manifest handling, deploy script, layouts,
# release-menu.js and the v0 profile ported onto lts/v0 (DM-074). Nothing in lts/v0 changes; the integration owner applies
# the patch on a branch of lts/v0:   git apply docs/dev-notes/V1-19-lts-v0-port.patch
#   scripts/make-v1-19-v0-port.sh [--check]      --check fails when the committed patch is stale
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BASE="${V0_BASE:-origin/lts/v0}"
PATCH="${ROOT}/docs/dev-notes/V1-19-lts-v0-port.patch"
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
copy("docs/specs/docs-matrix/v1/fixtures/profiles/aibox-v0.json", "docs-site/docs-matrix.json")
Path("docs-site/candidate-journeys.json").write_text('[\n  {\n    "id": "init",\n    "command": ["aibox", "init"],\n    "page": "docs/overview/index.html",\n    "project": "."\n  }\n]\n')

p = Path("docs-site/layouts/partials/head.html"); s = p.read_text()
p.write_text(s.replace('{{ partial "seo.html" . }}', '{{ partial "seo.html" . }}\n{{ partial "docs-matrix-meta.html" . }}', 1))
Path("docs-site/layouts/partials/hooks/scripts-end.html").write_text(
    '{{ if eq .Section "themes" }}{{ partial "script.html" (dict "src" "theme-chooser.js" "defer" true) }}{{ end }}\n'
    '{{- /* The enhancement script of the Releases dropdown loads whenever the build has release data (DM-033). */ -}}\n'
    '{{- if or hugo.Data.releases site.Params.versions -}}\n  <script src="{{ "js/release-menu.js" | relURL }}" defer></script>\n{{- end -}}\n')

# ARCHIVE BUILDS ONLY. The restrictions of DM-025 and DM-026 (a tree refers to itself and to the repository) apply to archives; the
# v0 current site keeps its external links, its terminal recordings and its /blog/ redirect. Every override below therefore
# tests `site.Params.docsmatrix.role`, which build-docs.sh derives from the manifest, and renders the theme's own output otherwise.
# A command is never rewritten: a URL inside code stays exactly as written (the archive check accepts URLs of code blocks).
def write(rel, text):
    q = Path(rel); q.parent.mkdir(parents=True, exist_ok=True); q.write_text(text)

write("docs-site/layouts/_default/_markup/render-link.html", r"""{{- /* The theme hook; in an ARCHIVE (docs-matrix@v1 DM-026) a destination outside the tree and below the repository URL is named as text without a scheme. */ -}}
{{- $dest := partial "url.html" (dict "url" .Destination "page" .Page) -}}
{{- $parsed := urls.Parse $dest -}}
{{- $repo := printf "%s/" (strings.TrimSuffix "/" site.Params.github) -}}
{{- $external := $parsed.IsAbs -}}
{{- if $external }}{{ $external = ne $parsed.Host (urls.Parse site.BaseURL).Host }}{{ end -}}
{{- if and (eq site.Params.docsmatrix.role "archive") $external (ne $parsed.Scheme "mailto") (not (strings.HasPrefix $dest $repo)) -}}
{{ .Text | safeHTML }} ({{ printf "%s%s" $parsed.Host (strings.TrimSuffix "/" $parsed.Path) }})
{{- else -}}
<a href="{{ $dest | safeURL }}"{{ with .Title }} title="{{ . }}"{{ end }}{{ if $external }} target="_blank" rel="noopener noreferrer"{{ end }}>{{ .Text | safeHTML }}{{ if $external }}{{ partial "icon.html" (dict "name" "external-link" "class" "ico--sm") }}{{ end }}</a>
{{- end -}}""")
write("docs-site/layouts/shortcodes/asciinema.html", r"""{{- /* The theme shortcode; an ARCHIVE loads nothing from another host (the player comes from a CDN), so it keeps the caption only. */ -}}
{{- if eq site.Params.docsmatrix.role "archive" -}}
<p class="cast-note"><em>Terminal recording{{ with .Get "title" }}: {{ . }}{{ end }} (not part of an archived page).</em></p>
{{- else -}}
{{- $src := .Get "src" | default (.Get 0) -}}
{{- with .Page.Resources.GetMatch $src }}{{ $src = .RelPermalink }}{{ else }}{{ $src = partial "url.html" $src }}{{ end -}}
{{- if not (.Page.Store.Get "castLoaded") }}{{ .Page.Store.Set "castLoaded" true -}}
<link rel="stylesheet" href="{{ partial "cdn-url.html" (dict "pkg" "asciinema" "file" "css") }}"{{ if not site.Params.selfHostAssets }} crossorigin="anonymous"{{ end }}>
<script src="{{ partial "cdn-url.html" (dict "pkg" "asciinema" "file" "js") }}"{{ if not site.Params.selfHostAssets }} crossorigin="anonymous"{{ end }}></script>
{{ partial "script.html" (dict "src" "asciinema.js" "defer" true) }}
{{ end -}}
{{- $opts := dict
  "src" $src
  "cols" (int (.Get "cols" | default 100))
  "rows" (int (.Get "rows" | default 22))
  "idleTimeLimit" (float (.Get "idleTimeLimit" | default 2))
  "speed" (float (.Get "speed" | default 1))
  "autoPlay" (eq (.Get "autoplay") "true")
  "loop" (eq (.Get "loop") "true")
  "poster" (.Get "poster" | default "npt:0:01")
  "title" (.Get "title" | default "")
  "terminalFontFamily" "'IBM Plex Mono', ui-monospace, monospace" -}}
<div class="cast" data-cast id="cast-{{ .Ordinal }}"{{ with .Get "title" }} aria-label="{{ . }}"{{ end }}>
  <script type="application/json" data-cast-options>{{ $opts | jsonify | safeJS }}</script>
</div>
{{- end -}}""")

# The v0 current site keeps its /blog/ redirect (archives have no aliases); its redirect page carries the Releases dropdown like every page (DM-040).
write("docs-site/layouts/alias.html", """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>{{ .Permalink }}</title><link rel="canonical" href="{{ .Permalink }}"><meta name="robots" content="noindex"><meta http-equiv="refresh" content="0; url={{ .Permalink }}"></head>
<body>{{ partial "version-menu.html" .Page }}<p>This page moved to <a href="{{ .Permalink }}">{{ .Permalink }}</a>.</p></body></html>
""")

# Text that reaches a projection, the search index or the feed: in an ARCHIVE an absolute URL other than the base and repository URLs
# loses its scheme, except where it is the text of code (a fenced block or an inline span of the page source), which is left exact.
write("docs-site/layouts/partials/docs-matrix-strip.html", r"""{{- /* dict "text" TEXT "protect" SLICE-OF-URLS: TEXT without the scheme of every absolute URL except the base URL, the repository URL and the protected ones. */ -}}
{{- $s := replaceRE `(?i)https?://` "@@SCHEME@@" .text -}}
{{- $s = replace $s (printf "@@SCHEME@@%s" (replaceRE `^https?://` "" site.BaseURL)) site.BaseURL -}}
{{- $s = replace $s (printf "@@SCHEME@@%s" (replaceRE `^https?://` "" site.Params.github)) site.Params.github -}}
{{- range .protect }}{{ $s = replace $s (printf "@@SCHEME@@%s" (replaceRE `^https?://` "" .)) . }}{{ end -}}
{{- return (replace $s "@@SCHEME@@" "") -}}""")
write("docs-site/layouts/partials/docs-matrix-md.html", r"""{{- /* dict "text" TEXT "raw" PAGE-SOURCE. docs-matrix@v1 DM-025, archives only. Code is never altered: where TEXT is the page source itself, fenced blocks and inline spans are copied unchanged and only the other segments lose the scheme of foreign URLs; elsewhere (plain text, descriptions) the URLs of the code of the page source are protected. */ -}}
{{- $s := .text -}}
{{- if eq site.Params.docsmatrix.role "archive" -}}
  {{- if eq .text .raw -}}
    {{- $out := slice -}}
    {{- range $i, $seg := split .raw "```" -}}
      {{- if eq (mod $i 2) 1 -}}
        {{- $out = $out | append $seg -}}
      {{- else -}}
        {{- $inl := slice -}}
        {{- range $j, $part := split $seg "`" -}}
          {{- if eq (mod $j 2) 1 -}}{{- $inl = $inl | append $part -}}{{- else -}}{{- $inl = $inl | append (partial "docs-matrix-strip.html" (dict "text" $part "protect" slice)) -}}{{- end -}}
        {{- end -}}
        {{- $out = $out | append (delimit $inl "`") -}}
      {{- end -}}
    {{- end -}}
    {{- $s = delimit $out "```" -}}
  {{- else -}}
    {{- $urlre := printf `(?i)https?://[^\s%s]+` "`" -}}
    {{- $code := slice -}}
    {{- range $i, $seg := split .raw "```" -}}
      {{- if eq (mod $i 2) 1 -}}
        {{- $code = $code | append (findRE $urlre $seg) -}}
      {{- else -}}
        {{- range $j, $part := split $seg "`" -}}
          {{- if eq (mod $j 2) 1 }}{{ $code = $code | append (findRE $urlre $part) }}{{ end -}}
        {{- end -}}
      {{- end -}}
    {{- end -}}
    {{- $s = partial "docs-matrix-strip.html" (dict "text" $s "protect" $code) -}}
  {{- end -}}
{{- end -}}
{{- return $s -}}""")
write("docs-site/layouts/_default/single.md", '# {{ .Title }}\n{{ with .Description }}\n> {{ . }}\n{{ end }}\n{{ partial "docs-matrix-md.html" (dict "text" .RawContent "raw" .RawContent) }}\n\n---\n{{ i18n "source" }}: {{ .Permalink }}\n')
write("docs-site/layouts/_default/list.md", '# {{ .Title }}\n{{ with .Description }}\n> {{ . }}\n{{ end }}\n{{ partial "docs-matrix-md.html" (dict "text" .RawContent "raw" .RawContent) }}\n'
      '{{ range .Pages.ByWeight }}\n- [{{ .LinkTitle }}]({{ .Permalink }}){{ with .Description }} \u2014 {{ . }}{{ end }}\n{{- end }}\n')
# an image destination that starts with a slash resolves against the base path (the theme emits it verbatim, DM-026); this also repairs four images of the current site
write("docs-site/layouts/_default/_markup/render-image.html", r"""{{- /* The theme hook with one change: a destination that is no page resource resolves through url.html (DM-026; the current site had four root-relative images that missed the base path). */ -}}
{{- $src := .Destination -}}
{{- $url := $src -}}
{{- $dark := "" }}{{ $w := 0 }}{{ $h := 0 -}}
{{- if not (urls.Parse $src).IsAbs -}}
  {{- $url = partial "url.html" (dict "url" $src "page" .Page) -}}
  {{- $res := or (.Page.Resources.GetMatch $src) (resources.Get $src) -}}
  {{- with $res -}}
    {{- $url = .RelPermalink -}}
    {{- if reflect.IsImageResourceWithMeta . }}{{ $w = .Width }}{{ $h = .Height }}{{ end -}}
  {{- end -}}
  {{- $ext := path.Ext $src -}}
  {{- $darkPath := printf "%s-dark%s" (strings.TrimSuffix $ext $src) $ext -}}
  {{- $dark = or (.Page.Resources.GetMatch $darkPath) (resources.Get $darkPath) -}}
{{- end -}}
<figure class="figure">
  {{- if $dark -}}
  <span class="imgswap">
    <img class="imgswap__light" src="{{ $url }}" alt="{{ .Text }}"{{ with .Title }} title="{{ . }}"{{ end }}{{ if $w }} width="{{ $w }}" height="{{ $h }}"{{ end }} loading="lazy" decoding="async">
    <img class="imgswap__dark" src="{{ $dark.RelPermalink }}" alt="{{ .Text }}"{{ if $w }} width="{{ $w }}" height="{{ $h }}"{{ end }} loading="lazy" decoding="async">
  </span>
  {{- else -}}
  <img src="{{ $url }}" alt="{{ .Text }}"{{ with .Title }} title="{{ . }}"{{ end }}{{ if $w }} width="{{ $w }}" height="{{ $h }}"{{ end }} loading="lazy" decoding="async">
  {{- end -}}
  {{ with .Title }}<figcaption>{{ . }}</figcaption>{{ end }}
</figure>
""")
write("docs-site/layouts/index.searchindex.json", r"""{{- /* The theme search index with one change (DM-025): the page text goes through docs-matrix-md.html (archives only). */ -}}
{{- $out := slice -}}
{{- $pages := where site.RegularPages "Params.private" "!=" true -}}
{{- range $i, $p := $pages -}}
  {{- $crumb := slice -}}
  {{- range $p.Ancestors.Reverse -}}{{- if not .IsHome -}}{{- $crumb = $crumb | append .LinkTitle -}}{{- end -}}{{- end -}}
  {{- $headings := partial "headings-flat.html" (dict "headings" $p.Fragments.Headings) -}}
  {{- $out = $out | append (dict
      "id" $i
      "title" $p.LinkTitle
      "href" $p.RelPermalink
      "crumb" (delimit $crumb " \u00b7 ")
      "section" $p.Section
      "description" (or $p.Description "")
      "tags" (or $p.Params.tags slice)
      "headings" $headings
      "content" (partial "docs-matrix-md.html" (dict "text" ($p.Plain | truncate 2000 "") "raw" $p.RawContent))) -}}
{{- end -}}
{{- $out | jsonify -}}
""")
p = Path("docs-site/layouts/_default/rss.xml"); t = p.read_text()
old = "{{ or .Description .Summary | plainify | truncate 400 }}"
assert old in t
p.write_text(t.replace(old, '{{ partial "docs-matrix-md.html" (dict "text" (or .Description .Summary | plainify | truncate 400) "raw" .RawContent) }}'))

p = Path("docs-site/hugo.yaml"); s = p.read_text()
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
fn = re.search(r"# docs-deploy publishes one documentation line.*?\n}\n\n# release_docs_preflight.*?\n}\n", cur, re.S).group(0)
p = Path("scripts/maintain.sh"); lines = p.read_text().split("\n")
start = next(i for i, l in enumerate(lines) if l.startswith("# Retained temporarily"))
end = next(i for i in range(start, len(lines)) if lines[i] == "}")
del lines[start:end + 2 if lines[end + 1] == "" else end + 1]
s = "\n".join(lines)
s = s.replace('cmd_docs_deploy() {\n  "${PROJECT_ROOT}/scripts/deploy-docs.sh" "$@"\n}\n', fn)
s = s.replace('      --skip=*)\n        skip_spec="${1#--skip=}"\n        ;;\n      *)\n        release_usage', '      --skip=*)\n        skip_spec="${1#--skip=}"\n        ;;\n      --yes)\n        RELEASE_ASSUME_YES=true\n        ;;\n      *)\n        release_usage', 1)
s = s.replace('[--steps list] [--skip list] [--list-steps]"\n}', '[--steps list] [--skip list] [--yes] [--list-steps]"\n}', 1)
s = s.replace("  docs-deploy --line <v0.x|v1.x> [--version vX.Y.Z] [--dry-run]", "  docs-deploy --line LINE (--version V --candidate RECORD | --withdraw V | --unlist V | --candidate RECORD)\n                           [--yes] [--dry-run]; --version without --candidate exits 2")
s = s.replace("#   docs-deploy       Build Hugo/projectious.work and push HTML to gh-pages", "#   docs-deploy       Publish a docs line to gh-pages from a candidate record (docs-matrix)")
s = s.replace('  if release_step_requested tag; then\n    if [[ "${version}" == 0.* ]]; then', '  if release_step_requested tag || release_step_requested github-release; then\n    release_docs_preflight "${version}" "${tag}"\n  fi\n\n  if release_step_requested tag; then\n    if [[ "${version}" == 0.* ]]; then', 1)
s = s.replace('    cmd_docs_deploy --line "${docs_line}" --version "v${version}"', '    local docs_candidate="${DOCS_CANDIDATE:-${DIST_DIR}/candidate-${tag}.json}"\n    [[ -f "${docs_candidate}" ]] || die "Missing candidate record ${docs_candidate}; set DOCS_CANDIDATE to the record of ${tag}."\n    cmd_docs_deploy --line "${docs_line}" --version "v${version}" --candidate "${docs_candidate}" ${RELEASE_DOCS_CONFIRMED:+--yes}')
p.write_text(s)
PY
chmod +x scripts/docs-matrix scripts/deploy-docs.sh scripts/build-docs.sh
git add -A
git -c core.fileMode=true diff --cached --binary HEAD > "${WORK}.patch"
if [[ "${1:-}" == "--check" ]]; then
  cmp -s "${WORK}.patch" "${PATCH}" || { echo "docs/dev-notes/V1-19-lts-v0-port.patch is stale: run scripts/make-v1-19-v0-port.sh" >&2; rm -f "${WORK}.patch"; exit 1; }
  rm -f "${WORK}.patch"; echo "port patch is current (base ${base_commit})"
else
  mv "${WORK}.patch" "${PATCH}"; echo "wrote ${PATCH} (base ${base_commit})"
fi
