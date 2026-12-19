//go:build aibox_testseams

package settings

// seamEnvironment holds the environment names of the acceptance test seams,
// accepted only in a build with the tag aibox_testseams, and only these.
var seamEnvironment = []string{
	"AIBOX_TEST_KNOWLEDGE_STORE", "AIBOX_TEST_PRODUCT_VERSION", "AIBOX_TEST_REGISTRY_COLLISION",
	"AIBOX_TEST_FILE_ACCESS_LOG", "AIBOX_TEST_SOCKET_LOG",
	// the terminal-workspace seams, read by a build that also has the tag twtest (V1-09 J-OI-37)
	"AIBOX_TEST_TW_MARKER_ROOT", "AIBOX_TEST_TW_PROC_ROOT", "AIBOX_TEST_TW_NOW", "AIBOX_TEST_TW_FAIL_RELOAD",
	"AIBOX_TEST_TW_FAIL_RESTORE", "AIBOX_TEST_TW_KILL_AFTER", "AIBOX_TEST_TW_TRACE", "AIBOX_TEST_TW_TMUX",
	"AIBOX_TEST_TW_PREVIEW_MARKER_ROOT",
}
