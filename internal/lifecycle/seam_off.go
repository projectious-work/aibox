//go:build !trtest

package lifecycle

// The shipped binary has no test seam.
func afterInputsRead(string, []string) {}
