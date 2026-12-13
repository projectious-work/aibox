package render

import (
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"regexp"
	"sort"
	"strings"
	"testing"

	"github.com/projectious-work/aibox/internal/terminal/plan"
)

func specFile(t testing.TB, rel string) []byte {
	t.Helper()
	dir, _ := os.Getwd()
	for {
		if data, err := os.ReadFile(filepath.Join(dir, "spec/terminal-workspace/v1", rel)); err == nil {
			return data
		}
		parent := filepath.Dir(dir)
		if parent == dir {
			t.Fatalf("spec file %s not found", rel)
		}
		dir = parent
	}
}

func load(t testing.TB, rel string, into any) {
	t.Helper()
	if err := json.Unmarshal(specFile(t, rel), into); err != nil {
		t.Fatalf("%s: %v", rel, err)
	}
}

func workspaceOf(t testing.TB, raw map[string]any) Config {
	t.Helper()
	cfg, err := ParseConfig(raw)
	if err != nil {
		t.Fatalf("ParseConfig: %v", err)
	}
	return cfg
}

// splitWords tokenizes a tmux command line far enough for the lines that the
// renderer writes: words separated by blanks, single quotes with '\” joins.
func splitWords(line string) []string {
	var words []string
	var cur strings.Builder
	inWord, quoted := false, false
	for i := 0; i < len(line); i++ {
		ch := line[i]
		switch {
		case quoted:
			if ch == '\'' {
				quoted = false
			} else {
				cur.WriteByte(ch)
			}
		case ch == '\'':
			quoted, inWord = true, true
		case ch == '\\' && i+1 < len(line):
			i++
			cur.WriteByte(line[i])
			inWord = true
		case ch == ' ':
			if inWord {
				words = append(words, cur.String())
				cur.Reset()
				inWord = false
			}
		default:
			cur.WriteByte(ch)
			inWord = true
		}
	}
	if inWord {
		words = append(words, cur.String())
	}
	return words
}

// evaluate is render.optionEvaluation: the set-option and set-hook lines of the
// managed tmux.conf in order, later lines replacing earlier ones; bindings are
// collected as (table, key, command).
func evaluate(conf string) (map[string]string, []KeyBinding) {
	opts := map[string]string{}
	var binds []KeyBinding
	bindLine := regexp.MustCompile(`^bind-key -T (\S+) (\S+|'(?:[^']|'\\'')*') (.*)$`)
	for _, line := range strings.Split(conf, "\n") {
		switch {
		case strings.HasPrefix(line, "set-option -g ") || strings.HasPrefix(line, "set-hook -g "):
			w := splitWords(line)
			opts[w[2]] = w[3]
		case strings.HasPrefix(line, "bind-key "):
			m := bindLine.FindStringSubmatch(line)
			key := m[2]
			if strings.HasPrefix(key, "'") {
				key = splitWords(key)[0]
			}
			binds = append(binds, KeyBinding{Table: m[1], Key: key, Command: m[3]})
		}
	}
	return opts, binds
}

func TestOptionsEqualTheGolden(t *testing.T) {
	var cases []struct {
		ID        string         `json:"id"`
		Workspace map[string]any `json:"workspace"`
		Project   string         `json:"project"`
		Session   string         `json:"session"`
		Expected  map[string]string
	}
	load(t, "fixtures/render/option-cases.json", &cases)
	for _, c := range cases {
		t.Run(c.ID, func(t *testing.T) {
			cfg := workspaceOf(t, c.Workspace)
			intent := Intent{Config: cfg, Project: c.Project, Session: c.Session, Layout: cfg.Layout(), FeatureVersion: "1.0.0"}
			conf, _, _ := intent.Model()
			got, _ := evaluate(string(conf))
			for k, want := range c.Expected {
				// SD-10: no segment of a third-party Feature is shipped (SD-30 of the dev note).
				if strings.Contains(k, "aibox_mcp") || strings.Contains(k, "aibox_mig") {
					continue
				}
				want = dropProcessSegments(want)
				g, ok := got[k]
				if strings.HasPrefix(k, "status-format[") {
					g = wideForm(g) // SD-31 of the dev note: the goldens are the wide-client form of the conditionals of TW-093
				}
				if !ok || g != want {
					t.Errorf("%s: got %q (set %v), want %q", k, g, ok, want)
				}
			}
			// every option of the conf outside the golden is a documented extra
			for k := range got {
				if _, ok := c.Expected[k]; !ok && !strings.HasPrefix(k, "@aibox_status_") && k != "@aibox_layout" && !strings.HasPrefix(k, navigatorPrefix) {
					t.Errorf("undocumented option %s in the generated tmux.conf", k)
				}
			}
		})
	}
}

