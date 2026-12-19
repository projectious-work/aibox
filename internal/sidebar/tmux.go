package sidebar

import (
	"bytes"
	"context"
	"errors"
	"os"
	"os/exec"
	"strings"
	"time"

	"github.com/projectious-work/aibox/internal/sidebar/seam"
)

// TmuxTimeout is cadence.tmuxCallTimeoutSeconds.
const TmuxTimeout = 2 * time.Second

// ClientFlags are tmux.clientFlags: without -u a tmux 3.5a client in a locale that is not UTF-8 replaces each TAB and
// each character outside ASCII of its output by "_" (SB-020).
var ClientFlags = []string{"-u"}

// AllowedCommands are tmux.allowedCommands (SB-002).
var AllowedCommands = map[string]bool{
	"list-panes": true, "display-message": true, "show-options": true, "list-keys": true, "set-option": true,
	"split-window": true, "resize-pane": true, "kill-pane": true, "select-pane": true, "select-window": true,
}

// Failure kinds of a tmux call.
var (
	ErrTimeout  = errors.New("tmux timed out")
	ErrNoServer = errors.New("tmux server unavailable")
	ErrNotFound = errors.New("tmux target not found")
	ErrFailed   = errors.New("tmux failed")
	ErrForbid   = errors.New("tmux command is not allowed")
)

// Tmux runs the tmux executable (the only program that aibox-sidebar starts).
type Tmux struct {
	Bin     string
	Socket  string // -S path; "" where TMUX names the socket
	Timeout time.Duration
	// Env is the environment of the call (nil: inherit).
	Env []string
}

// NewTmux returns the client of the seam's executable.
func NewTmux(socket string) *Tmux {
	return &Tmux{Bin: seam.TmuxBinary(), Socket: socket, Timeout: TmuxTimeout}
}

// Run runs one tmux command of AllowedCommands and returns its standard output.
func (t *Tmux) Run(args ...string) (string, error) {
	if len(args) == 0 || !AllowedCommands[args[0]] {
		return "", ErrForbid
	}
	argv := append([]string{}, ClientFlags...)
	if t.Socket != "" {
		argv = append(argv, "-S", t.Socket)
	}
	argv = append(argv, EscapeSemicolons(args)...)
	seam.Trace("tmux", map[string]any{"command": args[0], "argv": argv})
	ctx, cancel := context.WithTimeout(context.Background(), t.Timeout)
	defer cancel()
	cmd := exec.CommandContext(ctx, t.Bin, argv...)
	cmd.WaitDelay = 200 * time.Millisecond
	cmd.Env = t.Env
	var out, errb bytes.Buffer
	cmd.Stdout, cmd.Stderr = &out, &errb
	err := cmd.Run()
	if ctx.Err() != nil {
		return out.String(), ErrTimeout
	}
	if err != nil {
		msg := strings.ToLower(errb.String())
		switch {
		case strings.Contains(msg, "can't find") || strings.Contains(msg, "no such"):
			return out.String(), ErrNotFound
		case strings.Contains(msg, "no server running") || strings.Contains(msg, "error connecting") ||
			strings.Contains(msg, "failed to connect") || strings.Contains(msg, "no sessions") || errors.Is(err, exec.ErrNotFound) || errors.Is(err, os.ErrNotExist):
			return out.String(), ErrNoServer
		}
		return out.String(), ErrFailed
	}
	return out.String(), nil
}

// EscapeSemicolons protects every argument that ends in ";": tmux reads such an argument of an argument vector as the end
// of a command and runs what follows as a new command (a value such as NO_COLOR=1; made `-P` a command and the whole call
// fail). The final ";" becomes "\;", which tmux turns back into a literal ";" (cmd_parse_from_arguments).
func EscapeSemicolons(args []string) []string {
	out := make([]string, len(args))
	for i, a := range args {
		if strings.HasSuffix(a, ";") {
			a = a[:len(a)-1] + `\;`
		}
		out[i] = a
	}
	return out
}
