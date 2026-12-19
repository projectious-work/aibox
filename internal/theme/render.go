package theme

import (
	"bytes"
	"encoding/json"
	"fmt"
	"regexp"
	"sort"
	"strings"
)

// Signals are the recorded terminal signals (terminal-workspace@v3 TW-283).
type Signals struct {
	Colorfgbg *string `json:"colorfgbg"`
	NoColor   bool    `json:"noColor"`
	Italic    *bool   `json:"italic"`
}

// ThemeSwitch is workspace.tmux.theme_switch with its defaults applied.
type ThemeSwitch struct {
	Enabled            bool
	PrefixKey          string
	Themes             []string
	IncludeModeToggle  bool
	ConfirmRestartTUIs bool
}

// DefaultThemeSwitch holds chooser.defaults.
func DefaultThemeSwitch() ThemeSwitch {
	return ThemeSwitch{Enabled: true, PrefixKey: "T", Themes: []string{"gruvbox-dark", "catppuccin-mocha", "tokyo-night", "dracula", "projectious"},
		IncludeModeToggle: true, ConfirmRestartTUIs: true}
}

// Layers that supply theme and mode and outrank the choice file (Q16).
func envLayer(l string) bool { return l == "environment" || l == "env_file" }

// Inputs of one render (the validated theme intent).
type Inputs struct {
	Theme, Mode, Prompt, Emphasis string
	Variant                       *string
	Overrides                     map[string]string
	Signals                       Signals
	ThemeSwitch                   *ThemeSwitch
	// Choice is a valid choice-file variant id ("" none); ThemeLayer is the settings layer of theme/mode.
	Choice     string
	ThemeLayer string
}

// Result of a render: the selection record and the files by generation-relative path.
type Result struct {
	Selection map[string]any
	Files     map[string][]byte
	// Raw selection values for callers.
	ID string
}

var placeholder = regexp.MustCompile(`\{\{(\w+)\}\}`)

func fill(template string, values map[string]string) string {
	return placeholder.ReplaceAllStringFunc(template, func(m string) string {
		return values[m[2:len(m)-2]]
	})
}

func tmuxAttrs(level, role string, ov map[string]string) string {
	var out []string
	for _, a := range strings.Fields(RoleAttrs(level, role, ov)) {
		switch a {
		case "italic":
			a = "italics"
		case "underline":
			a = "underscore"
		}
		out = append(out, a)
	}
	return strings.Join(out, ",")
}

func yaziFlags(level, role string, ov map[string]string) string {
	var b strings.Builder
	for _, a := range strings.Fields(RoleAttrs(level, role, ov)) {
		if a == "strikethrough" {
			b.WriteString(", crossed = true")
		} else {
			b.WriteString(", " + a + " = true")
		}
	}
	return b.String()
}

func has(level, role, attr string, ov map[string]string) bool {
	return strings.Contains(RoleAttrs(level, role, ov), attr)
}

func fzfSpec(e map[string]string, level string, ov map[string]string) string {
	active, inactive := "", ""
	if has(level, "active_foreground", "bold", ov) {
		active = ":bold"
	}
	if has(level, "inactive_foreground", "dim", ov) {
		inactive = ":dim"
	}
	return fmt.Sprintf("bg+:%s,bg:%s,fg:%s,fg+:%s%s,hl:%s,hl+:%s%s,pointer:%s,marker:%s,spinner:%s,info:%s,header:%s,"+
		"border:%s,prompt:%s%s,query:%s,disabled:%s%s,gutter:%s,preview-bg:%s,preview-fg:%s,separator:%s,label:%s",
		e["selection_bg"], e["bg"], e["fg"], e["selection_fg"], active, e["accent"], e["accent"], active, e["accent"], e["green"], e["accent"],
		e["muted"], e["muted"], e["muted"], e["accent"], active, e["fg"], e["muted"], inactive, e["bg"], e["bg"], e["fg"], e["muted"], e["accent"])
}

