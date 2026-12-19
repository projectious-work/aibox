// Command aibox-tmux runs the terminal workspace of terminal-workspace@v3: the
// session entry, the navigation helpers and the title handling. It reads no
// settings; it reads the selected generation and honours only the environment
// inputs of executables.inputsFromEnvironment (TW-004).
package main

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"

	"github.com/projectious-work/aibox/internal/harnessstate"
	"github.com/projectious-work/aibox/internal/terminal/featureversion"
	"github.com/projectious-work/aibox/internal/terminal/plan"
	"github.com/projectious-work/aibox/internal/terminal/render"
	"github.com/projectious-work/aibox/internal/terminal/seam"
	"github.com/projectious-work/aibox/internal/terminal/session"
	"github.com/projectious-work/aibox/internal/terminal/sessionlog"
	"github.com/projectious-work/aibox/internal/terminal/signals"
)

const usage = `usage: aibox-tmux session [LAYOUT] [SESSION]
       aibox-tmux plan [--project DIR] [--layout NAME] [--format json]
       aibox-tmux keys [--format text|json]
       aibox-tmux logs
       aibox-tmux reload
       aibox-tmux switch-layout NAME [--confirm|--no-confirm]
       aibox-tmux pane HARNESS_ID
       aibox-tmux title [--preview] [--window ID]
       aibox-tmux restore-title --client TTY
`

type process struct {
	args           []string
	env            func(string) string
	cwd            string
	uid            int
	stdout, stderr io.Writer
	// terminal is the controlling terminal for the title stack; nil where there is none.
	terminal io.Writer
	// exec replaces the process (pane ends in bash, logs); tests record the call.
	exec func(path string, argv []string) error
	// attach overrides the tmux client run (tests).
	attach func(args ...string) error
	// execShell replaces the process by the user's shell with the given environment (TW-021 fallback); tests record the call.
	execShell func(path string, argv, env []string) error
	environ   func() []string
}

func main() {
	cwd, _ := os.Getwd()
	p := process{args: os.Args[1:], env: os.Getenv, cwd: cwd, uid: os.Getuid(), stdout: os.Stdout, stderr: os.Stderr,
		exec:      func(path string, argv []string) error { return syscall.Exec(path, argv, os.Environ()) },
		execShell: func(path string, argv, env []string) error { return syscall.Exec(path, argv, env) },
		environ:   os.Environ}
	if tty, err := os.OpenFile("/dev/tty", os.O_WRONLY, 0); err == nil {
		p.terminal = tty
		defer tty.Close()
	}
	os.Exit(run(p))
}

func usageError(p process, msg string) int {
	if msg != "" {
		fmt.Fprintln(p.stderr, "aibox-tmux: "+msg)
	}
	fmt.Fprint(p.stderr, usage)
	return 2
}

func fail(p process, err error) int {
	fmt.Fprintln(p.stderr, "aibox-tmux: "+err.Error())
	return 1
}

func (p process) sessionEnv() session.Env {
	home := p.env("HOME")
	tm := session.Tmux{Socket: session.Socket(home)}
	self := seam.Self()
	_, runtimeErr := os.Stat(seam.Executable("aibox-harness"))
	e := session.Env{
		Home: home, ConfigHome: session.ConfigHome(p.env("XDG_CONFIG_HOME"), home), Cwd: p.cwd, UID: p.uid,
		Self: self, Aibox: seam.Executable("aibox"), HarnessInstalled: runtimeErr == nil,
		Tmux: tm, Stdout: p.stdout, Stderr: p.stderr, Terminal: p.terminal, InsideTmux: p.env("TMUX") != "",
		Attach: p.attach,
	}
	e.Signals = func() error {
		return signals.RecordSignals(signals.SignalsPath(p.env("XDG_STATE_HOME"), home),
			signals.CollectSignals(p.env("COLORFGBG"), p.env("NO_COLOR"), p.env("TERM"), signals.ProbeItalic))
	}
	if data, err := os.ReadFile(filepath.Join(seam.MarkerRoot(), "terminal", "feature.json")); err == nil && len(data) < 1<<16 {
		var m struct {
			ConfigPath string `json:"configPath"`
			Options    struct {
				ConfigPath string `json:"configPath"`
			} `json:"options"`
		}
		if json.Unmarshal(data, &m) == nil {
			e.MarkerConfigPath = m.ConfigPath
			if e.MarkerConfigPath == "" {
				e.MarkerConfigPath = m.Options.ConfigPath
			}
		}
	}
	return e
}

