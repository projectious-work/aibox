//go:build thtest

package main

import (
	"os"
	"path/filepath"
)

// The thtest build reads two replacements from the environment of the test:
//
//	AIBOX_TEST_TW_MARKER_ROOT  DIR replacing /usr/local/share/aibox (the root of both Features, as twtest: workspace-theme@v1 testSeams)
//	AIBOX_TEST_TH_BIN_DIR      DIR holding the aibox and tmux binaries that aibox-theme runs
func markerRoot() string {
	if v := os.Getenv("AIBOX_TEST_TW_MARKER_ROOT"); v != "" {
		return v
	}
	return "/usr/local/share/aibox"
}

func binary(name string) string {
	if dir := os.Getenv("AIBOX_TEST_TH_BIN_DIR"); dir != "" {
		return filepath.Join(dir, name)
	}
	if name == "tmux" {
		return "/usr/bin/tmux"
	}
	return "/usr/local/bin/" + name
}
