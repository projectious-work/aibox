//go:build !sbtest

// Package seam holds the few values that a test may replace. In the release build (no tag sbtest) every function
// returns the fixed production value and no AIBOX_TEST_ name is read (harness-sidebar@v1 SB-111).
package seam

import (
	"os/exec"
	"time"
)

// MarkerRoot is the directory that holds sidebar/feature.json and terminal/feature.json.
func MarkerRoot() string { return "/usr/local/share/aibox" }

// Now is the clock.
func Now() time.Time { return time.Now() }

// TmuxBinary is the tmux executable.
func TmuxBinary() string {
	if p, err := exec.LookPath("tmux"); err == nil {
		return p
	}
	return "/usr/bin/tmux"
}

// ProcRoot is the root with proc/ of the resource journeys.
func ProcRoot() string { return "/proc" }

// Enabled reports whether this is an sbtest build.
func Enabled() bool { return false }

// Trace records nothing in the release build.
func Trace(kind string, fields map[string]any) {}