func run(p process) int {
	if len(p.args) == 1 && p.args[0] == "--version" {
		fmt.Fprintln(p.stdout, featureversion.Version)
		return 0
	}
	if len(p.args) == 0 {
		return usageError(p, "")
	}
	cmd, args := p.args[0], p.args[1:]
	switch cmd {
	case "session":
		return cmdSession(p, args)
	case "plan":
		return cmdPlan(p, args)
	case "keys":
		return cmdKeys(p, args)
	case "logs":
		if len(args) != 0 {
			return usageError(p, "logs takes no argument")
		}
		return cmdLogs(p)
	case "reload":
		if len(args) != 0 {
			return usageError(p, "reload takes no argument")
		}
		e := p.sessionEnv()
		if err := session.ReloadCurrent(e.Tmux, e.Generation()); err != nil {
			return fail(p, err)
		}
		return 0
	case "switch-layout":
		return cmdSwitch(p, args)
	case "pane":
		return cmdPane(p, args)
	case "title":
		return cmdTitle(p, args)
	case "restore-title":
		return cmdRestore(p, args)
	}
	return usageError(p, "unknown subcommand "+cmd)
}

func cmdSession(p process, args []string) int {
	if len(args) > 2 {
		return usageError(p, "session takes at most LAYOUT and SESSION")
	}
	for _, a := range args {
		if strings.HasPrefix(a, "-") {
			return usageError(p, "unknown option "+a)
		}
	}
	e := p.sessionEnv()
	name := ""
	if len(args) == 2 {
		name = args[1]
	}
	layout := ""
	if len(args) >= 1 {
		layout = args[0]
	}
	e.Log = sessionlog.Open(p.env("XDG_STATE_HOME"), e.Home, orDefault(name, "aibox"), seam.Now)
	defer e.Log.Close()
	if err := e.Start(layout, name); err != nil {
		fmt.Fprintln(p.stderr, "aibox-tmux: "+err.Error())
		var usage *session.LayoutError
		if errors.As(err, &usage) { // TW-037: a refused argument is a usage error; only a failure to start tmux ends in the shell (TW-021)
			return 2
		}
		return p.shellFallback()
	}
	return 0
}

// shellFallback is TW-021: where `aibox-tmux session` cannot start tmux it runs the user's shell with
// AIBOX_TMUX_AUTOSTART=0, so that the login entry (which exec'd this program) can neither lock the user out nor loop.
// It returns only where the shell cannot be run (exit 1).
func (p process) shellFallback() int {
	shell := p.env("SHELL")
	if shell == "" || !filepath.IsAbs(shell) {
		shell = "/bin/sh"
	}
	fmt.Fprintf(p.stderr, "aibox-tmux: tmux could not be started; continuing in %s with AIBOX_TMUX_AUTOSTART=0\n", shell)
	environ := os.Environ
	if p.environ != nil {
		environ = p.environ
	}
	env := []string{"AIBOX_TMUX_AUTOSTART=0"}
	for _, kv := range environ() {
		if !strings.HasPrefix(kv, "AIBOX_TMUX_AUTOSTART=") {
			env = append(env, kv)
		}
	}
	run := p.execShell
	if run == nil {
		run = func(path string, argv, env []string) error { return syscall.Exec(path, argv, env) }
	}
	if err := run(shell, []string{"-" + filepath.Base(shell)}, env); err != nil {
		fmt.Fprintln(p.stderr, "aibox-tmux: the shell could not be run: "+err.Error())
	}
	return 1
}

