// Command aibox-agent-signal records the attention state of a tmux pane and
// recomputes the state of its window (terminal-workspace@v1 TW-130 to TW-141).
// It reads no settings: the configuration comes from the options that the
// generated tmux.conf sets on the server (TW-004).
package main

import (
	"encoding/json"
	"fmt"
	"io"
	"os"
	"strconv"
	"strings"
	"time"

	"github.com/projectious-work/aibox/internal/terminal/attention"
	"github.com/projectious-work/aibox/internal/terminal/featureversion"
	"github.com/projectious-work/aibox/internal/terminal/seam"
	"github.com/projectious-work/aibox/internal/terminal/session"
	"github.com/projectious-work/aibox/internal/terminal/sessionlog"
)

const usage = `usage: aibox-agent-signal STATE [--harness NAME] [--agent MODEL] [--effort LEVEL] [--hook-input] [--task TEXT] [--message TEXT] [--infer-question]
       aibox-agent-signal refresh --window ID
       aibox-agent-signal watch-codex-question --pane ID --transcript PATH --updated N
STATE: working question done error idle unknown clear
`

type process struct {
	args   []string
	env    func(string) string
	stdin  io.Reader
	stdout io.Writer
	stderr io.Writer
	sleep  func(time.Duration)
}

func main() {
	os.Exit(run(process{args: os.Args[1:], env: os.Getenv, stdin: os.Stdin, stdout: os.Stdout, stderr: os.Stderr, sleep: time.Sleep}))
}

func usageError(p process) int {
	fmt.Fprint(p.stderr, usage)
	return 2
}

var states = map[string]bool{"working": true, "question": true, "done": true, "error": true, "idle": true, "unknown": true, "clear": true}

type parsed struct {
	command                                 string
	signal                                  attention.Signal
	hookInput, infer                        bool
	agentSet                                bool
	window, pane, transcript, updatedString string
}

func parse(args []string) (parsed, bool) {
	var out parsed
	if len(args) == 0 {
		return out, false
	}
	total := 0
	for _, a := range args {
		total += len(a)
	}
	if total > attention.MaxPayload {
		return out, false
	}
	out.command = args[0]
	rest := args[1:]
	var allowed map[string]bool
	switch {
	case states[out.command]:
		out.signal.State = out.command
		allowed = map[string]bool{"--harness": true, "--agent": true, "--effort": true, "--task": true, "--message": true}
	case out.command == "refresh":
		allowed = map[string]bool{"--window": true}
	case out.command == "watch-codex-question":
		allowed = map[string]bool{"--pane": true, "--transcript": true, "--updated": true}
	default:
		return out, false
	}
	for i := 0; i < len(rest); i++ {
		a := rest[i]
		if states[out.command] && (a == "--hook-input" || a == "--infer-question") {
			if a == "--hook-input" {
				out.hookInput = true
			} else {
				out.infer = true
			}
			continue
		}
		if !allowed[a] || i+1 >= len(rest) {
			return out, false
		}
		i++
		v := rest[i]
		switch a {
		case "--harness":
			out.signal.Harness, out.signal.HarnessSet = v, true
		case "--agent":
			out.signal.Agent, out.agentSet = v, true
		case "--effort":
			out.signal.Effort = v
		case "--task":
			out.signal.Task = v
		case "--message":
			out.signal.Message = v
		case "--window":
			out.window = v
		case "--pane":
			out.pane = v
		case "--transcript":
			out.transcript = v
		case "--updated":
			out.updatedString = v
		}
	}
	switch out.command {
	case "refresh":
		return out, out.window != ""
	case "watch-codex-question":
		return out, out.pane != "" && out.transcript != "" && out.updatedString != ""
	}
	return out, true
}

// hookInput reads the members model, effort and prompt_response of the hook
// payload; malformed input is ignored (TW-141).
func hookInput(r io.Reader) (model, effort, response string) {
	data, err := io.ReadAll(io.LimitReader(r, attention.MaxHookInput+1))
	if err != nil || len(data) > attention.MaxHookInput {
		return
	}
	var m struct {
		Model          string `json:"model"`
		Effort         string `json:"effort"`
		PromptResponse string `json:"prompt_response"`
	}
	if json.Unmarshal(data, &m) != nil {
		var loose map[string]any
		if json.Unmarshal(data, &loose) != nil {
			return
		}
		model, _ = loose["model"].(string)
		effort, _ = loose["effort"].(string)
		response, _ = loose["prompt_response"].(string)
		return
	}
	return m.Model, m.Effort, m.PromptResponse
}

type lazyLog struct {
	open  func() *sessionlog.Logger
	inner *sessionlog.Logger
}

func (l *lazyLog) Emit(name string, f map[string]string) {
	if l.inner == nil {
		l.inner = l.open()
	}
	l.inner.Emit(name, f)
}

func run(p process) int {
	if len(p.args) == 1 && p.args[0] == "--version" {
		fmt.Fprintln(p.stdout, featureversion.Version)
		return 0
	}
	cmd, ok := parse(p.args)
	if !ok {
		return usageError(p)
	}
	if cmd.command == "refresh" && !session.ValidWindow(cmd.window) {
		return usageError(p)
	}
	var updated int64
	if cmd.command == "watch-codex-question" {
		n, err := strconv.ParseInt(cmd.updatedString, 10, 64)
		if err != nil || !session.ValidPane(cmd.pane) {
			return usageError(p)
		}
		updated = n
	}
	// Only the inputs of executables.inputsFromEnvironment are read.
	tmuxEnv, home := p.env("TMUX"), p.env("HOME")
	if tmuxEnv == "" || home == "" {
		return 0
	}
	socket := session.Socket(home)
	if strings.SplitN(tmuxEnv, ",", 2)[0] != socket {
		return 0
	}
	tm := session.Tmux{Socket: socket}
	backend := session.AttentionBackend{Tmux: tm}
	env := attention.Env{Backend: backend, Now: seam.Now, Git: session.Git{}, Notify: session.TTYNotifier{}}
	stateHome := p.env("XDG_STATE_HOME")
	env.Log = &lazyLog{open: func() *sessionlog.Logger {
		name := "unknown"
		if out, err := tm.Run("display-message", "-p", "#{session_name}"); err == nil {
			name = strings.TrimSpace(out)
		}
		return sessionlog.Open(stateHome, home, name, seam.Now)
	}}
	defer func() {
		if l, ok := env.Log.(*lazyLog); ok && l.inner != nil {
			l.inner.Close()
		}
	}()
	switch cmd.command {
	case "refresh":
		_ = attention.HandleRefresh(env, cmd.window)
	case "watch-codex-question":
		attention.WatchCodexQuestion(env, cmd.pane, cmd.transcript, updated, p.sleep, attention.WatchLimitSeconds)
	default:
		pane := p.env("TMUX_PANE")
		if !session.ValidPane(pane) {
			return 0
		}
		sig := cmd.signal
		if cmd.hookInput || cmd.infer {
			model, effort, response := hookInput(p.stdin)
			if cmd.hookInput {
				if !cmd.agentSet {
					sig.Agent = model
				}
				if sig.Effort == "" {
					sig.Effort = effort
				}
			}
			if cmd.infer && sig.State == "done" {
				r := strings.TrimSpace(response)
				if strings.HasSuffix(r, "?") || strings.HasSuffix(r, "？") {
					sig.State, sig.Message = "question", ""
				}
			}
		}
		_ = attention.HandleSignal(env, pane, sig)
	}
	return 0
}
