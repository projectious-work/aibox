//go:build audiotest

package main

import (
	"errors"
	"strings"
)

// seams holds the flags of aibox-audio-test (executable.seams): the same
// sources and command as aibox-audio with the build tag audiotest. The flag
// --test-root DIR is the root of every file read and of container detection.
// --test-platform linux|darwin is a second seam of the test build only: the
// macOS scenarios of the specification cannot run on a Linux gate without it
// (see the spec defect SD-2 of docs/dev-notes/V1-14-audio-bridge.md).
type seams struct {
	root, platform string
}

func (s *seams) option(name string, next func() (string, bool)) (bool, error) {
	var target *string
	switch name {
	case "--test-root":
		target = &s.root
	case "--test-platform":
		target = &s.platform
	default:
		return false, nil
	}
	value, ok := next()
	if !ok || value == "" {
		return true, errors.New(name + " needs a value")
	}
	if name == "--test-platform" && value != "linux" && value != "darwin" {
		return true, errors.New("--test-platform is linux or darwin")
	}
	*target = value
	return true, nil
}

// apply reads the AIBOX_AUDIO_* variables that only the test build honours;
// the flags win over them.
func (s *seams) apply(env []string) (string, string) {
	root, platform := s.root, s.platform
	for _, entry := range env {
		key, value, _ := strings.Cut(entry, "=")
		switch key {
		case "AIBOX_AUDIO_TEST_ROOT", "AIBOX_AUDIO_ROOT":
			if root == "" {
				root = value
			}
		case "AIBOX_AUDIO_TEST_PLATFORM":
			if platform == "" {
				platform = value
			}
		}
	}
	return root, platform
}

// seamsEnabled is true in aibox-audio-test.
const seamsEnabled = true
