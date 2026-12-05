//go:build harnesstest

package main

import "errors"

// seams holds the three flags of aibox-harness-test (launcher.testSeams): the
// same sources and command as aibox-harness with the build tag harnesstest.
type seams struct {
	bin, homeDir, shellPath string
}

func (s *seams) option(name string, next func() (string, bool)) (bool, error) {
	var target *string
	switch name {
	case "--test-bin-dir":
		target = &s.bin
	case "--test-home":
		target = &s.homeDir
	case "--test-shell":
		target = &s.shellPath
	default:
		return false, nil
	}
	value, ok := next()
	if !ok || value == "" {
		return true, errors.New(name + " needs a value")
	}
	*target = value
	return true, nil
}

func (s *seams) binDir() string {
	if s.bin != "" {
		return s.bin
	}
	return binDir
}

func (s *seams) home(current string) string {
	if s.homeDir != "" {
		return s.homeDir
	}
	return current
}

func (s *seams) shell() string { return s.shellPath }

// seamsEnabled is true in aibox-harness-test.
const seamsEnabled = true
