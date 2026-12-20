//go:build sbtest

// Package seam: the sbtest build reads the replacement values from the environment of the test. The release build
// has none of this.
//
//	AIBOX_TEST_SB_MARKER_ROOT  DIR replacing /usr/local/share/aibox (sidebar/feature.json, terminal/feature.json and
//	                           <featureVersion>/sidebar/ below it)
//	AIBOX_TEST_SB_NOW          the clock, Unix seconds
//	AIBOX_TEST_SB_TMUX         the tmux executable
//	AIBOX_TEST_SB_TRACE        FILE: one JSON object per line for every tmux call ({"kind":"tmux","command":C,"argv":[...]})
//	                           and every open of a record or of the definition ({"kind":"open","path":P})
//	AIBOX_TEST_SB_PROC_ROOT    a root with proc/ for the resource journeys
package seam

import (
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"time"
)

// MarkerRoot is the directory that holds sidebar/feature.json and terminal/feature.json.
func MarkerRoot() string {
	if v := os.Getenv("AIBOX_TEST_SB_MARKER_ROOT"); v != "" {
		return v
	}
	return "/usr/local/share/aibox"
}

// Now is the clock.
func Now() time.Time {
	if v := os.Getenv("AIBOX_TEST_SB_NOW"); v != "" {
		if n, err := strconv.ParseInt(v, 10, 64); err == nil {
			return time.Unix(n, 0)
		}
	}
	return time.Now()
}

// TmuxBinary is the tmux executable.
func TmuxBinary() string {
	if v := os.Getenv("AIBOX_TEST_SB_TMUX"); v != "" {
		return v
	}
	if p, err := exec.LookPath("tmux"); err == nil {
		return p
	}
	return "/usr/bin/tmux"
}

// ProcRoot is the root with proc/ of the resource journeys.
func ProcRoot() string {
	if v := os.Getenv("AIBOX_TEST_SB_PROC_ROOT"); v != "" {
		return filepath.Join(v, "proc")
	}
	return "/proc"
}

// Enabled reports whether this is an sbtest build.
func Enabled() bool { return true }

// Trace appends one JSON object to AIBOX_TEST_SB_TRACE.
func Trace(kind string, fields map[string]any) {
	path := os.Getenv("AIBOX_TEST_SB_TRACE")
	if path == "" {
		return
	}
	obj := map[string]any{"kind": kind}
	for k, v := range fields {
		obj[k] = v
	}
	line, err := json.Marshal(obj)
	if err != nil {
		return
	}
	f, err := os.OpenFile(path, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o600)
	if err != nil {
		return
	}
	defer f.Close()
	_, _ = f.Write(append(line, '\n'))
}
