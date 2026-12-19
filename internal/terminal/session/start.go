package session

import (
	"encoding/json"
	"errors"
	"fmt"
	"github.com/projectious-work/aibox/internal/terminal/seam"
	"io"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"syscall"

	"github.com/projectious-work/aibox/internal/terminal/plan"
	"github.com/projectious-work/aibox/internal/terminal/sessionlog"
)

var sessionName = regexp.MustCompile(`^[A-Za-z0-9_][A-Za-z0-9_-]{0,127}$`)

// ValidSessionName reports whether s is a session name that a plan may hold.
func ValidSessionName(s string) bool { return sessionName.MatchString(s) }

// Env is what `aibox-tmux session` and `switch-layout` need from the process.
type Env struct {
	Home, ConfigHome string
	Cwd              string
	// Signals is the record of terminal-signals.json that Start writes first (TW-283); nil writes nothing.
	Signals func() error
	UID              int
	// Self is the path of the aibox-tmux executable.
	Self string
	// Aibox is the aibox executable of the first render.
	Aibox string
	// HarnessInstalled reports whether aibox-harness is installed.
	HarnessInstalled bool
	// MarkerConfigPath is the configPath of the Feature marker ("" if none).
	MarkerConfigPath string
	Tmux             Tmux
	Stdout, Stderr   io.Writer
	// Terminal is the controlling terminal for the title stack (nil: none).
	Terminal io.Writer
	Log      *sessionlog.Logger
	// InsideTmux is true where $TMUX is set.
	InsideTmux bool
	// Attach runs the tmux client; the default is Env.attach.
	Attach func(args ...string) error
}

// Generation returns the selected generation.
func (e Env) Generation() Generation { return Generation{ConfigHome: e.ConfigHome} }

func (e Env) log(name string, f map[string]string) {
	if e.Log != nil {
		e.Log.Emit(name, f)
	}
}

// definitionPath finds the definition for the first render (TW-009).
func (e Env) definitionPath() string {
	if e.MarkerConfigPath != "" {
		return e.MarkerConfigPath
	}
	for _, rel := range []string{".devcontainer/devcontainer.json", ".devcontainer.json"} {
		p := e.Cwd + "/" + rel
		if info, err := os.Stat(p); err == nil && info.Mode().IsRegular() {
			return p
		}
	}
	return ""
}

// LayoutError is a refusal of the arguments of `aibox-tmux session`: an unknown layout, a drop-in that is not safe to run (TW-037) or a
// session name that is not valid. It is a usage error (exit 2), never a reason to start the user's shell (TW-021).
type LayoutError struct{ Msg string }

func (e *LayoutError) Error() string { return e.Msg }

// firstRender runs the first render and logs `refresh.started` and `refresh.completed` around it (TW-250).
func (e Env) firstRender(path string, f *os.File) error {
	e.log("refresh.started", map[string]string{"scope": "tmux"})
	out, err := runFirstRender(e.Aibox, e.Cwd, path, f)
	outcome, changed := "succeeded", "0"
	var doc struct {
		Outcome string `json:"outcome"`
		Data    struct {
			ChangedFiles []string `json:"changedFiles"`
		} `json:"data"`
	}
	if json.Unmarshal(out, &doc) == nil && doc.Outcome != "" {
		outcome, changed = doc.Outcome, strconv.Itoa(len(doc.Data.ChangedFiles))
	} else if err != nil {
		outcome = "failed"
	}
	e.log("refresh.completed", map[string]string{"outcome": outcome, "changed": changed})
	return err
}

