//go:build drtest

package settings

// drSeamEnvironment holds the environment names of the test seams of doctor@v2,
// accepted only in a build with the tag drtest.
var drSeamEnvironment = []string{"AIBOX_TEST_DR_ROOT", "AIBOX_TEST_DR_NOW", "AIBOX_TEST_DR_REGISTRY_HOST", "AIBOX_TEST_DR_CA_FILE"}
