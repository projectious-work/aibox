//go:build twtest

// Package seam: the twtest build reads the replacement values from the
// environment of the test. The release build has none of this.
//
//	AIBOX_TEST_TMUX          tmux executable (a fake tmux)
//	AIBOX_TEST_PROC_ROOT     fake /proc
//	AIBOX_TEST_CGROUP_ROOT   fake /sys/fs/cgroup
//	AIBOX_TEST_MARKER_ROOT   replaces /usr/local/share/aibox
//	AIBOX_TEST_NOW           injected clock, unix seconds or RFC3339
package seam

import (
	"os"
	"strconv"
	"time"
)

func env(name, def string) string {
	if v := os.Getenv(name); v != "" {
		return v
	}
	return def
}

// TmuxBinary is the tmux executable of the helpers.
func TmuxBinary() string { return env("AIBOX_TEST_TMUX", "/usr/bin/tmux") }

// ProcRoot is the procfs root read by aibox-status.
func ProcRoot() string { return env("AIBOX_TEST_PROC_ROOT", "/proc") }

// CgroupRoot is the cgroup file system root read by aibox-status.
func CgroupRoot() string { return env("AIBOX_TEST_CGROUP_ROOT", "/sys/fs/cgroup") }

// MarkerRoot is the directory that holds the marker of the Feature.
func MarkerRoot() string { return env("AIBOX_TEST_MARKER_ROOT", "/usr/local/share/aibox") }

// Now is the clock.
func Now() time.Time {
	v := os.Getenv("AIBOX_TEST_NOW")
	if v == "" {
		return time.Now()
	}
	if n, err := strconv.ParseInt(v, 10, 64); err == nil {
		return time.Unix(n, 0)
	}
	if t, err := time.Parse(time.RFC3339, v); err == nil {
		return t
	}
	return time.Now()
}

// Enabled reports whether this is a twtest build.
func Enabled() bool { return true }
