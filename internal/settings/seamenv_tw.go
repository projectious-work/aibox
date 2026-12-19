//go:build twtest && !aibox_testseams

package settings

// seamEnvironment of a twtest build without the tag aibox_testseams: the environment names of the
// terminal-workspace test seams (terminal-workspace@v3 TW-004; internal/terminal/seam). The shipped
// build has none.
var seamEnvironment = []string{
	"AIBOX_TEST_TW_MARKER_ROOT", "AIBOX_TEST_TW_PROC_ROOT", "AIBOX_TEST_TW_NOW", "AIBOX_TEST_TW_FAIL_RELOAD",
	"AIBOX_TEST_TW_FAIL_RESTORE", "AIBOX_TEST_TW_KILL_AFTER", "AIBOX_TEST_TW_TRACE", "AIBOX_TEST_TW_TMUX",
	"AIBOX_TEST_TW_PREVIEW_MARKER_ROOT",
}
