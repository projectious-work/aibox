//go:build !trtest

package settings

// trustSeamEnvironment is empty in the shipped build: every AIBOX_TEST_TR_
// name is an unknown name like any other.
var trustSeamEnvironment []string