func orDefault(v, d string) string {
	if v == "" {
		return d
	}
	return v
}

func cmdPlan(p process, args []string) int {
	var project, layout string
	for i := 0; i < len(args); i++ {
		switch args[i] {
		case "--project", "--layout", "--format":
			if i+1 >= len(args) {
				return usageError(p, args[i]+" needs a value")
			}
			i++
			switch args[i-1] {
			case "--project":
				project = args[i]
			case "--layout":
				layout = args[i]
			case "--format":
				if args[i] != "json" {
					return usageError(p, "the only format of plan is json")
				}
			}
		default:
			return usageError(p, "unknown argument "+args[i])
		}
	}
	e := p.sessionEnv()
	if project == "" {
		g := e.Generation()
		if layout == "" {
			layout = g.DefaultLayout()
		}
		pl, err := g.Plan(layout)
		if err != nil {
			return fail(p, err)
		}
		data, _ := plan.Marshal(pl)
		_, _ = p.stdout.Write(data)
		return 0
	}
	root, err := filepath.Abs(project)
	if err != nil {
		return fail(p, err)
	}
	var def map[string]any
	for _, rel := range []string{".devcontainer/devcontainer.json", ".devcontainer.json"} {
		raw, err := os.ReadFile(filepath.Join(root, rel))
		if err != nil {
			continue
		}
		if def, err = harnessstate.ParseDefinition(raw); err != nil {
			return fail(p, err)
		}
		break
	}
	if def == nil {
		return fail(p, fmt.Errorf("no Dev Container definition in %s", root))
	}
	if layout == "" {
		// TW-030, TW-032: the plan is the one the session entry builds, so the layout of the current
		// generation (which may come from an invocation-only layout of its refresh) wins over the settings.
		if g := e.Generation(); g.Present() {
			layout = g.DefaultLayout()
		} else if layout = plan.SettingsLayout(def); layout == "" {
			layout = "dev"
		}
	}
	pl, err := plan.Build(def, root, layout)
	if err != nil {
		return fail(p, err)
	}
	data, _ := plan.Marshal(pl)
	_, _ = p.stdout.Write(data)
	return 0
}

func cmdKeys(p process, args []string) int {
	format := "text"
	if len(args) == 2 && args[0] == "--format" {
		format = args[1]
	} else if len(args) != 0 {
		return usageError(p, "keys takes --format text|json")
	}
	if format != "text" && format != "json" {
		return usageError(p, "the format is text or json")
	}
	g := p.sessionEnv().Generation()
	raw, err := g.ReadFile("keymap.json")
	if err != nil {
		return fail(p, fmt.Errorf("no generated keymap; run `aibox refresh`: %w", err))
	}
	if format == "json" {
		_, _ = p.stdout.Write(raw)
		return 0
	}
	var km []render.KeyBinding
	if err := json.Unmarshal(raw, &km); err != nil {
		return fail(p, err)
	}
	fmt.Fprint(p.stdout, render.KeysTextFor(km, g.Prefix(), g.HasThemePart()))
	return 0
}

func cmdLogs(p process) int {
	home := p.env("HOME")
	state := p.env("XDG_STATE_HOME")
	if state == "" {
		state = filepath.Join(home, ".local", "state")
	}
	var files []string
	for _, n := range []string{"aibox.log", "session.log"} {
		f := filepath.Join(state, "aibox", "logs", n)
		if info, err := os.Stat(f); err == nil && info.Mode().IsRegular() {
			files = append(files, f)
		}
	}
	if len(files) == 0 {
		fmt.Fprintln(p.stdout, "No aibox log file exists yet (aibox.log needs logging.file; session.log is written by the session helpers).")
		return 0
	}
	viewer, argv := "", []string(nil)
	if path, err := exec.LookPath("lnav"); err == nil {
		argv = []string{"lnav"}
		// TW-075: where the theme part is rendered the popup wears the theme (premise U2)
		if theme := filepath.Join(p.sessionEnv().Generation().Current(), "theme", "lnav"); isDir(theme) {
			argv = append(argv, "-I", theme)
		}
		viewer, argv = path, append(argv, files...)
	} else if path, err := exec.LookPath("less"); err == nil {
		viewer, argv = path, append([]string{"less", "-R"}, files...)
	}
	if viewer == "" {
		return fail(p, fmt.Errorf("neither lnav nor less is installed"))
	}
	if err := p.exec(viewer, argv); err != nil {
		return fail(p, err)
	}
	return 0
}

