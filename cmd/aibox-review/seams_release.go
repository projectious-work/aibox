//go:build !rvtest

package main

import "io"

// The release binary has no test seam (RV-043, RV-123): no variable of the environment replaces a path, a terminal or the
// answer of the acknowledgement.

// seams holds the replacements of the test build; here none.
type seams struct{}

func (seams) root() string                 { return "" }
func (seams) answerFile() string           { return "" }
func (seams) skipTTYCheck() bool           { return false }
func (seams) tmuxSocket() string           { return "" }
func openAnswer(string) (io.Reader, error) { return nil, nil }

func newSeams(func(string) string) seams { return seams{} }

// seamsEnabled is false in the release binary.
const seamsEnabled = false
