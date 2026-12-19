//go:build !thtest

package main

// markerRoot is the directory of the marker files of both Features (workspace-theme@v1 testSeams: none in the release binary).
func markerRoot() string { return "/usr/local/share/aibox" }

// binary is the executable that aibox-theme runs.
func binary(name string) string {
	if name == "tmux" {
		return "/usr/bin/tmux"
	}
	return "/usr/local/bin/" + name
}