// Start is `aibox-tmux session [LAYOUT] [SESSION]` (TW-050 to TW-054).
func (e Env) Start(layout, sessionArg string) error {
	// tmux does not create the directory of the socket $HOME/.tmux/aibox.sock (TW-004).
	_ = os.MkdirAll(filepath.Dir(e.Tmux.Socket), 0o700)
	if e.Signals != nil {
		_ = e.Signals() // a failed record never stops the session; refresh then reads the defaults
	}
	g := e.Generation()
	stderr := e.Stderr
	if stderr == nil {
		stderr = io.Discard
	}
	if !g.Present() {
		if path := e.definitionPath(); path == "" {
			fmt.Fprintln(stderr, "aibox: no Dev Container definition found for the first render; run `aibox refresh` in the project. Starting tmux with its defaults.")
		} else if f, ok := stderr.(*os.File); ok {
			if err := e.firstRender(path, f); err != nil {
				fmt.Fprintf(stderr, "aibox: the first render failed (%v); run `aibox refresh`. Starting tmux with its defaults.\n", err)
			}
		} else if err := e.firstRender(path, os.Stderr); err != nil {
			fmt.Fprintf(stderr, "aibox: the first render failed (%v); run `aibox refresh`. Starting tmux with its defaults.\n", err)
		}
	}
	if !g.Present() {
		return e.defaults(sessionArg)
	}
	if layout == "" {
		layout = g.DefaultLayout()
	}
	var p plan.Plan
	dropIn := ""
	if plan.ValidLayout(layout) {
		var err error
		if p, err = g.Plan(layout); err != nil {
			return fmt.Errorf("read the plan of layout %s: %w", layout, err)
		}
	} else if path, ok := DropIn(e.ConfigHome, layout, e.UID); ok {
		dropIn = path
		var err error
		if p, err = g.Plan(g.DefaultLayout()); err != nil {
			return err
		}
	} else {
		return &LayoutError{Msg: fmt.Sprintf("unknown layout %q: use one of %s", layout, strings.Join(plan.Layouts, ", "))}
	}
	name := p.Session
	if sessionArg != "" {
		if !ValidSessionName(sessionArg) {
			return &LayoutError{Msg: fmt.Sprintf("invalid session name %q", sessionArg)}
		}
		name = sessionArg
	}
	if e.hasSession(name) {
		e.log("session.attached", map[string]string{"session": name})
		return e.attach(name)
	}
	conf := []string{}
	if !g.IntegrationActive() {
		conf = []string{"-f", g.Conf()}
	}
	builder := Builder{Tmux: e.Tmux, Self: e.Self, Runtime: e.HarnessInstalled, Session: name}
	if builder.NeedsNotice(p) {
		fmt.Fprintln(stderr, "aibox: the harness launcher (aibox-harness) is not installed; harness panes open a plain shell. Install the Feature workspace/runtime.")
	}
	first := func(winName, dir string, cmd []string) (string, error) {
		args := append(append([]string{}, conf...), "start-server", ";",
			"set-option", "-g", "base-index", "1", ";", "set-option", "-g", "pane-base-index", "1", ";", "set-option", "-g", "renumber-windows", "on", ";",
			"new-session", "-d", "-P", "-F", "#{pane_id}", "-s", name, "-n", winName, "-c", dir)
		out, err := e.Tmux.Run(append(args, cmd...)...)
		return strings.TrimSpace(out), err
	}
	if dropIn != "" {
		if err := e.runDropIn(dropIn, name, p.WorkspaceDir, "session", conf); err != nil {
			return err
		}
	} else {
		_, focus, err := builder.Windows(p, first)
		if err != nil {
			_, _ = e.Tmux.Run("kill-session", "-t", name)
			return err
		}
		if focus != "" {
			_, _ = e.Tmux.Run("select-window", "-t", focus)
		}
	}
	// F2 reads the layout of the running plan from this session option (TW-194).
	_, _ = e.Tmux.Run("set-option", "-t", name, "@aibox_session_layout", layout)
	e.log("session.created", map[string]string{"session": name, "layout": layout})
	return e.attach(name)
}

func (e Env) hasSession(name string) bool {
	_, err := e.Tmux.Run("has-session", "-t", "="+name)
	return err == nil
}

// defaults starts tmux with its defaults and a message that names aibox refresh.
func (e Env) defaults(sessionArg string) error {
	name := "aibox"
	if sessionArg != "" && ValidSessionName(sessionArg) {
		name = sessionArg
	}
	if !e.hasSession(name) {
		if _, err := e.Tmux.Run("-f", "/dev/null", "new-session", "-d", "-s", name, "-c", e.Cwd, ";",
			"display-message", "aibox: no generated configuration; run `aibox refresh`"); err != nil {
			return err
		}
	}
	return e.attach(name)
}

// runDropIn runs a user layout script with the outputs of TW-004; the session
// has one shell window that the script may use or replace.
func (e Env) runDropIn(path, name, dir, mode string, conf []string) error {
	// R-DROPIN (dev note): the script creates the session on AIBOX_TMUX_SOCKET itself (TW-037 runs it with the outputs of
	// TW-004 and names no pre-created window); the server is started first with the generation, kept alive while the
	// script has made no session, and set back to exit-empty on afterwards.
	if mode == "session" {
		args := append(append([]string{}, conf...), "start-server", ";", "set-option", "-g", "exit-empty", "off")
		if _, err := e.Tmux.Run(args...); err != nil {
			return err
		}
		defer func() { _, _ = e.Tmux.Run("set-option", "-g", "exit-empty", "on") }()
	}
	seam.Trace("exec", path)
	cmd := exec.Command(path)
	cmd.Dir = dir
	cmd.Env = append(os.Environ(), "AIBOX_TMUX_SESSION="+name, "AIBOX_TMUX_SOCKET="+e.Tmux.Socket, "AIBOX_WORKSPACE="+dir, "AIBOX_LAYOUT_MODE="+mode)
	cmd.Stdout, cmd.Stderr = e.Stderr, e.Stderr
	return cmd.Run()
}