func TestConfHasNoColourLiteral(t *testing.T) {
	re := regexp.MustCompile(`(?i)(#[0-9a-f]{6}\b|\b(fg|bg|fill)=|colou?r\d|\bcolou?r\b|\bbrightblack\b)`)
	for _, ws := range []map[string]any{nil, {"tmux": map[string]any{"status": map[string]any{"mode": "plain"}}}} {
		intent := Intent{Config: workspaceOf(t, ws), Project: "p", Session: "s", Layout: "dev", FeatureVersion: "1.0.0"}
		conf, _, _ := intent.Model()
		if m := re.FindString(string(conf)); m != "" {
			t.Errorf("colour literal %q (TW-018)", m)
		}
	}
}

func TestKeymapEqualsTheGolden(t *testing.T) {
	var def []KeyBinding
	load(t, "fixtures/keymap/default.json", &def)
	if got := Keymap(workspaceOf(t, nil), "aibox"); !reflect.DeepEqual(got, def) {
		t.Errorf("default keymap differs:\n%v\n%v", got, def)
	}
	var variants []struct {
		ID        string         `json:"id"`
		Workspace map[string]any `json:"workspace"`
		Bindings  []KeyBinding   `json:"bindings"`
	}
	load(t, "fixtures/keymap/variants.json", &variants)
	for _, v := range variants {
		if got := Keymap(workspaceOf(t, v.Workspace), "aibox"); !reflect.DeepEqual(got, v.Bindings) {
			t.Errorf("%s differs", v.ID)
		}
	}
}

func TestConfBindingsEqualTheKeymap(t *testing.T) {
	var variants []struct {
		ID        string         `json:"id"`
		Workspace map[string]any `json:"workspace"`
	}
	load(t, "fixtures/keymap/variants.json", &variants)
	spaces := []map[string]any{nil}
	for _, v := range variants {
		spaces = append(spaces, v.Workspace)
	}
	for _, ws := range spaces {
		cfg := workspaceOf(t, ws)
		intent := Intent{Config: cfg, Project: "p", Session: "aibox", Layout: "dev", FeatureVersion: "1.0.0"}
		conf, km, _ := intent.Model()
		_, binds := evaluate(string(conf))
		if len(binds) != len(km) {
			t.Fatalf("%d bindings written, %d in the keymap", len(binds), len(km))
		}
		for i := range km {
			if binds[i].Table != km[i].Table || binds[i].Key != km[i].Key || binds[i].Command != km[i].Command {
				t.Errorf("binding %d: %v vs %v", i, binds[i], km[i])
			}
		}
		if !strings.Contains(string(conf), "unbind-key C-b\n") {
			t.Error("C-b is not unbound")
		}
		// no plugin binding is written by aibox for a key outside the keymap
		for _, b := range binds {
			if b.Key == "C-j" {
				t.Error("C-j is bound")
			}
		}
	}
}

// wideForm evaluates the narrow-client conditionals of TW-093 for a client that is wide enough: `#{?cond,,TEXT}` becomes TEXT
// and `#,` a comma, which is the unconditional value that the frozen goldens show.
func wideForm(v string) string {
	for {
		i := strings.Index(v, "#{?#{e|<:#{client_width},")
		if i < 0 {
			break
		}
		// find the end of the whole conditional
		d := 0
		end := -1
		for k := i; k < len(v); k++ {
			if v[k] == '#' && k+1 < len(v) && v[k+1] == '{' {
				d++
			}
			if v[k] == '}' {
				d--
				if d == 0 {
					end = k
					break
				}
			}
		}
		body := v[i+2 : end] // ?COND,,TEXT without the closing brace
		cut := strings.Index(body, "},,")
		v = v[:i] + body[cut+3:] + v[end+1:]
	}
	return strings.ReplaceAll(v, "#,", ",")
}

