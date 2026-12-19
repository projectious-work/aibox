package review

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"regexp"
	"sort"
	"strings"
)

// Theme is the theme object of fixtures/theme/inputs.json: the values of the catalog slots that the generated files use
// (theme.mapping) and the bold flags of the four roles (RV-075).
type Theme struct {
	ID            string            `json:"id"`
	Family        string            `json:"family"`
	EffectiveMode string            `json:"effectiveMode"`
	Colors        map[string]string `json:"colors"`
	Bold          map[string]any    `json:"bold"`
}

// RenderInput is renderInput of interfaces.json: delta present, the theme (nil where none applies), noColor.
type RenderInput struct {
	Delta   bool   `json:"delta"`
	Theme   *Theme `json:"theme"`
	NoColor bool   `json:"noColor"`
}

var (
	colorRe    = regexp.MustCompile(`^#[0-9A-F]{6}$`)
	idRe       = regexp.MustCompile(`^[a-z0-9-]{1,40}$`)
	colorSlots = []string{"accent_text", "muted", "selection_bg", "cyan", "red", "green", "yellow", "fg", "diff_add_bg", "diff_del_bg", "diff_change_bg", "border_active", "border_inactive"}
	boldRoles  = []string{"active_foreground", "status_warning", "diff_header", "diff_emphasis"}
	// syntaxTable is theme.syntaxTable (RV-076); syntaxFallback the entry of the mode.
	syntaxTable = map[[2]string]string{
		{"gruvbox", "dark"}: "gruvbox-dark", {"gruvbox", "light"}: "gruvbox-light", {"dracula", "dark"}: "Dracula", {"nord", "dark"}: "Nord",
		{"solarized", "dark"}: "Solarized (dark)", {"solarized", "light"}: "Solarized (light)", {"github", "light"}: "GitHub",
	}
)

// SyntaxThemes lists the built-in syntax theme names that the renderer can write (theme.syntaxTable and the fallback).
func SyntaxThemes() []string {
	set := map[string]bool{"base16": true}
	for _, v := range syntaxTable {
		set[v] = true
	}
	var out []string
	for k := range set {
		out = append(out, k)
	}
	sort.Strings(out)
	return out
}

func (t *Theme) bold(role string) bool { b, _ := t.Bold[role].(bool); return b }

// CheckClosed is RV-073: only values of theme.closedSet are written into a generated file.
func (in RenderInput) CheckClosed() error {
	t := in.Theme
	if t == nil {
		return nil
	}
	bad := func(what string) error { return NewError("invalid_input", "the theme input is not valid: "+what) }
	for _, slot := range colorSlots {
		if !colorRe.MatchString(t.Colors[slot]) {
			return bad("colour " + slot)
		}
	}
	if t.EffectiveMode != "dark" && t.EffectiveMode != "light" {
		return bad("effectiveMode")
	}
	for _, r := range boldRoles {
		if _, ok := t.Bold[r].(bool); !ok {
			return bad("bold " + r)
		}
	}
	if !idRe.MatchString(t.ID) || !idRe.MatchString(t.Family) {
		return bad("id")
	}
	return nil
}

