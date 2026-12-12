//go:build twtest

package refresh

import (
	"os"
	"syscall"
)

// afterStep terminates the process with SIGKILL right after the record of
// the named step was saved, where AIBOX_TEST_KILL_AFTER_STEP names it
// (validated, authorized, executing, staged, selected, reset, reloaded,
// restored). Only the twtest build reads it.
func afterStep(step string) {
	if os.Getenv("AIBOX_TEST_KILL_AFTER_STEP") == step {
		_ = syscall.Kill(os.Getpid(), syscall.SIGKILL)
	}
}
