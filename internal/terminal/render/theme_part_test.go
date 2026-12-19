package render

import (
	"encoding/json"
	"reflect"
	"strings"
	"testing"

	"github.com/projectious-work/aibox/internal/theme"
)

func themeParts(t testing.TB) []PartFile {
	t.Helper()
	res, err := theme.Render(theme.Inputs{Theme: "gruvbox", Signals: theme.Signals{}})
	if err != nil {
		t.Fatal(err)
	}
	var parts []PartFile
	for p, data := range res.Files {
		parts = append(parts, PartFile{Path: p, Data: data})
	}
	return parts
}

func themeIntent(t testing.TB, ws map[string]any, withTheme bool) Intent {
	t.Helper()
	def := map[string]any{"name": "demo", "customizations": map[string]any{"aibox": map[string]any{"workspace": ws}}}
	o := IntentOptions{ProjectRoot: "/workspace/demo", FeatureVersion: "1.1.0"}
	if withTheme {
		o.Parts, o.ThemePart = themeParts(t), true
	}
	in, err := NewIntent(def, o)
	if err != nil {
		t.Fatal(err)
	}
	return in
}

func TestPaletteIncludeStandsBeforeThePlugins(t *testing.T) {
	var golden struct {
		Line, Rule         string
		PaletteOptions     []string `json:"paletteOptions"`
		PaletteEnvironment []string `json:"paletteEnvironment"`
	}
	load(t, "fixtures/render/palette-include.json", &golden)
	if golden.Line != PaletteIncludeLine {
		t.Fatalf("%q", PaletteIncludeLine)
	}
	with, _ := Generate(themeIntent(t, map[string]any{}, true))
	conf := string(fileData(with, "tmux/tmux.conf"))
	inc, plug := strings.Index(conf, golden.Line), strings.Index(conf, "run-shell")
	if inc < 0 || plug < 0 || inc > plug || strings.Count(conf, golden.Line) != 1 {
		t.Fatalf("include at %d, first run-shell at %d", inc, plug)
	}
	without, _ := Generate(themeIntent(t, map[string]any{}, false))
	if strings.Contains(string(fileData(without, "tmux/tmux.conf")), "palette.conf") {
		t.Fatal("a generation without the theme part must not load palette.conf")
	}
	if strings.Contains(conf, "#") && strings.Count(conf, "#RRGGBB") > 0 {
		t.Fatal("unexpected literal")
	}
	opts, env := paletteState(fileData(with, "tmux/palette.conf"))
	if !reflect.DeepEqual(opts, golden.PaletteOptions) || !reflect.DeepEqual(env, golden.PaletteEnvironment) {
		t.Fatalf("palette state %v %v", opts, env)
	}
}

func TestThemeChooserKeymapRow(t *testing.T) {
	var want []KeyBinding
	load(t, "fixtures/keymap/theme.json", &want)
	g, _ := Generate(themeIntent(t, map[string]any{}, true))
	var km []KeyBinding
	if err := json.Unmarshal(fileData(g, "tmux/keymap.json"), &km); err != nil {
		t.Fatal(err)
	}
	if got := km[len(km)-1]; !reflect.DeepEqual([]KeyBinding{got}, want) {
		t.Fatalf("%+v", got)
	}
	text := KeysTextFor(km, "C-g", true)
	if !strings.Contains(text, "Choose theme") || strings.Contains(text, "needs the Feature") {
		t.Fatal(text)
	}
	plain, _ := Generate(themeIntent(t, map[string]any{}, false))
	if strings.Contains(string(fileData(plain, "tmux/keymap.json")), `"theme"`) {
		t.Fatal("no theme row without the theme part")
	}
	if !strings.Contains(KeysText(km[:3], "C-g"), "needs the Feature workspace/theme") {
		t.Fatal("the sentence is printed where the part is absent")
	}
}

func TestThemeChooserCollisions(t *testing.T) {
	var d struct {
		Cases []struct {
			ID          string         `json:"id"`
			ThemeSwitch map[string]any `json:"themeSwitch"`
			LayoutKey   string         `json:"layoutSwitchPrefixKey"`
			LayoutOn    bool           `json:"layoutSwitchEnabled"`
			Result      string         `json:"result"`
		} `json:"cases"`
	}
	load(t, "fixtures/keymap/theme-collisions.json", &d)
	for _, c := range d.Cases {
		ws := map[string]any{"tmux": map[string]any{"theme_switch": c.ThemeSwitch, "layout_switch": map[string]any{"enabled": c.LayoutOn, "prefix-key": c.LayoutKey}}}
		def := map[string]any{"name": "demo", "customizations": map[string]any{"aibox": map[string]any{"workspace": ws}}}
		in, err := NewIntent(def, IntentOptions{ProjectRoot: "/workspace/demo", FeatureVersion: "1.1.0", Parts: themeParts(t), ThemePart: true})
		switch c.Result {
		case "invalid_input":
			if _, ok := err.(*ValidationError); !ok {
				t.Errorf("%s: want refusal, got %v", c.ID, err)
			}
		default:
			if err != nil {
				t.Errorf("%s: %v", c.ID, err)
				continue
			}
			g, _ := Generate(in)
			bound := strings.Contains(string(fileData(g, "tmux/keymap.json")), `"theme"`)
			if bound != (c.Result == "bound") {
				t.Errorf("%s: bound %v, want %s", c.ID, bound, c.Result)
			}
		}
	}
}

func TestReloadResetCoversThePalette(t *testing.T) {
	var cases []struct {
		ID                  string      `json:"id"`
		PreviousBindings    [][2]string `json:"previousBindings"`
		PreviousOptions     []string    `json:"previousOptions"`
		PreviousEnvironment []string    `json:"previousEnvironment"`
		ExpectedCommands    []string    `json:"expectedCommands"`
	}
	load(t, "fixtures/render/reload-theme-cases.json", &cases)
	for _, c := range cases {
		got := ResetCommands(c.PreviousBindings, c.PreviousOptions, c.PreviousEnvironment, "<candidate>/tmux.conf")
		if !reflect.DeepEqual(got, c.ExpectedCommands) {
			t.Errorf("%s: got %d commands want %d", c.ID, len(got), len(c.ExpectedCommands))
		}
	}
	// from a real generation: the options of the palette are reset even though tmux.conf does not set them
	a, _ := Generate(themeIntent(t, map[string]any{}, true))
	steps, err := ReloadSteps(fileData(a, "tmux/keymap.json"), fileData(a, "tmux/tmux.conf"), fileData(a, "tmux/palette.conf"), "/n/tmux.conf")
	if err != nil {
		t.Fatal(err)
	}
	for _, want := range []string{"set-option -gu @powerkit_theme", "set-option -gu status-style", "set-environment -gu AIBOX_THEME_ID", "unbind-key -T prefix T"} {
		if !contains(steps, want) {
			t.Errorf("missing %q", want)
		}
	}
}

func TestPartFreeGenerationDoesNotChange(t *testing.T) {
	a, _ := Generate(themeIntent(t, map[string]any{}, false))
	b, _ := Generate(themeIntent(t, map[string]any{}, true))
	if a.ID == b.ID || len(b.Files) != len(a.Files)+8 {
		t.Fatalf("%s %s %d %d", a.ID, b.ID, len(a.Files), len(b.Files))
	}
}
