//go:build !twtest

// Package seam holds the few values that a test may replace. In the release
// build (no tag twtest) every function returns the fixed production value and
// no environment variable is read (terminal-workspace TW-004, harness-state@v2
// D23).
package seam

import "os"

import "time"

// TmuxBinary is the tmux executable of the helpers.
func TmuxBinary() string { return "/usr/bin/tmux" }

// ProcRoot is the procfs root read by aibox-status.
func ProcRoot() string { return "/proc" }

// CgroupRoot is the cgroup file system root read by aibox-status.
func CgroupRoot() string { return "/sys/fs/cgroup" }

// MarkerRoot is the directory that holds the marker of the Feature.
func MarkerRoot() string { return "/usr/local/share/aibox" }

// PreviewRoot is the directory that holds the marker and the assets of the preview Feature.
func PreviewRoot() string { return "/usr/local/share/aibox" }

// PreviewAssetPath is the identity in the release build.
func PreviewAssetPath(path string) string { return path }

// AssetOwner is the user ID that must own the preview assets (root).
func AssetOwner() int { return 0 }

// Now is the clock.
func Now() time.Time { return time.Now() }

// Enabled reports whether this is a twtest build.
func Enabled() bool { return false }

// Trace records nothing in the release build.
func Trace(string, string, ...string) {}

// Executable is the installed path of a program that refresh observes.
func Executable(name string) string { return "/usr/local/bin/" + name }

// AssetPath is the identity in the release build.
func AssetPath(path string) string { return path }

// Self returns the path of the running executable (the path that hook and key
// bindings of a generation name for this helper); "" where it is unknown.
func Self() string {
	self, _ := os.Executable()
	return self
}
