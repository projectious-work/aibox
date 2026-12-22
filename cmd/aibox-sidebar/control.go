package main

import (
	"fmt"
	"os"
	"sort"
	"strconv"
	"strings"

	"github.com/projectious-work/aibox/internal/sidebar"
)

const stateOption = "@aibox_sidebar_state"

// target is the window and the session that a control command acts on.
type target struct {
	window, session string
	rows            []sidebar.Row // the panes of the session, in listing order
	sidebarPane     string        // the sidebar pane of the window ("" where none)
	winW, winH      int
}

func (t target) windowRows() []sidebar.Row {
	var out []sidebar.Row
	for _, r := range t.rows {
		if r.WindowID == t.window {
			out = append(out, r)
		}
	}
	return out
}

// resolveTarget lists the panes of the session of the window (--window, else the window of the client or pane).
func (p process) resolveTarget(tm *sidebar.Tmux, window string) (target, *refusal) {
	t := target{window: window}
	if t.window == "" {
		args := []string{"display-message", "-p"}
		if pane := p.env("TMUX_PANE"); paneRe.MatchString(pane) {
			args = append(args, "-t", pane)
		}
		out, err := tm.Run(append(args, "#{window_id}")...)
		if err != nil {
			return t, tmuxRefusal(err)
		}
		t.window = strings.TrimSpace(out)
		if !windowRe.MatchString(t.window) {
			return t, refuse("not_in_tmux", "no window found for the client")
		}
	}
	out, err := tm.Run("display-message", "-p", "-t", t.window, "#{session_id}")
	if err != nil {
		return t, tmuxRefusal(err)
	}
	t.session = strings.TrimSpace(out)
	out, err = tm.Run("list-panes", "-s", "-F", sidebar.ControlFormat, "-t", t.window)
	if err != nil {
		return t, tmuxRefusal(err)
	}
	t.rows = sidebar.ParseListing(out).Rows
	for _, r := range t.rows {
		if r.WindowID != t.window {
			continue
		}
		t.winW, t.winH = r.WindowWidth, r.WindowHeight
		if r.Role == "sidebar" && t.sidebarPane == "" {
			t.sidebarPane = r.PaneID
		}
	}
	return t, nil
}

// desiredOption reads the session option; "" where unset.
func desiredOption(tm *sidebar.Tmux, session string) string {
	out, err := tm.Run("show-options", "-qv", "-t", session, stateOption)
	if err != nil {
		return ""
	}
	return strings.TrimSpace(out)
}

func cmdControl(p process, cmd string, args []string) int {
	switches := []string{}
	if cmd == "open" {
		switches = []string{"--auto"}
	}
	f, err := parseFlags(args, []string{"--window"}, switches)
	if err != nil {
		return usageFail(p, err.Error(), false)
	}
	auto := f["--auto"] == "true"
	if w, ok := f["--window"]; ok && !windowRe.MatchString(w) {
		return fail(p, refuse("invalid_input", "--window takes a tmux window id such as @1"), false)
	}
	l := p.logger()
	defer l.Close()
	code := controlRun(p, l, cmd, auto, f["--window"])
	return code
}

func controlRun(p process, l *sidebarLogger, cmd string, auto bool, window string) int {
	refuseOut := func(r *refusal) int {
		l.Emit("sidebar.refused", map[string]string{"code": r.code})
		if auto {
			return 0
		}
		return fail(p, r, false)
	}
	if !p.terminalMarker() {
		return refuseOut(refuse("terminal_feature_missing", "the Feature workspace/terminal is not installed"))
	}
	var settings sidebar.Settings
	if cmd != "close" {
		def := p.definitionPath("")
		if fi, err := os.Stat(def); def == "" || err != nil || !fi.Mode().IsRegular() {
			return refuseOut(refuse("sidebar_disabled", "no definition was found, so the sidebar is not enabled; run the command in the project folder or set configPath in the terminal marker"))
		}
		s, rf := p.loadSettings(def)
		if rf != nil {
			return refuseOut(rf)
		}
		if !s.Enabled {
			return refuseOut(refuse("sidebar_disabled", "customizations.aibox.workspace.sidebar.enabled is not true"))
		}
		settings = s
	}
	tm := p.tmux()
	t, rf := p.resolveTarget(tm, window)
	if rf != nil {
		return refuseOut(rf)
	}
	if auto {
		// SB-050: the window of the first listed harness pane of the session, else the window that was given.
		now := p.nowSeconds()
		for _, r := range t.rows {
			if st := sidebar.DeriveState(r, now); st != nil && sidebar.Harnesses[r.Harness].Kind == "container" {
				if r.WindowID != t.window {
					if t, rf = p.resolveTarget(tm, r.WindowID); rf != nil {
						return refuseOut(rf)
					}
				}
				break
			}
		}
	}
	cur := desiredOption(tm, t.session)
	if cmd == "toggle" {
		if t.sidebarPane != "" {
			cmd = "close"
		} else {
			cmd = "open"
		}
	}
	if cmd == "close" {
		return doClose(p, l, tm, t)
	}
	desired := "expanded"
	switch cmd {
	case "collapse":
		desired = "collapsed"
	case "open":
		if cur == "collapsed" {
			desired = "collapsed"
		}
		if auto && cur == "hidden" {
			return 0
		}
	case "fold":
		if cur == "expanded" || (cur == "" && t.sidebarPane != "") {
			desired = "collapsed"
		}
	}
	if cmd == "open" && t.sidebarPane != "" {
		return 0 // SB-050: a second open (and open --auto) changes nothing
	}
	lay := sidebar.ResolveLayout(desired, settings.Width, t.winW, t.winH)
	if lay.State == "refused" {
		return refuseOut(refuse(*lay.Reason, fmt.Sprintf("the window is %dx%d; the sidebar needs at least %d columns and %d rows", t.winW, t.winH, sidebar.RefuseBelowCols, sidebar.RefuseBelowRows)))
	}
	if t.sidebarPane != "" {
		// the option first: a collection of the pane between the two calls must not undo the change (m2)
		if _, err := tm.Run("set-option", "-t", t.session, stateOption, desired); err != nil {
			return refuseOut(tmuxRefusal(err))
		}
		if _, err := tm.Run("resize-pane", "-t", t.sidebarPane, "-x", strconv.Itoa(lay.Width)); err != nil {
			return refuseOut(tmuxRefusal(err))
		}
		ev := "sidebar.opened"
		if cmd == "fold" || cmd == "collapse" || cmd == "expand" {
			ev = "sidebar.folded"
		}
		l.Emit(ev, map[string]string{"window": t.window, "state": desired})
		return 0
	} else if rf := p.createPane(tm, t, lay.Width); rf != nil {
		return refuseOut(rf)
	}
	if _, err := tm.Run("set-option", "-t", t.session, stateOption, desired); err != nil {
		return refuseOut(tmuxRefusal(err))
	}
	ev := "sidebar.opened"
	if cmd == "fold" || cmd == "collapse" || cmd == "expand" {
		ev = "sidebar.folded"
	}
	l.Emit(ev, map[string]string{"window": t.window, "state": desired})
	return 0
}

