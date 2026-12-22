//go:build trtest

package settings

// trustSeamEnvironment holds the environment names of the trust-boundary test
// seams (trust-boundary@v1 testSeams).
var trustSeamEnvironment = []string{"AIBOX_TEST_TR_SWAP_AFTER_READ", "AIBOX_TEST_TR_BEFORE_WRITE"}
