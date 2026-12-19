package session

import (
	"fmt"
	"strings"

	"github.com/projectious-work/aibox/internal/terminal/plan"
)

// Runner is the tmux client; Tmux implements it and the tests fake it.
type Runner interface {
	Run(args ...string) (string, error)
}

// yaziScript starts Yazi when a client is attached to the session or after 5
// seconds, whichever is first, runs a shell where Yazi is not installed and
// ends in an interactive bash (TW-052).
const yaziScript = `i=0
while [ "$i" -lt 5 ] && [ -z "$(tmux list-clients -t "$TMUX_PANE" -F x 2>/dev/null)" ]; do sleep 1; i=$((i+1)); done
if command -v yazi >/dev/null 2>&1; then yazi; fi
exec bash`

const lazygitScript = `if command -v lazygit >/dev/null 2>&1; then lazygit; fi
exec bash`

const plainHarnessScript = `aibox-agent-signal unknown --harness "$1" 2>/dev/null
exec bash`

// Builder creates the windows and panes of a plan with argument vectors only.
type Builder struct {
	Tmux Runner
	// Self is the aibox-tmux executable that harness panes run.
	Self string
	// Session is the target session of appended windows.
	Session string
	// Override replaces the pane commands (tests only).
	Override func(plan.Pane) []string
	// Runtime reports whether aibox-harness is installed (TW-023).
	Runtime bool
}

// command returns the argv of a pane's process; nil means the default shell.
func (b Builder) command(p plan.Pane) []string {
	if b.Override != nil {
		return b.Override(p)
	}
	switch p.Command.Kind {
	case "files":
		return []string{"bash", "-c", yaziScript}
	case "lazygit":
		return []string{"bash", "-c", lazygitScript}
	case "harness":
		if b.Runtime {
			return []string{b.Self, "pane", p.Command.Harness}
		}
		return []string{"bash", "-c", plainHarnessScript, "_", p.Command.Harness}
	}
	return nil
}

// setRole sets the pane option @aibox_role to the role of the plan (TW-051).
func (b Builder) setRole(paneID, role string) error {
	_, err := b.Tmux.Run("set-option", "-p", "-t", paneID, "@aibox_role", role)
	return err
}

// NeedsNotice reports whether the plan has a harness pane that falls back to a
// shell because the launcher is missing.
func (b Builder) NeedsNotice(p plan.Plan) bool {
	if b.Runtime {
		return false
	}
	for _, w := range p.Windows {
		for _, pane := range w.Panes {
			if pane.Command.Kind == "harness" {
				return true
			}
		}
	}
	return false
}

// Window builds one window of the plan. create makes the first pane and returns its pane ID.
func (b Builder) Window(w plan.Window, dir string, create func(name, dir string, cmd []string) (string, error)) (windowID string, err error) {
	ids := map[string]string{}
	first := w.Panes[0]
	id, err := create(w.Name, dir, b.command(first))
	if err != nil {
		return "", err
	}
	ids[first.ID] = id
	if err := b.setRole(id, first.Role); err != nil {
		return "", err
	}
	panes := map[string]plan.Pane{}
	for _, p := range w.Panes {
		panes[p.ID] = p
	}
	for _, s := range w.Splits {
		from, ok := ids[s.From]
		pane, known := panes[s.Pane]
		if !ok || !known {
			return "", fmt.Errorf("plan: split %q from %q is not in window %q", s.Pane, s.From, w.Name)
		}
		args := []string{"split-window", "-d", "-P", "-F", "#{pane_id}", "-t", from, "-c", dir}
		if s.Placement == "right" {
			args = append(args, "-h")
		} else {
			args = append(args, "-v")
		}
		if s.Percent != nil {
			args = append(args, "-l", fmt.Sprintf("%d%%", *s.Percent))
		}
		args = append(args, b.command(pane)...)
		out, err := b.Tmux.Run(args...)
		if err != nil {
			return "", err
		}
		ids[s.Pane] = strings.TrimSpace(out)
		if err := b.setRole(ids[s.Pane], pane.Role); err != nil {
			return "", err
		}
	}
	win, err := b.Tmux.Run("display-message", "-p", "-t", id, "#{window_id}")
	if err != nil {
		return "", err
	}
	windowID = strings.TrimSpace(win)
	if w.Arrange != nil {
		if _, err := b.Tmux.Run("select-layout", "-t", windowID, *w.Arrange); err != nil {
			return "", err
		}
	}
	if fp, ok := ids[w.FocusPane]; ok {
		if _, err := b.Tmux.Run("select-pane", "-t", fp); err != nil {
			return "", err
		}
	}
	return windowID, nil
}

// Windows builds every window of a plan in order and returns their window IDs
// and the ID of the plan's focus window. createFirst makes the very first
// window; the other windows are appended with new-window.
func (b Builder) Windows(p plan.Plan, createFirst func(name, dir string, cmd []string) (string, error)) (ids []string, focus string, err error) {
	for i, w := range p.Windows {
		create := func(name, dir string, cmd []string) (string, error) {
			args := []string{"new-window", "-d", "-P", "-F", "#{pane_id}", "-a", "-t", b.Session + ":$", "-n", name, "-c", dir}
			out, err := b.Tmux.Run(append(args, cmd...)...)
			return strings.TrimSpace(out), err
		}
		if i == 0 && createFirst != nil {
			create = createFirst
		}
		id, err := b.Window(w, p.WorkspaceDir, create)
		if err != nil {
			return ids, focus, err
		}
		ids = append(ids, id)
		if w.Name == p.FocusWindow {
			focus = id
		}
	}
	return ids, focus, nil
}