// Render is RV-071: the three generated files of one input, by file name.
func Render(in RenderInput) (map[string]string, error) {
	if err := in.CheckClosed(); err != nil {
		return nil, err
	}
	t := in.Theme
	colored := t != nil && !in.NoColor
	delta := in.Delta
	var g []string
	add := func(l ...string) { g = append(g, l...) }
	add("[core]")
	if delta {
		add("\tpager = delta")
	} else {
		add("\tpager = less -FRX")
	}
	add("\twhitespace = fix,-indent-with-non-tab,trailing-space,cr-at-eol")
	if delta {
		add("[interactive]", "\tdiffFilter = delta --color-only")
	}
	add("[diff]", "\talgorithm = histogram", "\tcolorMoved = default", "\ttool = vimdiff",
		"[merge]", "\ttool = vimdiff", "\tconflictstyle = zdiff3",
		"[alias]", "\tst = status -sb", "\tbr = branch -vv", "\tlg = log --oneline --graph --decorate --all",
		"\tlp = log --pretty=format:'%C(yellow)%h%Creset %ad | %s%d [%an]' --date=short",
		"\td = diff", "\tds = diff --staged", "\tlast = log -1 HEAD --stat", "\taliases = config --get-regexp alias")
	if delta {
		add("[delta]", "\tnavigate = true", "\tline-numbers = true", "\tside-by-side = false")
		if t != nil {
			c := t.Colors
			hb, eb := "", ""
			if t.bold("diff_header") {
				hb = " bold"
			}
			if t.bold("diff_emphasis") {
				eb = " bold"
			}
			if t.EffectiveMode == "dark" {
				add("\tdark = true")
			} else {
				add("\tlight = true")
			}
			syn, ok := syntaxTable[[2]string{t.Family, t.EffectiveMode}]
			if !ok {
				syn = "base16"
			}
			if !colored {
				syn = "none"
			}
			add("\tsyntax-theme = " + syn)
			if colored {
				add(fmt.Sprintf(`	hunk-header-decoration-style = "%s" box%s`, c["muted"], hb),
					fmt.Sprintf(`	file-decoration-style = "%s" ul%s`, c["accent_text"], hb),
					fmt.Sprintf(`	minus-style = syntax "%s"`, c["diff_del_bg"]),
					fmt.Sprintf(`	minus-emph-style = syntax "%s"%s`, c["diff_del_bg"], eb),
					fmt.Sprintf(`	plus-style = syntax "%s"`, c["diff_add_bg"]),
					fmt.Sprintf(`	plus-emph-style = syntax "%s"%s`, c["diff_add_bg"], eb),
					fmt.Sprintf(`	zero-style = syntax "%s"`, c["diff_change_bg"]))
			} else {
				emph := eb
				if emph == "" {
					emph = " normal"
				}
				add("\thunk-header-decoration-style = box"+hb, "\tfile-decoration-style = ul"+hb, "\tkeep-plus-minus-markers = true",
					"\tminus-emph-style ="+emph, "\tplus-emph-style ="+emph)
			}
		}
		add(`[delta "sbs"]`, "\tside-by-side = true")
	}
	gitconfig := strings.Join(g, "\n") + "\n"

	var l []string
	ladd := func(s ...string) { l = append(l, s...) }
	ladd("# Generated by aibox (workspace-review). Do not edit; put changes in ~/.config/lazygit/config.yml.", "git:", "  autoFetch: false")
	if delta {
		ladd("  diffRenderers:", "    - command: delta --paging=never", "      colorArg: always")
	}
	ladd("update:", "  method: never")
	if colored {
		c := t.Colors
		ab, wb := "", ""
		if t.bold("active_foreground") {
			ab = "\n      - bold"
		}
		if t.bold("status_warning") {
			wb = "\n      - bold"
		}
		ladd("gui:", "  theme:",
			"    activeBorderColor:", fmt.Sprintf("      - '%s'", c["accent_text"])+ab,
			"    inactiveBorderColor:", fmt.Sprintf("      - '%s'", c["muted"]),
			"    optionsTextColor:", fmt.Sprintf("      - '%s'", c["cyan"]),
			"    selectedLineBgColor:", fmt.Sprintf("      - '%s'", c["selection_bg"]),
			"    cherryPickedCommitBgColor:", fmt.Sprintf("      - '%s'", c["muted"]),
			"    cherryPickedCommitFgColor:", fmt.Sprintf("      - '%s'", c["accent_text"]),
			"    unstagedChangesColor:", fmt.Sprintf("      - '%s'", c["red"]),
			"    defaultFgColor:", fmt.Sprintf("      - '%s'", c["fg"]),
			"    searchingActiveBorderColor:", fmt.Sprintf("      - '%s'", c["yellow"])+wb)
	}
	lazygit := strings.Join(l, "\n") + "\n"

	var d []string
	dadd := func(s ...string) { d = append(d, s...) }
	dadd("# Generated by aibox (workspace-review). Do not edit; put changes in ~/.config/gh-dash/config.yml.",
		"smartFilteringAtLaunch: true", "prSections:",
		"  - title: Review requested", "    filters: is:open review-requested:@me",
		"  - title: Mine", "    filters: is:open author:@me",
		"issuesSections: []")
	if delta {
		dadd("pager:", "  diff: delta")
	}
	if colored {
		c := t.Colors
		dadd("theme:", "  ui:", "    table:", "      showSeparator: true",
			"  colors:", "    text:", fmt.Sprintf(`      primary: "%s"`, c["fg"]), fmt.Sprintf(`      secondary: "%s"`, c["accent_text"]),
			fmt.Sprintf(`      inverted: "%s"`, c["selection_bg"]), fmt.Sprintf(`      faint: "%s"`, c["muted"]),
			fmt.Sprintf(`      warning: "%s"`, c["yellow"]), fmt.Sprintf(`      success: "%s"`, c["green"]), fmt.Sprintf(`      error: "%s"`, c["red"]),
			"    background:", fmt.Sprintf(`      selected: "%s"`, c["selection_bg"]),
			"    border:", fmt.Sprintf(`      primary: "%s"`, c["border_active"]), fmt.Sprintf(`      secondary: "%s"`, c["border_inactive"]),
			fmt.Sprintf(`      faint: "%s"`, c["border_inactive"]))
	}
	ghdash := strings.Join(d, "\n") + "\n"
	return map[string]string{"gitconfig": gitconfig, "lazygit.yml": lazygit, "gh-dash.yml": ghdash}, nil
}