// sidebarLogger is the logger type of the sidebar package.
type sidebarLogger = sidebar.Logger

func doClose(p process, l *sidebarLogger, tm *sidebar.Tmux, t target) int {
	if _, err := tm.Run("set-option", "-t", t.session, stateOption, "hidden"); err != nil {
		return fail(p, tmuxRefusal(err), false)
	}
	for _, r := range t.windowRows() {
		if r.Role == "sidebar" {
			if _, err := tm.Run("kill-pane", "-t", r.PaneID); err != nil && err != sidebar.ErrNotFound {
				return fail(p, tmuxRefusal(err), false)
			}
		}
	}
	l.Emit("sidebar.closed", map[string]string{"window": t.window})
	return 0
}

// shellQuote quotes a word for the pane command (sh syntax).
func shellQuote(s string) string {
	if s != "" && strings.Trim(s, "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789@%+=:,./-_") == "" {
		return s
	}
	return "'" + strings.ReplaceAll(s, "'", `'\''`) + "'"
}

// createPane opens the sidebar pane at the left of the window, over the full height, without focus (SB-050).
func (p process) createPane(tm *sidebar.Tmux, t target, width int) *refusal {
	cmd := "exec aibox-sidebar run --window " + t.window + " --config " + shellQuote(p.definitionPath(""))
	args := []string{"split-window", "-f", "-h", "-b", "-d", "-l", strconv.Itoa(width), "-t", t.window}
	if nc, ok := p.lookup("NO_COLOR"); ok {
		args = append(args, "-e", "NO_COLOR="+nc)
	}
	args = append(args, "-P", "-F", "#{pane_id}", cmd)
	out, err := tm.Run(args...)
	if err != nil {
		return tmuxRefusal(err)
	}
	pane := strings.TrimSpace(out)
	if !paneRe.MatchString(pane) {
		return refuse("tmux_unavailable", "tmux did not return a pane id")
	}
	if _, err := tm.Run("set-option", "-p", "-t", pane, "@aibox_role", "sidebar"); err != nil {
		return tmuxRefusal(err)
	}
	p.keepOneSidebar(tm, t.window)
	return nil
}

// keepOneSidebar ends every sidebar pane of the window but the oldest (SB-050: at most one). Two commands that run at the same
// time (a key pressed twice, two clients that attach) both find no sidebar and both create one. Each lists only after it has
// marked its own pane, so the one that lists last sees both; both keep the same pane.
func (p process) keepOneSidebar(tm *sidebar.Tmux, window string) {
	out, err := tm.Run("list-panes", "-s", "-F", sidebar.ControlFormat, "-t", window)
	if err != nil {
		return
	}
	var ids []string
	for _, r := range sidebar.ParseListing(out).Rows {
		if r.WindowID == window && r.Role == "sidebar" {
			ids = append(ids, r.PaneID)
		}
	}
	sort.Slice(ids, func(i, j int) bool { return sidebar.PaneNumber(ids[i]) < sidebar.PaneNumber(ids[j]) })
	for i, id := range ids {
		if i > 0 {
			_, _ = tm.Run("kill-pane", "-t", id)
		}
	}
}
