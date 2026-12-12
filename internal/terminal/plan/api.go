// Package plan builds the four tmux session plans of terminal-workspace@v1
// (TW-030 to TW-037) from a parsed workspace definition. It is a pure
// function of the definition, the project root and an optional layout.
package plan

// Layouts is layouts.names, in order.
var Layouts = []string{"dev", "ai", "focus", "cowork"}

// Command is the command of a pane.
type Command struct {
	Kind    string `json:"kind"`
	Harness string `json:"harness,omitempty"`
}

// Pane is one pane of a window.
type Pane struct {
	ID      string  `json:"id"`
	Role    string  `json:"role"`
	Harness string  `json:"harness,omitempty"`
	Command Command `json:"command"`
}

// Split places Pane next to From; Percent is null for the even arrangement.
type Split struct {
	Pane      string `json:"pane"`
	From      string `json:"from"`
	Placement string `json:"placement"`
	Percent   *int   `json:"percent"`
}

// Window is one tmux window of a plan (numbered from 1).
type Window struct {
	Index     int     `json:"index"`
	Name      string  `json:"name"`
	Panes     []Pane  `json:"panes"`
	Splits    []Split `json:"splits"`
	Arrange   *string `json:"arrange"`
	FocusPane string  `json:"focusPane"`
}

// Plan is schemas/session-plan.schema.json.
type Plan struct {
	SchemaVersion string   `json:"schemaVersion"`
	Session       string   `json:"session"`
	Layout        string   `json:"layout"`
	WorkspaceDir  string   `json:"workspaceDir"`
	Windows       []Window `json:"windows"`
	FocusWindow   string   `json:"focusWindow"`
}

// Definition is a parsed devcontainer.json (harnessstate.ParseDefinition).
type Definition = map[string]any
