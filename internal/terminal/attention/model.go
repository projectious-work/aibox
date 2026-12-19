// Package attention is the attention model of terminal-workspace@v3: states,
// ranks, window aggregation, the done time-to-live, input cleaning and the
// notification decision (TW-131 to TW-135, TW-163, TW-167). The model is pure;
// the executable aibox-agent-signal drives it through a Backend.
package attention

import (
	"strings"
	"unicode"
)

// Limits of attention.limits.
const (
	MaxHarness    = 160
	MaxAgent      = 160
	MaxEffort     = 32
	MaxTask       = 160
	MaxBranch     = 80
	MaxRepository = 160
	MaxPayload    = 64 * 1024
	MaxHookInput  = 1 << 20
	MaxNotice     = 200
)

// Rank is the attention rank of each state (attention.ranks).
var Rank = map[string]int{"error": 5, "question": 4, "working": 3, "done": 2, "unknown": 1, "idle": 0}

// UnknownSymbol is the fixed symbol of the state unknown (Q11).
const UnknownSymbol = "? "

// Notifications is the notifications part of the configuration.
type Notifications struct {
	Enabled        bool
	Protocol       string
	States         []string
	IncludeMessage bool
}

// Config is the configuration the helpers read from the tmux server options.
type Config struct {
	DoneTTL    int
	MessageMax int
	AgentStyle string
	States     map[string]string
	Notify     Notifications
	// Project and RepositoryStyle serve the repository derivation.
	Project         string
	RepositoryStyle string
}

// DefaultConfig holds the defaults of the title and notification settings.
func DefaultConfig() Config {
	return Config{
		DoneTTL: 10, MessageMax: 32, AgentStyle: "basename", RepositoryStyle: "basename",
		States: map[string]string{"working": "● ", "question": "❓ ", "done": "✓ ", "error": "! ", "idle": ""},
		Notify: Notifications{Protocol: "osc-9", States: []string{"question", "error"}, IncludeMessage: true},
	}
}

// Pane is the recorded attention state of one pane.
type Pane struct {
	ID          string
	State       string
	Harness     string
	AgentModel  string
	AgentEffort string
	Agent       string
	Task        string
	Message     string
	// Updated is the time of the last signal in seconds; HasUpdated is false
	// where none was recorded.
	Updated    int64
	HasUpdated bool
	// Background is the pane option _background (TW-301): the pane is working because of background work.
	Background bool
}

// Signal is one state report.
type Signal struct {
	State      string
	Harness    string
	HarnessSet bool
	Agent      string
	Effort     string
	Task       string
	Message    string
	// Background marks a done signal that TW-300 turned into working; IdlePrompt marks a question whose
	// notification_type is idle_prompt (TW-301).
	Background, IdlePrompt bool
}

// Window is the aggregate of the panes of a window.
type Window struct {
	State, Symbol, Harness, Agent, Task, Message string
}

// Note is a notification to send.
type Note struct {
	Protocol string
	Text     string
}

// Clean removes every Unicode category Cc character and U+241F (the separator of the readback) and cuts at limit
// characters (TW-135).
func Clean(value string, limit int) string {
	var b strings.Builder
	n := 0
	for _, r := range value {
		// U+241F separates the options that the helpers read back from tmux; a value never holds it.
		if unicode.Is(unicode.Cc, r) || r == '\u241f' {
			continue
		}
		if n >= limit {
			break
		}
		b.WriteRune(r)
		n++
	}
	return b.String()
}

// Apply records the signal in the pane (the state of clear is idle with an
// empty message and task).
func Apply(p *Pane, s Signal, cfg Config, now int64) {
	state := s.State
	if state == "clear" {
		state = "idle"
		s.Message, s.Task = "", ""
	}
	p.State = state
	if s.HarnessSet {
		p.Harness = Clean(s.Harness, MaxHarness)
	}
	agent := Clean(s.Agent, MaxAgent)
	effort := Clean(s.Effort, MaxEffort)
	p.AgentModel, p.AgentEffort = agent, effort
	if cfg.AgentStyle == "full" && agent != "" && effort != "" {
		agent += " " + effort
	}
	p.Agent = agent
	p.Task = Clean(s.Task, MaxTask)
	p.Message = Clean(s.Message, cfg.MessageMax)
	p.Updated, p.HasUpdated = now, true
	p.Background = s.Background && state == "working"
}

// Expire turns a done pane whose age reached the TTL into an idle pane with an
// empty message (TW-133) and reports whether it changed the pane.
func Expire(p *Pane, cfg Config, now int64) bool {
	if p.State == "done" && cfg.DoneTTL > 0 && p.HasUpdated && now-p.Updated >= int64(cfg.DoneTTL) {
		p.State, p.Message = "idle", ""
		return true
	}
	return false
}

// Aggregate evaluates the done TTL of every pane and returns the window state
// (TW-131).
func Aggregate(panes []*Pane, cfg Config, now int64) Window {
	best := Window{State: "idle"}
	bestRank, have := 0, false
	for _, p := range panes {
		Expire(p, cfg, now)
		st := p.State
		if _, ok := Rank[st]; !ok {
			st = "idle"
		}
		rank := Rank[st]
		if rank > bestRank || !have || (rank == bestRank && best.Harness == "" && p.Harness != "") {
			best = Window{State: st, Harness: p.Harness, Agent: p.Agent, Task: p.Task, Message: p.Message}
			bestRank, have = rank, true
		}
	}
	best.Symbol = Symbol(cfg, best.State)
	return best
}

// Symbol returns the state symbol; unknown has a fixed one.
func Symbol(cfg Config, state string) string {
	if s, ok := cfg.States[state]; ok {
		return s
	}
	if state == "unknown" {
		return UnknownSymbol
	}
	return ""
}

// Notification decides the notification of a signal that changed the window
// state from prev to w (TW-167).
func Notification(prev string, w Window, cfg Config) *Note {
	n := cfg.Notify
	if !n.Enabled || prev == w.State {
		return nil
	}
	listed := false
	for _, s := range n.States {
		if s == w.State {
			listed = true
		}
	}
	if !listed {
		return nil
	}
	protocol := n.Protocol
	if protocol == "" {
		protocol = "osc-9"
	}
	text := w.State
	if n.IncludeMessage && w.Message != "" {
		text += ": " + w.Message
	}
	if protocol == "osc-9" {
		return &Note{Protocol: protocol, Text: Clean(text, MaxNotice)}
	}
	return &Note{Protocol: "bell"}
}

// BackgroundTypes are the types of background work that keep a Claude pane working (attention.backgroundWork.types).
var BackgroundTypes = map[string]bool{"shell": true, "subagent": true, "workflow": true}

// RunningBackground reports whether the hook input member background_tasks holds at least one object whose status
// is exactly running and whose type is one of BackgroundTypes (TW-300). Nothing else of an entry is read.
func RunningBackground(tasks any) bool {
	list, ok := tasks.([]any)
	if !ok {
		return false
	}
	for _, e := range list {
		m, ok := e.(map[string]any)
		if !ok {
			continue
		}
		st, _ := m["status"].(string)
		ty, _ := m["type"].(string)
		if st == "running" && BackgroundTypes[ty] {
			return true
		}
	}
	return false
}