func ezaSpec(e map[string]string, level string, ov map[string]string) string {
	a, g, r, y, o, c, m := SGR(e["accent"]), SGR(e["green"]), SGR(e["red"]), SGR(e["yellow"]), SGR(e["orange"]), SGR(e["cyan"]), SGR(e["muted"])
	bold, italic, dim := "", "", ""
	if has(level, "git_modified", "bold", ov) {
		bold = ";1"
	}
	if has(level, "git_untracked", "italic", ov) {
		italic = ";3"
	}
	if has(level, "git_ignored", "dim", ov) {
		dim = ";2"
	}
	return fmt.Sprintf("di=%s%s:ex=%s:ln=%s:fi=0:or=%s%s:mi=%s%s:da=%s%s:sn=%s:sb=%s:uu=%s:un=%s:gu=%s:gn=%s:"+
		"ga=%s%s:gm=%s%s:gd=%s%s:gv=%s:gt=%s%s:xx=%s%s:da=%s%s",
		a, bold, g, c, r, bold, r, bold, m, dim, a, a, m, m, m, m, g, bold, y, bold, r, bold, y, o, italic, m, dim, m, dim)
}

func lnavJSON(e map[string]string, level string, ov map[string]string) []byte {
	h := func(role, attr string) bool { return has(level, role, attr, ov) }
	type M = map[string]any
	doc := M{"$schema": "https://lnav.org/schemas/config-v1.schema.json", "ui": M{"theme": "aibox", "theme-defs": M{"aibox": M{
		"vars": M{"black": e["bg"], "red": e["red"], "green": e["green"], "yellow": e["yellow"], "blue": e["accent"], "magenta": e["orange"], "cyan": e["cyan"], "white": e["fg"]},
		"styles": M{
			"text":          M{"color": e["fg"], "background-color": e["bg"]},
			"selected-text": M{"color": e["selection_fg"], "background-color": e["selection_bg"]},
			"identifier":    M{"color": e["accent"]},
			"alt-text":      M{"color": e["muted"], "italic": h("code_comment", "italic")},
			"ok":            M{"color": e["green"]}, "info": M{"color": e["cyan"]},
			"warning":          M{"color": e["yellow"], "bold": h("status_warning", "bold")},
			"error":            M{"color": e["red"], "bold": h("status_error", "bold")},
			"invalid-msg":      M{"color": e["red"], "bold": h("code_invalid", "bold"), "underline": h("code_invalid", "underline")},
			"popup":            M{"color": e["fg"], "background-color": e["surface"]},
			"table-border":     M{"color": e["accent"]},
			"focused":          M{"color": e["selection_fg"], "background-color": e["selection_bg"]},
			"disabled-focused": M{"color": e["muted"], "background-color": e["surface"]}},
		"status-styles": M{
			"title":    M{"color": e["status_active_ink"], "background-color": e["accent_fill"], "bold": h("active_foreground", "bold")},
			"text":     M{"color": e["fg"], "background-color": e["surface"]},
			"warn":     M{"color": e["yellow"], "background-color": e["surface"], "bold": h("status_warning", "bold")},
			"alert":    M{"color": e["red"], "background-color": e["surface"], "bold": h("status_error", "bold")},
			"active":   M{"color": e["green"], "background-color": e["surface"]},
			"info":     M{"color": e["cyan"], "background-color": e["surface"]},
			"inactive": M{"color": e["muted"], "background-color": e["surface"]}}}}}}
	return marshalSorted(doc, false)
}

// marshalSorted is json.dumps(indent=2, sort_keys=True) with a final newline; ascii escapes the way Python's ensure_ascii does.
func marshalSorted(v any, ascii bool) []byte {
	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	enc.SetIndent("", "  ")
	_ = enc.Encode(v)
	out := buf.Bytes()
	if ascii {
		var b bytes.Buffer
		for _, r := range string(out) {
			if r < 0x80 {
				b.WriteRune(r)
			} else if r < 0x10000 {
				fmt.Fprintf(&b, "\\u%04x", r)
			} else {
				r -= 0x10000
				fmt.Fprintf(&b, "\\u%04x\\u%04x", 0xD800+(r>>10), 0xDC00+(r&0x3FF))
			}
		}
		return b.Bytes()
	}
	return out
}

func shortcut(label string, used map[string]bool) string {
	isLetter := func(c rune) bool { return c < 0x80 && (c >= 'a' && c <= 'z' || c >= 'A' && c <= 'Z') }
	for _, c := range label {
		if isLetter(c) {
			l := strings.ToLower(string(c))
			if !used[l] {
				used[l] = true
				return l
			}
		}
	}
	for _, c := range label {
		if isLetter(c) {
			u := strings.ToUpper(string(c))
			if !used[u] {
				used[u] = true
				return u
			}
		}
	}
	return "?"
}

