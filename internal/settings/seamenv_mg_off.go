//go:build !mgtest

package settings

// migrationSeamEnvironment is empty in the shipped build: every AIBOX_TEST_ name of the migration is an unknown name
// like any other (MG-141).
var migrationSeamEnvironment []string
