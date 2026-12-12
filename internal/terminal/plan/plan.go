package plan

import (
	"encoding/json"
	"errors"
	"fmt"
	"path/filepath"
	"regexp"
	"strings"
	"unicode"

	"github.com/projectious-work/aibox/internal/harnessstate"
)

// SchemaVersion is the schemaVersion of a plan.
const SchemaVersion = "aibox.session-plan/v1"

var featureKey = regexp.MustCompile(`^(?:[a-z0-9.-]+(?::[0-9]+)?/)(?:[a-z0-9._/-]+/)?aibox-features/([a-z-]+/[a-z0-9-]+)(?:[:@].+)?$`)

// ValidLayout reports whether name is one of the four layouts.
func ValidLayout(name string) bool {
	for _, l := range Layouts {
		if l == name {
			return true
		}
	}
	return false
}

func asMap(v any) map[string]any { m, _ := v.(map[string]any); return m }

// Workspace returns customizations.aibox.workspace of a definition (nil when absent).
func Workspace(def Definition) map[string]any {
	return asMap(asMap(asMap(def["customizations"])["aibox"])["workspace"])
}

// SettingsLayout is the layout that the definition (the project layer) asks
// for: workspace.tmux.layout before workspace.layout (Q16), else "".
func SettingsLayout(def Definition) string {
	ws := Workspace(def)
	if s, _ := asMap(ws["tmux"])["layout"].(string); s != "" {
		return s
	}
	s, _ := ws["layout"].(string)
	return s
}

// Features returns the keys "<group>/<name>" of the aibox Features of the definition.
func Features(def Definition) map[string]bool {
	out := map[string]bool{}
	for key := range asMap(def["features"]) {
		if m := featureKey.FindStringSubmatch(key); m != nil {
			out[m[1]] = true
		}
	}
	return out
}

// Processkit reports whether the definition selects processkit (TW-115).
func Processkit(def Definition) bool {
	for f := range Features(def) {
		if f == "process/processkit" {
			return true
		}
	}
	return false
}

// SanitizeSession is the sanitizing of TW-035; "" when nothing is left.
func SanitizeSession(s string) string {
	var b strings.Builder
	for _, r := range s {
		switch {
		case r == ':' || r == '.':
			b.WriteByte('-')
		case r < 128 && (unicode.IsLetter(r) || unicode.IsDigit(r) || r == '-' || r == '_'):
			b.WriteRune(r)
		}
	}
	out := regexp.MustCompile(`-+`).ReplaceAllString(b.String(), "-")
	return strings.Trim(out, "-")
}

// SessionName is TW-035.
func SessionName(def Definition, projectRoot string) string {
	name, _ := def["name"].(string)
	configured, _ := asMap(Workspace(def)["tmux"])["session_name"].(string)
	for _, cand := range []string{configured, name, filepath.Base(projectRoot)} {
		if strings.TrimSpace(cand) == "" {
			continue
		}
		if s := SanitizeSession(cand); s != "" {
			return s
		}
	}
	return "aibox"
}

// HarnessPanes is the pane list of harness-state@v2 for the definition (TW-033).
func HarnessPanes(def Definition) []string {
	return harnessstate.Project(def, nil).Panes
}

// Binary is the executable name of a container harness ("cn" for continue).
func Binary(id string) string {
	if identity, ok := harnessstate.Lookup(id); ok && identity.Binary != "" {
		return identity.Binary
	}
	return id
}

func pane(id, role, kind, harness string) Pane {
	p := Pane{ID: id, Role: role, Command: Command{Kind: kind}}
	if harness != "" {
		p.Harness = harness
		p.Command.Harness = harness
	}
	return p
}

func split(id, from, placement string, percent int) Split {
	s := Split{Pane: id, From: from, Placement: placement}
	if percent > 0 {
		p := percent
		s.Percent = &p
	}
	return s
}

func aiWindow(harnesses []string) []Window {
	if len(harnesses) == 0 {
		return nil
	}
	panes := make([]Pane, 0, len(harnesses))
	for _, h := range harnesses {
		panes = append(panes, pane("harness-"+h, "harness", "harness", h))
	}
	splits := []Split{}
	for i := 1; i < len(panes); i++ {
		splits = append(splits, split(panes[i].ID, panes[i-1].ID, "right", 0))
	}
	w := Window{Name: "ai", Panes: panes, Splits: splits, FocusPane: panes[0].ID}
	if len(panes) > 1 {
		a := "even-horizontal"
		w.Arrange = &a
	}
	return []Window{w}
}

func single(name, id, role string) Window {
	return Window{Name: name, Panes: []Pane{pane(id, role, role, "")}, Splits: []Split{}, FocusPane: id}
}

func lazygitWindow(on bool) []Window {
	if !on {
		return nil
	}
	return []Window{single("lazygit", "lazygit", "lazygit")}
}