// dropProcessSegments removes the segments aibox_mcp and aibox_mig from a comma separated
// value of the specification's goldens (SD-30 of the dev note).
func dropProcessSegments(value string) string {
	parts := strings.Split(value, ",")
	kept := parts[:0:0]
	for _, p := range parts {
		if p != "aibox_mcp" && p != "aibox_mig" {
			kept = append(kept, p)
		}
	}
	return strings.Join(kept, ",")
}

func TestStatusLayoutEqualsTheGolden(t *testing.T) {
	var cases []struct {
		ID        string         `json:"id"`
		Workspace map[string]any `json:"workspace"`
		Expected  StatusLayout   `json:"expected"`
	}
	load(t, "fixtures/status/layout-cases.json", &cases)
	for _, c := range cases {
		for _, l := range []*[]string{&c.Expected.Line1Left, &c.Expected.Line1Right, &c.Expected.Line2Left, &c.Expected.Line2Right} {
			*l = strings.FieldsFunc(dropProcessSegments(strings.Join(*l, ",")), func(r rune) bool { return r == ',' })
		}
		if got := ResolveStatusLayout(workspaceOf(t, c.Workspace)); !reflect.DeepEqual(got, c.Expected) {
			t.Errorf("%s: got %+v want %+v", c.ID, got, c.Expected)
		}
	}
}

func TestProviderURLs(t *testing.T) {
	var doc struct {
		Providers []struct {
			Provider string  `json:"provider"`
			URL      *string `json:"status-url"`
		} `json:"providers"`
	}
	load(t, "fixtures/status/provider-urls.json", &doc)
	if len(doc.Providers) != len(providerIDs) {
		t.Fatalf("%d providers", len(doc.Providers))
	}
	for i, p := range doc.Providers {
		want := ""
		if p.URL != nil {
			want = *p.URL
		}
		if providerIDs[i] != p.Provider || DefaultStatusURL(p.Provider) != want {
			t.Errorf("%s: %q != %q", p.Provider, DefaultStatusURL(p.Provider), want)
		}
	}
}

func TestTitleEqualsTheGolden(t *testing.T) {
	var cases []struct {
		ID, Format, DirectoryStyle string
		MaxLength                  int
		Values                     map[string]string
		Expression, Expected       string
	}
	load(t, "fixtures/title/cases.json", &cases)
	for _, c := range cases {
		if err := ValidateTitleFormat(c.Format); err != nil {
			t.Errorf("%s: %v", c.ID, err)
		}
		if got := TitleExpression(c.Format, c.DirectoryStyle, c.MaxLength); got != c.Expression {
			t.Errorf("%s expression: got %q want %q", c.ID, got, c.Expression)
		}
		if got := TitlePreview(c.Format, c.DirectoryStyle, c.MaxLength, c.Values); got != c.Expected {
			t.Errorf("%s preview: got %q want %q", c.ID, got, c.Expected)
		}
	}
}

func TestInvalidTitleFormatsAndValuesAreRefused(t *testing.T) {
	var formats []struct{ Format, Reason string }
	load(t, "fixtures/title/invalid-formats.json", &formats)
	for _, f := range formats {
		if _, err := ParseConfig(map[string]any{"tmux": map[string]any{"title": map[string]any{"format": f.Format}}}); err == nil {
			t.Errorf("format %q (%s) accepted", f.Format, f.Reason)
		} else if ve, ok := err.(*ValidationError); !ok || ve.Path != "workspace.tmux.title.format" {
			t.Errorf("format %q: error %v lacks the path", f.Format, err)
		}
	}
	var values []struct {
		Field string `json:"field"`
		Value any    `json:"value"`
	}
	load(t, "fixtures/title/invalid-values.json", &values)
	for _, v := range values {
		var section map[string]any
		parts := strings.Split(v.Field, ".")
		switch parts[0] {
		case "notifications":
			section = map[string]any{"notifications": map[string]any{parts[1]: v.Value}}
		case "states":
			section = map[string]any{"title": map[string]any{"states": map[string]any{parts[1]: v.Value}}}
		default:
			section = map[string]any{"title": map[string]any{parts[0]: v.Value}}
		}
		if _, err := ParseConfig(map[string]any{"tmux": section}); err == nil {
			t.Errorf("%s=%v accepted", v.Field, v.Value)
		}
	}
}