// attach runs the tmux client under the title stack (TW-054): the push before
// it, the empty title and the pop exactly once after it, whatever ends it.
func (e Env) attach(name string) error {
	if e.Attach != nil {
		return e.Attach("attach-session", "-t", "="+name)
	}
	stack := &TitleStack{W: e.Terminal}
	stack.Push()
	defer stack.Restore()
	verb := "attach-session"
	if e.InsideTmux {
		verb = "switch-client"
	}
	seam.Trace("exec", e.tmuxBin(), verb)
	cmd := exec.Command(e.tmuxBin(), "-u", "-S", e.Tmux.Socket, verb, "-t", "="+name)
	cmd.Stdin, cmd.Stdout, cmd.Stderr = os.Stdin, os.Stdout, os.Stderr
	if err := cmd.Start(); err != nil {
		return err
	}
	sigs := make(chan os.Signal, 4)
	signal.Notify(sigs, syscall.SIGHUP, syscall.SIGINT, syscall.SIGTERM)
	defer signal.Stop(sigs)
	done := make(chan error, 1)
	go func() { done <- cmd.Wait() }()
	for {
		select {
		case err := <-done:
			var exit *exec.ExitError
			if errors.As(err, &exit) {
				err = nil
			}
			e.log("session.killed", map[string]string{"session": name})
			_ = err
			return err
		case s := <-sigs:
			_ = cmd.Process.Signal(s)
		}
	}
}

func (e Env) tmuxBin() string {
	if e.Tmux.Bin != "" {
		return e.Tmux.Bin
	}
	return seamTmux()
}

// SwitchLayout is `aibox-tmux switch-layout NAME [--confirm|--no-confirm]` (TW-055).
func (e Env) SwitchLayout(name string, confirm bool, sessionTarget string) error {
	g := e.Generation()
	var p plan.Plan
	dropIn := ""
	if plan.ValidLayout(name) {
		var err error
		if p, err = g.Plan(name); err != nil {
			return err
		}
	} else if path, ok := DropIn(e.ConfigHome, name, e.UID); ok {
		dropIn = path
		var err error
		if p, err = g.Plan(g.DefaultLayout()); err != nil {
			return err
		}
	} else {
		return fmt.Errorf("unknown layout %q: use one of %s", name, strings.Join(plan.Layouts, ", "))
	}
	if sessionTarget == "" {
		out, err := e.Tmux.Run("display-message", "-p", "#{session_name}")
		if err != nil {
			return err
		}
		sessionTarget = strings.TrimSpace(out)
	}
	if confirm {
		apps, err := e.apps(sessionTarget)
		if err != nil {
			return err
		}
		label := "Yes - kill: " + apps + " and rebuild"
		_, err = e.Tmux.Run("display-menu", "-T", "Switch layout", escapeHash(label), "y",
			"run-shell -b "+word(shWord(e.Self)+" switch-layout "+name+" --no-confirm"), "No - cancel", "n", "")
		return err
	}
	old, err := e.Tmux.Run("list-windows", "-t", sessionTarget, "-F", "#{window_id}")
	if err != nil {
		return err
	}
	builder := Builder{Tmux: e.Tmux, Self: e.Self, Runtime: e.HarnessInstalled, Session: sessionTarget}
	if dropIn != "" {
		if err := e.runDropIn(dropIn, sessionTarget, p.WorkspaceDir, "switch", nil); err != nil {
			return err
		}
	} else if _, _, err := builder.Windows(p, nil); err != nil {
		return err
	}
	for _, id := range strings.Fields(old) {
		if ValidWindow(id) {
			_, _ = e.Tmux.Run("kill-window", "-t", id)
		}
	}
	_, _ = e.Tmux.Run("move-window", "-r", "-t", sessionTarget)
	_, _ = e.Tmux.Run("select-window", "-t", sessionTarget+":^")
	e.log("session.layout_switched", map[string]string{"session": sessionTarget, "layout": name})
	return nil
}

func escapeHash(s string) string { return strings.ReplaceAll(s, "#", "##") }

// apps lists the sorted distinct pane commands of the session except shells and sleep.
func (e Env) apps(session string) (string, error) {
	out, err := e.Tmux.Run("list-panes", "-s", "-t", session, "-F", "#{pane_current_command}")
	if err != nil {
		return "", err
	}
	skip := map[string]bool{"bash": true, "zsh": true, "fish": true, "sh": true, "sleep": true}
	set := map[string]bool{}
	for _, c := range strings.Split(out, "\n") {
		if c = strings.TrimSpace(c); c != "" && !skip[c] {
			set[c] = true
		}
	}
	if len(set) == 0 {
		return "(only shells)", nil
	}
	var list []string
	for c := range set {
		list = append(list, c)
	}
	sort.Strings(list)
	return strings.Join(list, ", "), nil
}

// word quotes s as one tmux word that no expansion touches.
func word(s string) string { return "'" + strings.ReplaceAll(s, "'", `'\''`) + "'" }

// shWord quotes s as one POSIX shell word.
func shWord(s string) string { return word(s) }
