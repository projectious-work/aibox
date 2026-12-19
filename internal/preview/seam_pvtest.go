//go:build pvtest

package preview

import "os"

// Seam returns the value of a test seam (executables.testSeams); only test builds (tag pvtest) honour them.
func Seam(name string) string { return os.Getenv(name) }
