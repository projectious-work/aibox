package session

import (
	"fmt"
	"regexp"
	"strconv"
	"strings"

	"github.com/projectious-work/aibox/internal/terminal/attention"
)

// sep is a printable separator: tmux escapes control characters in display-message output.
const sep = "\u241f"

var (
	paneIDPattern   = regexp.MustCompile(`^%[0-9]{1,9}$`)
	windowIDPattern = regexp.MustCompile(`^@[0-9]{1,9}$`)
)

// ValidPane reports whether s is a tmux pane ID.
func ValidPane(s string) bool { return paneIDPattern.MatchString(s) }

// ValidWindow reports whether s is a tmux window ID.
func ValidWindow(s string) bool { return windowIDPattern.MatchString(s) }

// AttentionBackend implements attention.Backend on a tmux server.
type AttentionBackend struct{ Tmux Tmux }

var paneFields = []string{"pane_id", "window_id", "pane_current_path", "@aibox_attention_state", "@aibox_attention_harness",
	"@aibox_attention_agent_model", "@aibox_attention_agent_effort", "@aibox_attention_agent", "@aibox_attention_task",
	"@aibox_attention_message", "@aibox_attention_updated"}

func paneFormat() string {
	parts := make([]string, len(paneFields))
	for i, f := range paneFields {
		parts[i] = "#{" + f + "}"
	}
	return strings.Join(parts, sep)
}

func parsePane(line string) (attention.PaneState, bool) {
	f := strings.Split(line, sep)
	if len(f) != len(paneFields) {
		return attention.PaneState{}, false
	}
	p := attention.PaneState{WindowID: f[1], Path: f[2]}
	p.ID, p.State, p.Harness = f[0], f[3], f[4]
	p.AgentModel, p.AgentEffort, p.Agent, p.Task, p.Message = f[5], f[6], f[7], f[8], f[9]
	if n, err := strconv.ParseInt(f[10], 10, 64); err == nil {
		p.Updated, p.HasUpdated = n, true
	}
	return p, true
}

// Config reads the options that the generated tmux.conf sets.
func (b AttentionBackend) Config() (attention.Config, error) {
	names := []string{"@aibox_done_ttl_seconds", "@aibox_title_message_max_length", "@aibox_title_agent_style",
		"@aibox_title_state_working", "@aibox_title_state_question", "@aibox_title_state_done", "@aibox_title_state_error", "@aibox_title_state_idle",
		"@aibox_notifications_enabled", "@aibox_notifications_protocol", "@aibox_notifications_include_message", "@aibox_notification_states",
		"@aibox_title_project", "@aibox_title_repository_style"}
	parts := make([]string, len(names))
	for i, n := range names {
		parts[i] = "#{" + n + "}"
	}
	out, err := b.Tmux.Run("display-message", "-p", strings.Join(parts, sep))
	if err != nil {
		return attention.Config{}, err
	}
	f := strings.Split(strings.TrimRight(out, "\n"), sep)
	cfg := attention.DefaultConfig()
	if len(f) != len(names) {
		return cfg, nil
	}
	if n, err := strconv.Atoi(f[0]); err == nil && n >= 0 {
		cfg.DoneTTL = n
	}
	if n, err := strconv.Atoi(f[1]); err == nil && n >= 1 && n <= 256 {
		cfg.MessageMax = n
	}
	if f[2] != "" {
		cfg.AgentStyle = f[2]
	}
	for i, s := range []string{"working", "question", "done", "error", "idle"} {
		// an option that is unset in tmux reads as empty; empty is also the idle default
		if f[3+i] != "" || s == "idle" {
			cfg.States[s] = f[3+i]
		}
	}
	cfg.Notify.Enabled = f[8] == "1"
	if f[9] != "" {
		cfg.Notify.Protocol = f[9]
	}
	cfg.Notify.IncludeMessage = f[10] != "0"
	if f[11] != "" {
		cfg.Notify.States = strings.Split(f[11], ",")
	}
	cfg.Project = f[12]
	if f[13] != "" {
		cfg.RepositoryStyle = f[13]
	}
	return cfg, nil
}

