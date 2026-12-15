package refresh

import (
	"bytes"
	"context"
	"errors"
	"github.com/projectious-work/aibox/internal/terminal/seam"
	"os"
	"os/exec"
	"strings"
	"time"
)

// ChildLimit bounds every child process (TW-271).
const ChildLimit = 5 * time.Second

// outputLimit bounds the captured output of a child.
const outputLimit = 64 * 1024

// Output is the result of a child process.
type Output struct {
	Stdout, Stderr string
	ExitCode       int
}

// Runner runs a child process given as an argument vector; no value is ever
// passed through a shell (TW-270).
type Runner interface {
	Run(ctx context.Context, argv []string) (Output, error)
}

// ExecRunner is the production Runner.
type ExecRunner struct{}

type limited struct {
	buf bytes.Buffer
}

func (l *limited) Write(p []byte) (int, error) {
	if room := outputLimit - l.buf.Len(); room > 0 {
		if len(p) > room {
			l.buf.Write(p[:room])
		} else {
			l.buf.Write(p)
		}
	}
	return len(p), nil
}

// Run implements Runner with the bound of ChildLimit and a clean TMUX
// environment (the socket is always named explicitly).
func (ExecRunner) Run(ctx context.Context, argv []string) (Output, error) {
	if len(argv) == 0 {
		return Output{}, errors.New("empty command")
	}
	ctx, cancel := context.WithTimeout(ctx, ChildLimit)
	defer cancel()
	seam.Trace("exec", argv[0], argv[1:]...)
	cmd := exec.CommandContext(ctx, argv[0], argv[1:]...)
	var env []string
	for _, entry := range os.Environ() {
		if !strings.HasPrefix(entry, "TMUX=") && !strings.HasPrefix(entry, "TMUX_PANE=") {
			env = append(env, entry)
		}
	}
	cmd.Env = env
	var stdout, stderr limited
	cmd.Stdout, cmd.Stderr = &stdout, &stderr
	err := cmd.Run()
	out := Output{Stdout: stdout.buf.String(), Stderr: stderr.buf.String()}
	var exit *exec.ExitError
	if errors.As(err, &exit) {
		out.ExitCode = exit.ExitCode()
		return out, nil
	}
	if err != nil {
		return out, err
	}
	return out, nil
}
