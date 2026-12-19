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

// PaneExpirer is implemented by a backend that can end a done pane conditionally: the pane becomes idle with an empty
// message only where it still holds the state done that was read and the time of that signal. A signal that arrives
// between the read and the write then wins (TW-133, TW-134); without it the whole pane would be written back.
type PaneExpirer interface {
	ExpirePane(id string, was Pane) error
}

// maxSettle bounds the passes of one evaluation: after each write the panes are read again, and a window that a
// signal of another process changed in the meantime is written again.
const maxSettle = 3

func evaluate(e Env, cfg Config, trigger PaneState, fromSignal bool) error {
	var (
		prev    string
		agg     Window
		list    []*Pane
		now     int64
		started bool
	)
	for pass := 0; pass < maxSettle; pass++ {
		panes, err := e.Backend.WindowPanes(trigger.WindowID)
		if err != nil {
			return err
		}
		now = e.Now().Unix()
		list = make([]*Pane, len(panes))
		was := make([]Pane, len(panes))
		for i := range panes {
			list[i] = &panes[i].Pane
			was[i] = panes[i].Pane
		}
		agg = Aggregate(list, cfg, now)
		for i := range panes {
			if was[i].State != panes[i].State {
				// A pane that closes at this moment makes the write fail: the window is still written (the check after the write reads
				// the panes again), so one lost pane never leaves the window as it was.
				_ = e.expire(panes[i].ID, was[i], panes[i].Pane)
			}
		}
		if !started {
			if prev, err = e.Backend.WindowState(trigger.WindowID); err != nil {
				return err
			}
			started = true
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
		// A signal of another process may have written a pane after it was read here: read again, and write again
		// where the window no longer follows the panes.
		check, err := e.Backend.WindowPanes(trigger.WindowID)
		if err != nil {
			return err
		}
		again := make([]*Pane, len(check))
		for i := range check {
			again[i] = &check[i].Pane
		}
		// The whole aggregate decides, not the state alone: two overlapping signals of the same state differ in message, task or harness.
		if Aggregate(again, cfg, e.Now().Unix()) == agg {
			break
		}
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

// expire stores the end of the done time-to-live of a pane, conditionally where the backend can.
func (e Env) expire(id string, was, now Pane) error {
	if x, ok := e.Backend.(PaneExpirer); ok {
		return x.ExpirePane(id, was)
	}
	return e.Backend.SetPane(id, now)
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
