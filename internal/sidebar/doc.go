// Package sidebar is the model of the harness sidebar of harness-sidebar@v1 (roadmap V1-17): the parser of the
// tmux listing, the state of a harness pane, the evaluation of the metrics, the ingest of a status-line payload,
// the settings, the layout, the snapshot and its rendering. It mirrors scripts/spec/harness_sidebar_reference.py
// and reproduces the goldens of docs/specs/harness-sidebar/v1/fixtures. Time is always an explicit argument; the package
// opens no network connection and starts no program except through the Runner of its tmux client.
package sidebar

// The constants below are the values of docs/specs/harness-sidebar/v1/interfaces.json.
const (
	CollectionStaleSeconds = 10
	WorkingStaleSeconds    = 600
	MetricStaleSeconds     = 300
	MetricExpireSeconds    = 3600
	SkewSeconds            = 5
	StoppedGraceSeconds    = 3
	MessageMax             = 64
	AgentMax               = 160
	MaxRows                = 24

	MinWidth        = 20
	MaxWidth        = 60
	MaxFractionPct  = 40
	CollapsedWidth  = 4
	ExpandAtColumns = 80
	RefuseBelowCols = 40
	RefuseBelowRows = 8
	DefaultWidth    = 30

	MetricsSchema  = "aibox.sidebar-metrics/v1"
	SnapshotSchema = "aibox.sidebar-snapshot/v1"
	ErrorSchema    = "aibox.sidebar-error/v1"
	Component      = "aibox-sidebar"
	SourceClaude   = "claude-statusline"
)

// ShellCommands are the foreground commands that mean a harness has ended (state.shellCommands).
var ShellCommands = map[string]bool{"bash": true, "zsh": true, "fish": true, "sh": true}

// Harness is a row of interfaces.json harnesses.
type Harness struct {
	Kind        string // container or host_only
	Abbr        string
	Integration string
	MetricsSrc  string // "" where none
}

// Harnesses is the catalog of the twelve identities of harness-state@v2.
var Harnesses = map[string]Harness{
	"claude":   {"container", "cl", "partial", SourceClaude},
	"codex":    {"container", "cx", "partial", ""},
	"gemini":   {"container", "ge", "partial", ""},
	"aider":    {"container", "ai", "manual", ""},
	"continue": {"container", "cn", "manual", ""},
	"cursor":   {"host_only", "cu", "partial", ""},
	"copilot":  {"container", "cp", "manual", ""},
	"opencode": {"container", "oc", "manual", ""},
	"hermes":   {"container", "he", "manual", ""},
	"tau":      {"container", "ta", "manual", ""},
	"vibe":     {"container", "vi", "manual", ""},
	"pi":       {"container", "pi", "manual", ""},
}

// StateInfo holds the glyph and the label of a state (state.states).
type StateInfo struct{ Glyph, Label string }

// States maps a state to its glyph and label.
var States = map[string]StateInfo{
	"working":          {"*", "working"},
	"waiting_for_user": {"?", "waiting for you"},
	"done":             {"+", "done"},
	"idle":             {".", "idle"},
	"error":            {"!", "error"},
	"stopped":          {"x", "stopped"},
	"unknown":          {"~", "unknown"},
}

// FromAttention maps the attention state of terminal-workspace TW-134 to a sidebar state.
var FromAttention = map[string]string{
	"working": "working", "question": "waiting_for_user", "done": "done", "error": "error", "idle": "idle", "unknown": "unknown",
}

// ReasonText is state.reasonText.
var ReasonText = map[string]string{
	"signalled": "signalled", "signalled_unknown": "no state signalled", "stale_working": "no signal", "no_signal": "no signal yet",
	"signal_invalid": "signal unreadable", "no_time": "no time recorded", "clock_skew": "clock differs", "pane_dead": "pane ended",
	"process_exited": "process exited", "exited_with_error": "exited with error",
}

// MetricInfo is a row of interfaces.json metrics.
type MetricInfo struct {
	Scope string // session or account
	Label string
}

// Metrics lists the four metrics.
var Metrics = map[string]MetricInfo{
	"context":  {"session", "ctx"},
	"usage":    {"session", "use"},
	"fiveHour": {"account", "5h"},
	"weekly":   {"account", "wk"},
}

// SourceProvides lists the metrics of the source claude-statusline.
var SourceProvides = map[string][]string{SourceClaude: {"context", "fiveHour", "weekly"}}