func TestOtherRefusals(t *testing.T) {
	bad := []map[string]any{
		{"status": map[string]any{"refresh": map[string]any{"interval-seconds": 0.0}}},
		{"status": map[string]any{"layout": map[string]any{"line1-right": []any{"nope"}}}},
		{"status": map[string]any{"layout": map[string]any{"line1-right": []any{"cpu", "cpu"}}}},
		{"status": map[string]any{"labels": map[string]any{"cloud": ""}}},
		{"status": map[string]any{"model_providers": map[string]any{"providers": []any{map[string]any{"provider": "x"}}}}},
		{"status": map[string]any{"model_providers": map[string]any{"providers": []any{map[string]any{"provider": "aws"}, map[string]any{"provider": "aws"}}}}},
		{"prefix": "C-g'; run-shell x"},
		{"layout": "grid"},
		{"surprise": true},
	}
	for _, b := range bad {
		if _, err := ParseConfig(map[string]any{"tmux": b}); err == nil {
			t.Errorf("%v accepted", b)
		}
	}
}

func TestReloadStepsEqualTheGolden(t *testing.T) {
	var cases []struct {
		ID               string
		PreviousBindings [][2]string
		PreviousOptions  []string
		ExpectedCommands []string
	}
	load(t, "fixtures/render/reload-cases.json", &cases)
	for _, c := range cases {
		got := ResetCommands(c.PreviousBindings, c.PreviousOptions, "<candidate>/tmux.conf")
		if !reflect.DeepEqual(got, c.ExpectedCommands) {
			t.Errorf("%s differs: got %d commands want %d", c.ID, len(got), len(c.ExpectedCommands))
		}
	}
}

func TestReloadStepsFromAGeneration(t *testing.T) {
	a := mustGenerate(t, nil)
	steps, err := ReloadSteps(fileData(a, "tmux/keymap.json"), fileData(a, "tmux/tmux.conf"), "/n/tmux.conf")
	if err != nil {
		t.Fatal(err)
	}
	if steps[len(steps)-1] != "source-file /n/tmux.conf" || steps[0] != "unbind-key -T prefix C-g" {
		t.Errorf("steps %v", steps)
	}
	if !contains(steps, "set-option -gu pane-died[90]") || !contains(steps, "set-option -gu prefix") {
		t.Error("option reset missing")
	}
	// B bound nothing that A did not, so the reset covers every option of B
	bOpts := optionNames(fileData(mustGenerate(t, map[string]any{"tmux": map[string]any{"title": map[string]any{"enabled": false}}}), "tmux/tmux.conf"))
	aOpts := optionNames(fileData(a, "tmux/tmux.conf"))
	for _, n := range bOpts {
		if !contains(aOpts, n) {
			t.Errorf("option %s of B is not reset by the reset computed from A", n)
		}
	}
}

func contains(l []string, s string) bool {
	for _, e := range l {
		if e == s {
			return true
		}
	}
	return false
}

func fileData(g Generation, path string) []byte {
	for _, f := range g.Files {
		if f.Path == path {
			return f.Data
		}
	}
	return nil
}

func mustGenerate(t testing.TB, ws map[string]any) Generation {
	t.Helper()
	def := map[string]any{"name": "demo", "customizations": map[string]any{"aibox": map[string]any{"workspace": ws}}}
	if ws == nil {
		def = map[string]any{"name": "demo"}
	}
	intent, err := NewIntent(def, IntentOptions{ProjectRoot: "/workspace/demo", FeatureVersion: "1.0.0"})
	if err != nil {
		t.Fatal(err)
	}
	g, err := Generate(intent)
	if err != nil {
		t.Fatal(err)
	}
	return g
}

