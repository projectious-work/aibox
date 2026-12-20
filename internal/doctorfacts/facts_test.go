package doctorfacts

import (
	"os"
	"path/filepath"
	"testing"
)

// doctor@v1 testSeams inContainer: "create <root>/.dockerenv". Nothing else (not /run/.containerenv, not cgroup
// names) makes a container.
func TestInContainerIsTheDockerenvFileAlone(t *testing.T) {
	root := t.TempDir()
	if (&Facts{Root: root}).InContainer() {
		t.Fatal("an empty root is not a container")
	}
	if err := os.MkdirAll(filepath.Join(root, "run"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(root, "run", ".containerenv"), nil, 0o644); err != nil {
		t.Fatal(err)
	}
	if (&Facts{Root: root}).InContainer() {
		t.Fatal("/run/.containerenv is outside the contract of doctor@v1")
	}
	if err := os.WriteFile(filepath.Join(root, ".dockerenv"), nil, 0o644); err != nil {
		t.Fatal(err)
	}
	if !(&Facts{Root: root}).InContainer() {
		t.Fatal(".dockerenv present but not a container")
	}
}
