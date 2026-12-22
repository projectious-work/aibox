//go:build mgtest

package settings

// migrationSeamEnvironment holds the environment names of the test seams of v0-migration@v1 (MG-141), accepted only in
// a build with the tag mgtest, and only these.
var migrationSeamEnvironment = []string{
	"AIBOX_TEST_STATE_ROOT", "AIBOX_TEST_CLOCK", "AIBOX_TEST_CRASH_AFTER", "AIBOX_TEST_TORN", "AIBOX_TEST_IO_ERROR",
	"AIBOX_TEST_ENDPOINT", "AIBOX_TEST_CREATE", "AIBOX_TEST_FREE_BYTES", "AIBOX_TEST_LOCK_HELD", "AIBOX_TEST_KINDS",
	"AIBOX_TEST_OWNERS", "AIBOX_TEST_SIZES", "AIBOX_TEST_UNREADABLE",
}
