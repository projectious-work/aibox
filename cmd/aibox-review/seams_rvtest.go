//go:build rvtest

package main

import (
	"io"
	"os"
)

// The rvtest build (workspace-review@v3 RV-123, boundary.dash.testSeam) reads three replacements from the environment of
// the test; the release binary reads none of them:
//
//	AIBOX_TEST_RV_ROOT         DIR, prefixed to every absolute system path (/usr/local/bin, /usr/local/lib/aibox/review,
//	                           /usr/local/share/aibox/review, /etc) and placed in front of the toolSearchPath
//	AIBOX_TEST_RV_ANSWER_FILE  FILE whose first line is the answer to the acknowledgement of gh-dash; the terminal check is
//	                           skipped
type seams struct{ get func(string) string }

func newSeams(get func(string) string) seams { return seams{get: get} }

func (s seams) root() string       { return s.get("AIBOX_TEST_RV_ROOT") }
func (s seams) answerFile() string { return s.get("AIBOX_TEST_RV_ANSWER_FILE") }
func (s seams) skipTTYCheck() bool { return s.answerFile() != "" }
func (s seams) tmuxSocket() string { return "" }

func openAnswer(path string) (io.Reader, error) { return os.Open(path) }

// seamsEnabled is true in the test build.
const seamsEnabled = true
