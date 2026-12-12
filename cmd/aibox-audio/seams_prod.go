//go:build !audiotest

package main

// seams holds the replacements of aibox-audio-test. The shipped aibox-audio
// has none: every --test-* flag is an unknown option and no AIBOX_AUDIO_*
// variable is read (AU-064).
type seams struct{}

func (s *seams) option(name string, next func() (string, bool)) (bool, error) { return false, nil }

func (s *seams) apply(env []string) (root, platform string) { return "", "" }

// seamsEnabled is false in the shipped binary.
const seamsEnabled = false
