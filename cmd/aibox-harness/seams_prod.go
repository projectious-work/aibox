//go:build !harnesstest

package main

// seams holds the replacements of the test executable. The shipped
// aibox-harness has none: it reads no directory, home or shell override from
// its flags or its environment (HS-123, D23).
type seams struct{}

// option reports whether a flag is a test seam; the shipped binary has none,
// so every --test-* flag is an unknown option.
func (s *seams) option(name string, next func() (string, bool)) (bool, error) {
	return false, nil
}

func (s *seams) binDir() string { return binDir }

func (s *seams) home(current string) string { return current }

func (s *seams) shell() string { return "" }

// seamsEnabled is false in the shipped binary.
const seamsEnabled = false
