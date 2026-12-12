//go:build twtest

package refresh

import (
	"errors"
	"os"
	"syscall"
)

// afterStep terminates the process with SIGKILL right after the record of
// the named step was saved, where AIBOX_TEST_TW_KILL_AFTER names it
// (validated, authorized, executing, staged, selected, reset, reloaded,
// restored). Only the twtest build reads it.
func afterStep(step string) {
	if os.Getenv("AIBOX_TEST_TW_KILL_AFTER") == step {
		_ = syscall.Kill(os.Getpid(), syscall.SIGKILL)
	}
}

// seamReloadFailure makes the reload of the new generation fail (AIBOX_TEST_TW_FAIL_RELOAD=1).
func seamReloadFailure() error {
	if os.Getenv("AIBOX_TEST_TW_FAIL_RELOAD") == "1" {
		return errors.New("test seam: the reload fails")
	}
	return nil
}

// seamRestoreFailure makes the restore of the previous generation fail too (AIBOX_TEST_TW_FAIL_RESTORE=1).
func seamRestoreFailure() error {
	if os.Getenv("AIBOX_TEST_TW_FAIL_RESTORE") == "1" {
		return errors.New("test seam: the restore fails")
	}
	return nil
}