// Canonical is the canonical JSON of the contract: sorted keys, no spaces, no escaping of non-ASCII characters.
func Canonical(v any) string {
	raw, err := json.Marshal(v)
	if err != nil {
		panic(err)
	}
	var generic any
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.UseNumber()
	if err := dec.Decode(&generic); err != nil {
		panic(err)
	}
	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	if err := enc.Encode(generic); err != nil {
		panic(err)
	}
	return strings.TrimSuffix(buf.String(), "\n")
}

// SHA256Hex is the lower-case hexadecimal SHA-256 of data.
func SHA256Hex(data []byte) string {
	sum := sha256.Sum256(data)
	return hex.EncodeToString(sum[:])
}

// ManifestFile is one entry of schemas/generation-manifest.schema.json.
type ManifestFile struct {
	Path   string `json:"path"`
	Owner  string `json:"owner"`
	Mode   string `json:"mode"`
	SHA256 string `json:"sha256"`
}

// Manifest is the manifest of a generation (RV-080).
type Manifest struct {
	SchemaVersion string         `json:"schemaVersion"`
	GenerationID  string         `json:"generationId"`
	InputDigest   string         `json:"inputDigest"`
	Files         []ManifestFile `json:"files"`
}

// BuildManifest is render.generationId: equal inputs give equal bytes and an equal id.
func BuildManifest(in RenderInput, files map[string]string) Manifest {
	var names []string
	for n := range files {
		names = append(names, n)
	}
	sort.Strings(names)
	entries := make([]ManifestFile, 0, len(names))
	pairs := make([][2]string, 0, len(names))
	for _, n := range names {
		h := SHA256Hex([]byte(files[n]))
		entries = append(entries, ManifestFile{Path: n, Owner: "aibox", Mode: "0644", SHA256: h})
		pairs = append(pairs, [2]string{n, h})
	}
	digest := SHA256Hex([]byte(Canonical(in)))
	id := SHA256Hex([]byte(Canonical(map[string]any{"input": digest, "files": pairs})))[:12]
	return Manifest{SchemaVersion: "aibox.review-manifest/v1", GenerationID: id, InputDigest: digest, Files: entries}
}

// Bytes is the file form of a manifest: two-space indentation and a final line feed.
func (m Manifest) Bytes() []byte {
	raw, err := json.MarshalIndent(m, "", "  ")
	if err != nil {
		panic(err)
	}
	return append(raw, '\n')
}
