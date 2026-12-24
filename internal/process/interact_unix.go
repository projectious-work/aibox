//go:build linux || darwin

package process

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

// Interact runs one already-authorized child on the caller's terminal for
// `attach`: the given streams are connected to the child as they are, no
// output is captured, and the child stays in the caller's process group like
// a foreground process. SIGINT, SIGTERM and SIGHUP that reach the caller are
// passed on to the child. It returns the child's exit status once the child
// started; an error means the child did not start (or could not be waited
// for) and no status is meaningful.
func Interact(req Request, stdin io.Reader, stdout, stderr io.Writer) (int, error) {
	if !filepath.IsAbs(req.Executable) || !filepath.IsAbs(req.Directory) {
		return 0, errors.New("executable and working directory must be absolute")
	}
	for _, entry := range req.Environment {
		if len(entry) == 0 || entry[0] == '=' || !containsEquals(entry) {
			return 0, fmt.Errorf("invalid environment entry")
		}
	}
	cmd := exec.Command(req.Executable, req.Arguments...)
	cmd.Dir = req.Directory
	if req.Argument0 != "" {
		cmd.Args[0] = req.Argument0
	}
	cmd.Env = make([]string, len(req.Environment))
	copy(cmd.Env, req.Environment)
	cmd.Stdin, cmd.Stdout, cmd.Stderr = stdin, stdout, stderr
	signals := make(chan os.Signal, 4)
	signal.Notify(signals, syscall.SIGINT, syscall.SIGTERM, syscall.SIGHUP)
	defer signal.Stop(signals)
	if err := cmd.Start(); err != nil {
		return 0, err
	}
	done := make(chan struct{})
	go func() {
		for {
			select {
			case sig := <-signals:
				_ = cmd.Process.Signal(sig)
			case <-done:
				return
			}
		}
	}()
	err := cmd.Wait()
	close(done)
	var exit *exec.ExitError
	switch {
	case err == nil:
		return 0, nil
	case errors.As(err, &exit):
		if status, ok := exit.Sys().(syscall.WaitStatus); ok && status.Signaled() {
			return 128 + int(status.Signal()), nil
		}
		return exit.ExitCode(), nil
	default:
		return 0, err
	}
}

func containsEquals(entry string) bool {
	for i := 0; i < len(entry); i++ {
		if entry[i] == '=' {
			return true
		}
	}
	return false
}
