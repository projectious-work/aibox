//go:build unix

package main

import (
	"fmt"
	"io"
	"os"

	"github.com/projectious-work/aibox/internal/harnesslaunch"
)

// launch performs a decision: it runs the harness when the decision is exec,
// prints the warning line of a fallback, and finally replaces itself with the
// interactive shell. It returns only when the shell cannot start.
func launch(decision harnesslaunch.Decision, shellOverride string, stderr io.Writer) int {
	if decision.Decision == "exec" {
		status, err := harnesslaunch.RunChild(decision, harnesslaunch.Streams{In: os.Stdin, Out: os.Stdout, Err: stderr})
		switch {
		case err != nil:
			fmt.Fprintln(stderr, harnesslaunch.WarningLine("binary_not_executable", *decision.Harness, ""))
		case status != 0:
			fmt.Fprintln(stderr, harnesslaunch.WarningLine("harness_exited", *decision.Harness, fmt.Sprintf("status=%d", status)))
		}
	} else if decision.Warning != nil {
		fmt.Fprintln(stderr, *decision.Warning)
	}
	if err := harnesslaunch.ExecShell(harnesslaunch.Shell(shellOverride)); err != nil {
		fmt.Fprintln(stderr, "aibox-harness: the fallback shell cannot start")
	}
	return exitInternal
}
