// Package session drives tmux for the helpers of terminal-workspace@v1: the
// runner (argument vectors only, TW-270), the attention backend, session
// creation from a plan, the title stack and layout switching.
package session

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"os/exec"
	"path/filepath"
	"time"

	"github.com/projectious-work/aibox/internal/terminal/seam"
)

// ChildLimit is the bound on every child process (TW-271).
const ChildLimit = 5 * time.Second

// MaxOutput bounds the output read from a child.
const MaxOutput = 1 << 20

// Socket returns the tmux socket of the workspace for a home directory.
func Socket(home string) string { return filepath.Join(home, ".tmux", "aibox.sock") }

// Tmux runs the tmux client against one socket. Values are passed as
// arguments, never through a shell.
type Tmux struct {
	Socket string
	// Bin defaults to the fixed tmux binary.
	Bin string
	// Timeout defaults to ChildLimit.
	Timeout time.Duration
}

type limitedBuffer struct {
	bytes.Buffer
	n int
}

func (b *limitedBuffer) Write(p []byte) (int, error) {
	if b.Len()+len(p) > b.n {
		p = p[:max(0, b.n-b.Len())]
	}
	b.Buffer.Write(p)
	return len(p), nil
}

// Run executes `tmux -S socket args...` and returns standard output.
func (t Tmux) Run(args ...string) (string, error) {
	bin := t.Bin
	if bin == "" {
		bin = seam.TmuxBinary()
	}
	timeout := t.Timeout
	if timeout == 0 {
		timeout = ChildLimit
	}
	ctx, cancel := context.WithTimeout(context.Background(), timeout)
	defer cancel()
	seam.Trace("exec", bin, args...)
	cmd := exec.CommandContext(ctx, bin, append([]string{"-u", "-S", t.Socket}, args...)...)
	out := &limitedBuffer{n: MaxOutput}
	var stderr limitedBuffer
	stderr.n = 4096
	cmd.Stdout, cmd.Stderr = out, &stderr
	cmd.WaitDelay = time.Second
	if err := cmd.Run(); err != nil {
		if errors.Is(ctx.Err(), context.DeadlineExceeded) {
			return out.String(), fmt.Errorf("tmux %s: timed out", args[0])
		}
		return out.String(), fmt.Errorf("tmux %s: %v: %s", args[0], err, bytes.TrimSpace(stderr.Bytes()))
	}
	return out.String(), nil
}

// Chain joins command vectors with the tmux command separator.
func Chain(commands ...[]string) []string {
	var out []string
	for i, c := range commands {
		if i > 0 {
			out = append(out, ";")
		}
		out = append(out, c...)
	}
	return out
}
