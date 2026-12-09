//go:build unix

package harnesslaunch

import (
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"syscall"
)

// Streams are the standard streams of the pane.
type Streams struct {
	In  *os.File
	Out *os.File
	Err io.Writer
}

// Shell returns the fallback shell: $SHELL when it is an absolute executable
// path, else /bin/bash. override replaces both (the test executable only).
func Shell(override string) string {
	if override != "" {
		return override
	}
	if shell := os.Getenv("SHELL"); filepath.IsAbs(shell) {
		if info, err := os.Stat(shell); err == nil && info.Mode().IsRegular() && info.Mode().Perm()&0o111 != 0 {
			return shell
		}
	}
	return "/bin/bash"
}

// RunChild runs the harness executable of an exec decision as a child with no
// argument, the inherited environment plus AIBOX_AGENT_HARNESS, the inherited
// streams and the current directory (HS-024). It returns the exit status;
// interrupt signals that the terminal also sends to the child do not end the
// launcher, so the fallback shell always starts.
func RunChild(decision Decision, streams Streams) (int, error) {
	command := exec.Command(decision.Argv[0])
	command.Args = []string{decision.Argv[0]}
	command.Env = append(os.Environ(), AddedVariable+"="+*decision.Harness)
	command.Stdin, command.Stdout, command.Stderr = streams.In, streams.Out, streams.Err
	signals := make(chan os.Signal, 4)
	signal.Notify(signals, syscall.SIGINT, syscall.SIGQUIT, syscall.SIGTERM, syscall.SIGHUP)
	defer signal.Stop(signals)
	if err := command.Start(); err != nil {
		return 0, err
	}
	done := make(chan error, 1)
	go func() { done <- command.Wait() }()
	for {
		select {
		case received := <-signals:
			// The terminal delivers SIGINT and SIGQUIT to the whole foreground
			// group; a termination or hang-up request is forwarded.
			if received == syscall.SIGTERM || received == syscall.SIGHUP {
				_ = command.Process.Signal(received)
			}
		case err := <-done:
			var exit *exec.ExitError
			switch {
			case err == nil:
				return 0, nil
			case errors.As(err, &exit):
				status := exit.ExitCode()
				if status < 0 {
					if wait, ok := exit.Sys().(syscall.WaitStatus); ok && wait.Signaled() {
						status = 128 + int(wait.Signal())
					} else {
						status = 1
					}
				}
				return status, nil
			default:
				return 1, err
			}
		}
	}
}

// ExecShell replaces the launcher with the interactive, login-like shell. It
// returns only when the replacement failed.
func ExecShell(shell string) error {
	argv0 := "-" + filepath.Base(shell)
	err := syscall.Exec(shell, []string{argv0}, os.Environ())
	return fmt.Errorf("cannot start the fallback shell: %w", err)
}
