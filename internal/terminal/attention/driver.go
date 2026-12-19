package attention

import (
	"strconv"
	"strings"
	"time"
)

// PaneState is a pane as the backend reports it.
type PaneState struct {
	Pane
	WindowID string
	Path     string
}

// Backend is the tmux side of the helper; the real one runs tmux with an
// argument vector, the tests use a fake that records options.
type Backend interface {
	// Config reads the title and notification options of the server.
	Config() (Config, error)
	// Pane returns the pane, false where it is unknown.
	Pane(id string) (PaneState, bool, error)
	// WindowPanes lists the panes of a window in order.
	WindowPanes(window string) ([]PaneState, error)
	// SetPane stores the pane options (names without the prefix @aibox_attention_).
	SetPane(id string, state Pane) error
	// WindowState returns the stored window state ("" where none).
	WindowState(window string) (string, error)
	// SetWindow stores the window options.
	SetWindow(window string, w WindowOptions) error
	// ClientTTYs lists the ttys of the attached clients.
	ClientTTYs() ([]string, error)
	// RefreshClients repaints every attached client.
	RefreshClients() error
	// ScheduleRefresh arranges `aibox-agent-signal refresh --window W` after delay seconds.
	ScheduleRefresh(window string, delay int) error
}

// WindowOptions are the window options of TW-134.
type WindowOptions struct {
	Window                      Window
	Repository, Branch, Elapsed string
	Updated                     string
}

// Git derives repository and branch of a path (TW-136).
type Git interface {
	Repository(path, style, project string) string
	Branch(path string) string
}

// Notifier writes a notification to a client tty.
type Notifier interface {
	Notify(tty string, note Note)
}

// EventLog receives the session events.
type EventLog interface {
	Emit(name string, fields map[string]string)
}

// Env bundles the collaborators of a signal.
type Env struct {
	Backend Backend
	Now     func() time.Time
	Git     Git
	Notify  Notifier
	Log     EventLog
}

func (e Env) emit(name string, f map[string]string) {
	if e.Log != nil {
		e.Log.Emit(name, f)
	}
}

// HandleSignal applies a state report to a pane and recomputes its window. An unknown
// pane is not an error: the helper does nothing (TW-130).
func HandleSignal(e Env, paneID string, s Signal) error {
	cfg, err := e.Backend.Config()
	if err != nil {
		return err
	}
	ps, ok, err := e.Backend.Pane(paneID)
	if err != nil || !ok {
		return err
	}
	if s.State == "question" && s.IdlePrompt && ps.Background {
		return nil // TW-301: the idle reminder does not replace the working state of background work
	}
	now := e.Now().Unix()
	Apply(&ps.Pane, s, cfg, now)
	if err := e.Backend.SetPane(paneID, ps.Pane); err != nil {
		return err
	}
	if err := evaluate(e, cfg, ps, true); err != nil {
		return err
	}
	if ps.State == "done" && cfg.DoneTTL > 0 {
		_ = e.Backend.ScheduleRefresh(ps.WindowID, cfg.DoneTTL)
	}
	return nil
}

// HandleRefresh re-evaluates a window (the done TTL) without a new signal.
func HandleRefresh(e Env, window string) error {
	cfg, err := e.Backend.Config()
	if err != nil {
		return err
	}
	panes, err := e.Backend.WindowPanes(window)
	if err != nil || len(panes) == 0 {
		return err
	}
	return evaluate(e, cfg, panes[0], false)
}

func evaluate(e Env, cfg Config, trigger PaneState, fromSignal bool) error {
	panes, err := e.Backend.WindowPanes(trigger.WindowID)
	if err != nil {
		return err
	}
	now := e.Now().Unix()
	list := make([]*Pane, len(panes))
	was := make([]string, len(panes))
	for i := range panes {
		list[i] = &panes[i].Pane
		was[i] = panes[i].State
	}
	agg := Aggregate(list, cfg, now)
	for i := range panes {
		if was[i] != panes[i].State {
			if err := e.Backend.SetPane(panes[i].ID, panes[i].Pane); err != nil {
				return err
			}
		}
	}
	prev, err := e.Backend.WindowState(trigger.WindowID)
	if err != nil {
		return err
	}
	path := trigger.Path
	if len(panes) > 0 && path == "" {
		path = panes[0].Path
	}
	opts := WindowOptions{Window: agg, Updated: strconv.FormatInt(now, 10)}
	if e.Git != nil {
		opts.Repository = Clean(e.Git.Repository(path, cfg.RepositoryStyle, cfg.Project), MaxRepository)
		opts.Branch = Clean(e.Git.Branch(path), MaxBranch)
	} else {
		opts.Repository = Clean(cfg.Project, MaxRepository)
	}
	opts.Elapsed = elapsed(list, agg.State, now)
	if err := e.Backend.SetWindow(trigger.WindowID, opts); err != nil {
		return err
	}
	if prev != agg.State {
		e.emit("attention.changed", map[string]string{"state": agg.State})
		if fromSignal {
			if note := Notification(prev, agg, cfg); note != nil {
				e.sendNote(*note, agg.State)
			}
		}
	}
	return e.Backend.RefreshClients()
}

func (e Env) sendNote(n Note, state string) {
	ttys, err := e.Backend.ClientTTYs()
	if err != nil || e.Notify == nil {
		return
	}
	for _, tty := range ttys {
		if !strings.HasPrefix(tty, "/dev/") {
			continue
		}
		e.Notify.Notify(tty, n)
	}
	e.emit("attention.notified", map[string]string{"state": state, "protocol": n.Protocol})
}

// elapsed is the age of the newest signal of the window, written as 5s, 3m or 2h.
func elapsed(panes []*Pane, state string, now int64) string {
	var newest int64 = -1
	for _, p := range panes {
		if p.HasUpdated && p.Updated > newest {
			newest = p.Updated
		}
	}
	if newest < 0 || now < newest {
		return ""
	}
	d := now - newest
	switch {
	case d < 60:
		return strconv.FormatInt(d, 10) + "s"
	case d < 3600:
		return strconv.FormatInt(d/60, 10) + "m"
	}
	return strconv.FormatInt(d/3600, 10) + "h"
}