func cmdSwitch(p process, args []string) int {
	name, confirm := "", true
	for _, a := range args {
		switch a {
		case "--confirm":
			confirm = true
		case "--no-confirm":
			confirm = false
		default:
			if strings.HasPrefix(a, "-") || name != "" {
				return usageError(p, "unknown argument "+a)
			}
			name = a
		}
	}
	if name == "" {
		return usageError(p, "switch-layout needs a layout name")
	}
	e := p.sessionEnv()
	e.Log = sessionlog.Open(p.env("XDG_STATE_HOME"), e.Home, "aibox", seam.Now)
	defer e.Log.Close()
	if err := e.SwitchLayout(name, confirm, ""); err != nil {
		return fail(p, err)
	}
	return 0
}

func cmdPane(p process, args []string) int {
	if len(args) != 1 || !session.ValidHarness(args[0]) {
		return usageError(p, "pane needs one harness ID")
	}
	id := args[0]
	signal := func(a ...string) {
		seam.Trace("exec", "aibox-agent-signal", a...)
		c := exec.Command("aibox-agent-signal", a...)
		c.Stdout, c.Stderr = nil, nil
		_ = c.Run()
	}
	launch := func(id string) error {
		seam.Trace("exec", "aibox-harness", "launch", id)
		c := exec.Command("aibox-harness", "launch", id)
		c.Stdin, c.Stdout, c.Stderr = os.Stdin, os.Stdout, os.Stderr
		return c.Run()
	}
	session.PaneRun{Signal: signal, Launch: launch}.Run(id)
	if err := p.exec("/bin/bash", []string{"bash"}); err != nil {
		return fail(p, err)
	}
	return 0
}

func cmdTitle(p process, args []string) int {
	window := ""
	for i := 0; i < len(args); i++ {
		switch args[i] {
		case "--preview":
		case "--window":
			if i+1 >= len(args) {
				return usageError(p, "--window needs an ID")
			}
			i++
			window = args[i]
			if !session.ValidWindow(window) {
				return usageError(p, "invalid window ID")
			}
		default:
			return usageError(p, "unknown argument "+args[i])
		}
	}
	tm := session.Tmux{Socket: session.Socket(p.env("HOME"))}
	call := []string{"display-message", "-p"}
	if window != "" {
		call = append(call, "-t", window)
	}
	out, err := tm.Run(append(call, "#{E:set-titles-string}")...)
	if err != nil {
		return fail(p, err)
	}
	fmt.Fprintln(p.stdout, strings.TrimRight(out, "\n"))
	return 0
}

func cmdRestore(p process, args []string) int {
	if len(args) != 2 || args[0] != "--client" {
		return usageError(p, "restore-title needs --client TTY")
	}
	tty := args[1]
	resolved, err := filepath.EvalSymlinks(tty)
	if err != nil || !strings.HasPrefix(resolved, "/dev/") {
		return 0
	}
	f, err := os.OpenFile(resolved, os.O_WRONLY|syscall.O_NONBLOCK|syscall.O_NOCTTY, 0)
	if err != nil {
		return 0
	}
	defer f.Close()
	session.RestoreTitleOnly(f)
	return 0
}

func isDir(path string) bool {
	info, err := os.Stat(path)
	return err == nil && info.IsDir()
}