// Layout builds the plan of one layout from the harness panes.
func Layout(layout string, harnesses []string, lazygit bool, session, workspaceDir string) (Plan, error) {
	first := ""
	if len(harnesses) > 0 {
		first = harnesses[0]
	}
	files := pane("files", "files", "files", "")
	var wins []Window
	focus := "work"
	switch layout {
	case "ai":
		second := pane("shell-side", "shell", "shell", "")
		if first != "" {
			second = pane("harness-"+first, "harness", "harness", first)
		}
		wins = []Window{{Name: "work", Panes: []Pane{files, second}, Splits: []Split{split(second.ID, "files", "right", 50)}, FocusPane: "files"}}
		wins = append(wins, aiWindow(rest(harnesses))...)
		wins = append(wins, lazygitWindow(lazygit)...)
		wins = append(wins, single("shell", "shell", "shell"))
	case "dev":
		side := pane("shell-side", "shell", "shell", "")
		below := pane("shell-below", "shell", "shell", "")
		if first != "" {
			below = pane("harness-"+first, "harness", "harness", first)
		}
		wins = []Window{{Name: "work", Panes: []Pane{files, side, below},
			Splits: []Split{split("shell-side", "files", "right", 50), split(below.ID, "files", "below", 50)}, FocusPane: "files"}}
		wins = append(wins, lazygitWindow(lazygit)...)
		wins = append(wins, aiWindow(rest(harnesses))...)
		wins = append(wins, single("shell", "shell", "shell"))
	case "focus":
		focus = "files"
		wins = []Window{single("files", "files", "files")}
		for _, h := range harnesses {
			w := Window{Name: Binary(h), Panes: []Pane{pane("harness-"+h, "harness", "harness", h)}, Splits: []Split{}, FocusPane: "harness-" + h}
			wins = append(wins, w)
		}
		wins = append(wins, lazygitWindow(lazygit)...)
		wins = append(wins, single("shell", "shell", "shell"))
	case "cowork":
		side := pane("shell-side", "shell", "shell", "")
		wins = []Window{{Name: "work", Panes: []Pane{files, side}, Splits: []Split{split("shell-side", "files", "right", 50)}, FocusPane: "files"}}
		wins = append(wins, aiWindow(harnesses)...)
		wins = append(wins, lazygitWindow(lazygit)...)
	default:
		return Plan{}, fmt.Errorf("unknown layout %q; the layouts are dev, ai, focus and cowork", layout)
	}
	for i := range wins {
		wins[i].Index = i + 1
		if wins[i].Splits == nil {
			wins[i].Splits = []Split{}
		}
	}
	return Plan{SchemaVersion: SchemaVersion, Session: session, Layout: layout, WorkspaceDir: workspaceDir, Windows: wins, FocusWindow: focus}, nil
}

func rest(h []string) []string {
	if len(h) == 0 {
		return nil
	}
	return h[1:]
}

// Build is the plan of the layout for a definition and a project root. An
// empty layout selects SettingsLayout, else "dev" (TW-032 for the project layer).
func Build(def Definition, projectRoot, layout string) (Plan, error) {
	if layout == "" {
		layout = SettingsLayout(def)
	}
	if layout == "" {
		layout = "dev"
	}
	if !ValidLayout(layout) {
		return Plan{}, UnknownLayoutError(layout)
	}
	return Layout(layout, HarnessPanes(def), Features(def)["git-ui/lazygit"], SessionName(def, projectRoot), projectRoot)
}

// BuildAll returns the four plans by layout name.
func BuildAll(def Definition, projectRoot string) (map[string]Plan, error) {
	out := map[string]Plan{}
	for _, l := range Layouts {
		p, err := Build(def, projectRoot, l)
		if err != nil {
			return nil, err
		}
		out[l] = p
	}
	return out, nil
}

// UnknownLayoutError is the refusal of TW-037 (the caller maps it to invalid_input).
func UnknownLayoutError(name string) error {
	return fmt.Errorf("unknown layout %q; the layouts are dev, ai, focus and cowork", name)
}

// Marshal is the canonical file form of a plan (indent 2, trailing newline).
func Marshal(p Plan) ([]byte, error) {
	data, err := json.MarshalIndent(p, "", "  ")
	if err != nil {
		return nil, err
	}
	if len(data) > 64*1024 {
		return nil, errors.New("plan exceeds 64 KiB")
	}
	return append(data, '\n'), nil
}

// Parse reads a plan file (at most 64 KiB) and checks its closed shape.
func Parse(data []byte) (Plan, error) {
	if len(data) > 64*1024 {
		return Plan{}, errors.New("plan exceeds 64 KiB")
	}
	var p Plan
	dec := json.NewDecoder(strings.NewReader(string(data)))
	dec.DisallowUnknownFields()
	if err := dec.Decode(&p); err != nil {
		return Plan{}, err
	}
	if p.SchemaVersion != SchemaVersion || !ValidLayout(p.Layout) || len(p.Windows) == 0 {
		return Plan{}, errors.New("not a session plan")
	}
	return p, nil
}
