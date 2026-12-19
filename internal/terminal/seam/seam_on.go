//go:build twtest

// Package seam: the twtest build reads the replacement values from the
// environment of the test. The release build has none of this.
//
//	AIBOX_TEST_TW_MARKER_ROOT   DIR replacing /usr/local/share/aibox
//	AIBOX_TEST_TW_PROC_ROOT     DIR with proc/ and sys/fs/cgroup/ (a fake /proc and cgroup tree)
//	AIBOX_TEST_TW_NOW           injected clock, epoch seconds (or RFC3339)
//	AIBOX_TEST_TW_FAIL_RELOAD   "1": the reload into the running server fails (aibox refresh)
//	AIBOX_TEST_TW_FAIL_RESTORE  "1": the restore of the previous generation fails too (aibox refresh)
//	AIBOX_TEST_TW_KILL_AFTER    STEP: SIGKILL after the step is confirmed (aibox refresh)
//	AIBOX_TEST_TW_TRACE         FILE: one JSON line per child process and network connection
//	AIBOX_TEST_TW_PREVIEW_MARKER_ROOT  DIR replacing /usr/local/share/aibox for preview/feature.json and its assets
//	AIBOX_TEST_TW_TMUX          tmux executable (default: tmux on PATH)
package seam

import (
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"time"
)

func env(name, def string) string {
	if v := os.Getenv(name); v != "" {
		return v
	}
	return def
}

// TmuxBinary is the tmux executable of the helpers.
func TmuxBinary() string {
	if v := os.Getenv("AIBOX_TEST_TW_TMUX"); v != "" {
		return v
	}
	if p, err := exec.LookPath("tmux"); err == nil {
		return p
	}
	return "/usr/bin/tmux"
}

// ProcRoot is the procfs root read by aibox-status.
func ProcRoot() string {
	if v := os.Getenv("AIBOX_TEST_TW_PROC_ROOT"); v != "" {
		return filepath.Join(v, "proc")
	}
	return "/proc"
}

// CgroupRoot is the cgroup file system root read by aibox-status.
func CgroupRoot() string {
	if v := os.Getenv("AIBOX_TEST_TW_PROC_ROOT"); v != "" {
		return filepath.Join(v, "sys", "fs", "cgroup")
	}
	return "/sys/fs/cgroup"
}

// MarkerRoot is the directory that holds the marker of the Feature.
func MarkerRoot() string { return env("AIBOX_TEST_TW_MARKER_ROOT", "/usr/local/share/aibox") }

// PreviewRoot is the directory that holds preview/feature.json (AIBOX_TEST_TW_PREVIEW_MARKER_ROOT).
func PreviewRoot() string { return env("AIBOX_TEST_TW_PREVIEW_MARKER_ROOT", "/usr/local/share/aibox") }

// PreviewAssetPath maps a path below /usr/local/share/aibox to the directory of AIBOX_TEST_TW_PREVIEW_MARKER_ROOT.
func PreviewAssetPath(path string) string {
	if root := os.Getenv("AIBOX_TEST_TW_PREVIEW_MARKER_ROOT"); root != "" && strings.HasPrefix(path, "/usr/local/share/aibox/") {
		return filepath.Join(root, strings.TrimPrefix(path, "/usr/local/share/aibox/"))
	}
	return path
}

// AssetOwner is the user ID that must own the preview assets: the running user in a twtest build, which cannot create root-owned files.
func AssetOwner() int { return os.Getuid() }

// Now is the clock.
func Now() time.Time {
	v := os.Getenv("AIBOX_TEST_TW_NOW")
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

// Trace appends one JSON line {"kind":..,"name":..} to the file named by AIBOX_TEST_TW_TRACE. The
// kind is "exec" (a child process) or "connect" (a network connection).
func Trace(kind, name string, args ...string) {
	path := os.Getenv("AIBOX_TEST_TW_TRACE")
	if path == "" {
		return
	}
	line, err := json.Marshal(map[string]any{"kind": kind, "name": name, "args": args})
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

// Executable is the installed path of a program of the Feature or of an item that refresh observes
// (the release build: /usr/local/bin/<name>); a twtest build finds it on PATH first.
func Executable(name string) string {
	if p, err := exec.LookPath(name); err == nil {
		return p
	}
	return "/usr/local/bin/" + name
}

// AssetPath maps a path below /usr/local/share/aibox to the directory of AIBOX_TEST_TW_MARKER_ROOT.
func AssetPath(path string) string {
	if root := os.Getenv("AIBOX_TEST_TW_MARKER_ROOT"); root != "" && strings.HasPrefix(path, "/usr/local/share/aibox/") {
		return filepath.Join(root, strings.TrimPrefix(path, "/usr/local/share/aibox/"))
	}
	return path
}

// Self returns the path of the running executable (the path that hook and key
// bindings of a generation name for this helper); "" where it is unknown.
func Self() string {
	self, _ := os.Executable()
	return self
}