// Pane returns the pane; an unknown pane is reported as absent.
func (b AttentionBackend) Pane(id string) (attention.PaneState, bool, error) {
	if !ValidPane(id) {
		return attention.PaneState{}, false, nil
	}
	out, err := b.Tmux.Run("display-message", "-p", "-t", id, paneFormat())
	if err != nil {
		return attention.PaneState{}, false, nil
	}
	p, ok := parsePane(strings.TrimRight(out, "\n"))
	if !ok || p.ID != id {
		return attention.PaneState{}, false, nil
	}
	return p, true, nil
}

// WindowPanes lists the panes of a window.
func (b AttentionBackend) WindowPanes(window string) ([]attention.PaneState, error) {
	if !ValidWindow(window) {
		return nil, fmt.Errorf("invalid window id")
	}
	out, err := b.Tmux.Run("list-panes", "-t", window, "-F", paneFormat())
	if err != nil {
		return nil, err
	}
	var panes []attention.PaneState
	for _, line := range strings.Split(strings.TrimRight(out, "\n"), "\n") {
		if p, ok := parsePane(line); ok {
			panes = append(panes, p)
		}
	}
	return panes, nil
}

// SetPane stores the pane options of TW-134.
func (b AttentionBackend) SetPane(id string, p attention.Pane) error {
	set := func(name, value string) []string {
		return []string{"set-option", "-p", "-t", id, "@aibox_attention_" + name, value}
	}
	updated := ""
	if p.HasUpdated {
		updated = strconv.FormatInt(p.Updated, 10)
	}
	_, err := b.Tmux.Run(Chain(set("state", p.State), set("harness", p.Harness), set("agent_model", p.AgentModel),
		set("agent_effort", p.AgentEffort), set("agent", p.Agent), set("task", p.Task), set("message", p.Message), set("updated", updated))...)
	return err
}

// WindowState reads the stored window state.
func (b AttentionBackend) WindowState(window string) (string, error) {
	out, err := b.Tmux.Run("show-options", "-w", "-q", "-v", "-t", window, "@aibox_attention_state")
	return strings.TrimSpace(out), err
}

// SetWindow stores the window options of TW-134.
func (b AttentionBackend) SetWindow(window string, w attention.WindowOptions) error {
	set := func(name, value string) []string {
		return []string{"set-option", "-w", "-t", window, "@aibox_attention_" + name, value}
	}
	_, err := b.Tmux.Run(Chain(set("state", w.Window.State), set("symbol", w.Window.Symbol), set("harness", w.Window.Harness),
		set("agent", w.Window.Agent), set("task", w.Window.Task), set("message", w.Window.Message), set("repository", w.Repository),
		set("branch", w.Branch), set("elapsed", w.Elapsed), set("updated", w.Updated))...)
	return err
}

// ClientTTYs lists the ttys of the attached clients.
func (b AttentionBackend) ClientTTYs() ([]string, error) {
	out, err := b.Tmux.Run("list-clients", "-F", "#{client_tty}")
	if err != nil {
		return nil, err
	}
	var ttys []string
	for _, l := range strings.Split(out, "\n") {
		if l = strings.TrimSpace(l); l != "" {
			ttys = append(ttys, l)
		}
	}
	return ttys, nil
}

// RefreshClients repaints every attached client so that the title is redrawn.
func (b AttentionBackend) RefreshClients() error {
	ttys, err := b.ClientTTYs()
	if err != nil || len(ttys) == 0 {
		return err
	}
	var cmds [][]string
	for _, t := range ttys {
		cmds = append(cmds, []string{"refresh-client", "-t", t})
	}
	_, err = b.Tmux.Run(Chain(cmds...)...)
	return err
}

// ScheduleRefresh makes tmux run `aibox-agent-signal refresh` after delay seconds.
func (b AttentionBackend) ScheduleRefresh(window string, delay int) error {
	if !ValidWindow(window) {
		return fmt.Errorf("invalid window id")
	}
	_, err := b.Tmux.Run("run-shell", "-b", "-d", strconv.Itoa(delay+1), "aibox-agent-signal refresh --window \""+window+"\"")
	return err
}