func TestGenerationIsDeterministicAndVerifies(t *testing.T) {
	a, b := mustGenerate(t, nil), mustGenerate(t, nil)
	if a.ID != b.ID || string(a.Manifest) != string(b.Manifest) || !regexp.MustCompile(`^[0-9a-f]{12}$`).MatchString(a.ID) {
		t.Fatal("not deterministic")
	}
	var names []string
	for _, f := range a.Files {
		names = append(names, f.Path)
		if len(f.Data) == 0 || f.Mode != "0644" {
			t.Errorf("%s", f.Path)
		}
	}
	want := []string{"tmux/tmux.conf", "tmux/keymap.json", "tmux/plan.dev.json", "tmux/plan.ai.json", "tmux/plan.focus.json", "tmux/plan.cowork.json"}
	if !reflect.DeepEqual(names, want) {
		t.Errorf("files %v", names)
	}
	read := func(p string) ([]byte, error) { return fileData(a, p), nil }
	if paths, err := VerifyManifest(a.Manifest, read); err != nil || len(paths) != 6 {
		t.Fatalf("verify: %v %v", paths, err)
	}
	tampered := func(p string) ([]byte, error) { return append(fileData(a, p), 'x'), nil }
	if _, err := VerifyManifest(a.Manifest, tampered); err == nil {
		t.Error("tampered file verified")
	}
	if strings.Contains(string(a.Manifest), "/workspace") || strings.Contains(string(a.Manifest), "demo") {
		t.Error("the manifest holds a path or a name")
	}
	// a different setting gives another generation; an equal one (explicit default) the same
	if c := mustGenerate(t, map[string]any{"tmux": map[string]any{"prefix": "C-a"}}); c.ID == a.ID {
		t.Error("prefix change gave the same ID")
	}
	if d := mustGenerate(t, map[string]any{"tmux": map[string]any{"prefix": "C-g"}}); d.ID != a.ID {
		t.Error("explicit default changed the ID")
	}
	var m map[string]any
	if err := json.Unmarshal(a.Manifest, &m); err != nil {
		t.Fatal(err)
	}
}

func TestManifestInvalidFixturesAreRefused(t *testing.T) {
	for _, f := range []string{"manifest-mode-writable", "manifest-traversal", "manifest-user-owner"} {
		if _, err := VerifyManifest(specFile(t, "fixtures/render/invalid/"+f+".json"), nil); err == nil {
			t.Errorf("%s verified", f)
		}
	}
	if _, err := VerifyManifest(specFile(t, "fixtures/render/manifest.example.json"), nil); err != nil {
		t.Errorf("the example manifest: %v", err)
	}
}

func TestDefaultBindingsCopyEqualsTheSpec(t *testing.T) {
	if string(defaultBindingsJSON) != string(specFile(t, "fixtures/render/tmux-default-bindings.json")) {
		t.Error("data/tmux-default-bindings.json differs from the spec fixture")
	}
}

func TestLayoutSettingPrecedence(t *testing.T) {
	def := map[string]any{"customizations": map[string]any{"aibox": map[string]any{"workspace": map[string]any{"layout": "focus", "tmux": map[string]any{"layout": "cowork"}}}}}
	i, err := NewIntent(def, IntentOptions{ProjectRoot: "/p", FeatureVersion: "1.0.0"})
	if err != nil || i.Layout != "cowork" {
		t.Fatalf("%v %q", err, i.Layout)
	}
	i, err = NewIntent(def, IntentOptions{ProjectRoot: "/p", FeatureVersion: "1.0.0", Layout: "ai"})
	if err != nil || i.Layout != "ai" {
		t.Fatalf("%v %q", err, i.Layout)
	}
	if _, err := NewIntent(def, IntentOptions{ProjectRoot: "/p", FeatureVersion: "1.0.0", Layout: "grid"}); err == nil {
		t.Error("unknown layout accepted")
	}
	var _ = plan.Layouts
	var _ = sort.Strings
}