var prefixKey = regexp.MustCompile(`^[A-Za-z0-9]$`)

// ChooserMenu is the content of theme/chooser.tmux, empty where the chooser is disabled (TH-090).
func ChooserMenu(sw ThemeSwitch) (string, error) {
	if !sw.Enabled {
		return "", nil
	}
	if len(sw.Themes) > 32 {
		return "", invalid("theme_switch.themes holds more than 32 entries or a duplicate")
	}
	seen := map[string]bool{}
	for _, t := range sw.Themes {
		if seen[t] {
			return "", invalid("theme_switch.themes holds more than 32 entries or a duplicate")
		}
		seen[t] = true
	}
	if !prefixKey.MatchString(sw.PrefixKey) {
		return "", invalid("theme_switch.prefix-key %q is not one ASCII letter or digit", sw.PrefixKey)
	}
	for _, t := range sw.Themes {
		if _, ok := VariantByID(t); !ok {
			return "", invalid("theme_switch.themes entry %q is not a theme variant id", t)
		}
	}
	used := map[string]bool{"q": true, "R": true}
	lines := []string{`display-menu -T "#[align=centre]Theme" -x C -y C \`}
	for _, t := range sw.Themes {
		lines = append(lines, fmt.Sprintf(`  "%s" %s "run-shell -b 'aibox-theme choose --theme %s'" \`, strings.ReplaceAll(t, "-", " "), shortcut(t, used), t))
	}
	if sw.IncludeModeToggle {
		lines = append(lines, `  "" \`)
		lines = append(lines, fmt.Sprintf(`  "Toggle light/dark" %s "run-shell -b 'aibox-theme choose --toggle-mode'" \`, shortcut("light_dark_toggle", used)))
	}
	lines = append(lines, `  "" \`)
	flag := "false"
	if sw.ConfirmRestartTUIs {
		flag = "true"
	}
	lines = append(lines, fmt.Sprintf(`  "Restart open yazi and lnav" R "run-shell -b 'aibox-theme restart-tools --confirm %s'" \`, flag))
	lines = append(lines, `  "" \`)
	lines = append(lines, `  "Cancel" q ""`)
	return strings.Join(lines, "\n") + "\n", nil
}

// FontClass is the class of a rendered Starship file (TH-052).
func FontClass(text string) string {
	ascii := true
	var pua []rune
	for _, r := range text {
		if r >= 0x80 {
			ascii = false
		}
		if (r >= 0xE000 && r <= 0xF8FF) || r >= 0xF0000 {
			pua = append(pua, r)
		}
	}
	if ascii {
		return "ascii"
	}
	if len(pua) == 0 {
		return "unicode"
	}
	for _, r := range pua {
		if r < 0xE0A0 || r > 0xE0D4 {
			return "nerd-font"
		}
	}
	return "powerline"
}

func tmpl(name string) string {
	b, err := catalogFS.ReadFile("catalog/" + name)
	if err != nil {
		panic(err)
	}
	return string(b)
}

// FilePaths are the files of generation.themePart.files.
var FilePaths = []string{"theme/chooser.tmux", "theme/env.sh", "theme/lnav/configs/aibox/theme.json", "theme/selection.json",
	"theme/starship.toml", "tmux/palette.conf", "tmux/powerkit-theme.sh", "yazi/theme.toml"}

// Render computes the selection and the eight files of the theme part (TH-031).
func Render(in Inputs) (Result, error) {
	sig := in.Signals
	var sel Selection
	from := "settings"
	layer := in.ThemeLayer
	if layer == "" {
		layer = "default"
	}
	var err error
	if in.Choice != "" && !envLayer(layer) {
		fam, mode, variant, e := SelectionFromID(in.Choice)
		if e != nil {
			return Result{}, e
		}
		if sel, err = ResolveSelection(fam, mode, variant, sig.Colorfgbg); err != nil {
			return Result{}, err
		}
		from = "choice"
	} else {
		family, mode := in.Theme, in.Mode
		if family == "" {
			family = DefaultFamily
		}
		if mode == "" {
			mode = "auto"
		}
		if sel, err = ResolveSelection(family, mode, in.Variant, sig.Colorfgbg); err != nil {
			return Result{}, err
		}
	}
	v, _ := VariantByID(sel.ID)
	ov := in.Overrides
	if ov == nil {
		ov = map[string]string{}
	}
	if err := ValidateOverrides(ov); err != nil {
		return Result{}, err
	}
	emph := in.Emphasis
	if emph == "" {
		emph = "auto"
	}
	level, raised, err := ResolveEmphasis(emph, v.EmphasisMin, sig.NoColor, sig.Italic)
	if err != nil {
		return Result{}, err
	}
	if level == "none" && !v.NoneAllowed {
		return Result{}, invalid("emphasis %q is not allowed for theme %q", level, v.ID)
	}
	prompt := in.Prompt
	if prompt == "" {
		prompt = DefaultPrompt
	}
	preset, ok := catalog().presetMap[prompt]
	if !ok {
		return Result{}, invalid("unknown prompt preset %q", prompt)
	}
	sw := DefaultThemeSwitch()
	if in.ThemeSwitch != nil {
		sw = *in.ThemeSwitch
	}
	chooser, err := ChooserMenu(sw)
	if err != nil {
		return Result{}, err
	}
	e := Effective(v)
	base := map[string]string{}
	for k, x := range e {
		base[k] = x
	}
	base["id"] = v.ID
	with := func(extra map[string]string) map[string]string {
		m := map[string]string{}
		for k, x := range base {
			m[k] = x
		}
		for k, x := range extra {
			m[k] = x
		}
		return m
	}
	files := map[string]string{}
	body := fill(tmpl(preset.Template), base)
	if !has(level, "active_foreground", "bold", ov) {
		for _, w := range []string{"bold ", "italic ", "underline ", "dimmed ", "strikethrough "} {
			body = strings.ReplaceAll(body, w, "")
		}
	}
	files["theme/starship.toml"] = body
	files["yazi/theme.toml"] = fill(tmpl("consumers/yazi.theme.toml.tmpl"), with(map[string]string{
		"sep_open": "", "sep_close": "", "active_attrs": yaziFlags(level, "active_foreground", ov), "inactive_attrs": yaziFlags(level, "inactive_foreground", ov),
		"modified_attrs": yaziFlags(level, "git_modified", ov), "untracked_attrs": yaziFlags(level, "git_untracked", ov),
		"ignored_attrs": yaziFlags(level, "git_ignored", ov), "search_attrs": yaziFlags(level, "search_current", ov),
		"error_attrs": yaziFlags(level, "status_error", ov), "active_ink": e["status_active_ink"]}))
	files["theme/lnav/configs/aibox/theme.json"] = string(lnavJSON(e, level, ov))
	none := level == "none"
	bold := "1"
	if none {
		bold = ""
	}
	nc := sig.NoColor
	fzf := ": # NO_COLOR is present: no fzf colour"
	eza := ": # NO_COLOR is present: no eza colour"
	if !nc {
		fzf = fmt.Sprintf(`__aibox_theme_set FZF_DEFAULT_OPTS "${AIBOX_FZF_BASE} --color=%s" "${AIBOX_FZF_BASE}"`, fzfSpec(e, level, ov))
		eza = fmt.Sprintf(`__aibox_theme_set EZA_COLORS "%s"`, ezaSpec(e, level, ov))
	}
	var less []string
	for _, l := range []struct{ name, colour, attr string }{{"md", SGR(e["accent"]), bold}, {"us", SGR(e["yellow"]), pick(none, "", "4")}, {"so", SGR(e["accent"]), pick(none, "", "7")}} {
		var parts []string
		if !nc {
			parts = append(parts, l.colour)
		}
		if l.attr != "" {
			parts = append(parts, l.attr)
		}
		code := strings.Join(parts, ";")
		if code != "" {
			less = append(less, fmt.Sprintf(`__aibox_theme_set LESS_TERMCAP_%s $'\e[%sm'`, l.name, code))
		} else {
			less = append(less, fmt.Sprintf(": # level none: no decoration for LESS_TERMCAP_%s", l.name))
		}
	}
	files["theme/env.sh"] = fill(tmpl("consumers/env.sh.tmpl"), with(map[string]string{"fzf_line": fzf, "eza_line": eza, "less_block": strings.Join(less, "\n"), "error_sgr": SGR(e["red"])}))
	files["tmux/powerkit-theme.sh"] = fill(tmpl("consumers/powerkit-theme.sh.tmpl"), with(map[string]string{
		"active_ink": e["status_active_ink"], "active_style": tmuxAttrs(level, "active_foreground", ov), "inactive_style": tmuxAttrs(level, "inactive_foreground", ov),
		"error_style": tmuxAttrs(level, "status_error", ov), "ok": Mix(e["accent"], e["muted"], 35)}))
	ms := tmuxAttrs(level, "active_foreground", ov)
	if ms != "" {
		ms = "," + ms
	}
	files["tmux/palette.conf"] = fill(tmpl("consumers/palette.conf.tmpl"), with(map[string]string{"active_ink": e["status_active_ink"], "message_style": ms}))
	if chooser != "" {
		files["theme/chooser.tmux"] = chooser
	} else {
		files["theme/chooser.tmux"] = "# the theme chooser is disabled (workspace.tmux.theme_switch.enabled is false)\n"
	}
	var variant any
	if sel.Variant != nil {
		variant = *sel.Variant
	}
	var cfg any
	if sig.Colorfgbg != nil {
		cfg = *sig.Colorfgbg
	}
	var ital any
	if sig.Italic != nil {
		ital = *sig.Italic
	}
	ovm := map[string]any{}
	for k, x := range ov {
		ovm[k] = x
	}
	record := map[string]any{"schemaVersion": "aibox.theme-selection/v1", "id": v.ID, "family": sel.Family, "mode": sel.Mode,
		"effectiveMode": sel.EffectiveMode, "modeSource": sel.ModeSource, "variant": variant, "variantApplied": sel.VariantApplied, "from": from,
		"prompt": prompt, "promptFontClass": FontClass(files["theme/starship.toml"]), "emphasis": level, "emphasisRaised": raised,
		"emphasisOverrides": ovm, "signals": map[string]any{"colorfgbg": cfg, "noColor": sig.NoColor, "italic": ital}}
	files["theme/selection.json"] = string(marshalSorted(record, true))
	out := Result{Selection: record, Files: map[string][]byte{}, ID: v.ID}
	paths := make([]string, 0, len(files))
	for p := range files {
		paths = append(paths, p)
	}
	sort.Strings(paths)
	for _, p := range paths {
		out.Files[p] = []byte(files[p])
	}
	return out, nil
}

func pick(c bool, a, b string) string {
	if c {
		return a
	}
	return b
}

// MergeThemeSwitch applies the members of workspace.tmux.theme_switch (a decoded JSON object, may be nil) over the defaults
// and rejects members of the wrong type or unknown members (schemas/intent.schema.json).
func MergeThemeSwitch(m map[string]any) (ThemeSwitch, error) {
	sw := DefaultThemeSwitch()
	for k, v := range m {
		switch k {
		case "enabled", "include-mode-toggle", "confirm-restart-tuis":
			b, ok := v.(bool)
			if !ok {
				return sw, invalid("workspace.tmux.theme_switch.%s must be a boolean", k)
			}
			switch k {
			case "enabled":
				sw.Enabled = b
			case "include-mode-toggle":
				sw.IncludeModeToggle = b
			default:
				sw.ConfirmRestartTUIs = b
			}
		case "prefix-key":
			s, ok := v.(string)
			if !ok {
				return sw, invalid("workspace.tmux.theme_switch.prefix-key must be a string")
			}
			sw.PrefixKey = s
		case "themes":
			list, ok := v.([]any)
			if !ok {
				return sw, invalid("workspace.tmux.theme_switch.themes must be an array")
			}
			sw.Themes = []string{}
			for _, x := range list {
				s, ok := x.(string)
				if !ok {
					return sw, invalid("workspace.tmux.theme_switch.themes entries must be strings")
				}
				sw.Themes = append(sw.Themes, s)
			}
		default:
			return sw, invalid("workspace.tmux.theme_switch.%s is not a known member", k)
		}
	}
	return sw, nil
}
