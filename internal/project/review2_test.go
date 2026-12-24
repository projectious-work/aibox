package project

import (
	"os"
	"path/filepath"
	"testing"
)

// A folder of synthetic.conf is a link into the data volume: the path without
// the prefix of the volume is another one, or none.
func TestCanonicalRootKeepsAPathWithoutATwin(t *testing.T) {
	top, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	host, volume := Host, dataVolume
	t.Cleanup(func() { Host, dataVolume = host, volume })
	Host.MacOS, dataVolume = true, filepath.Join(top, "data")
	root := filepath.Join(dataVolume, "no-such-folder-of-the-system-volume", "proj")
	if err := os.MkdirAll(root, 0o755); err != nil {
		t.Fatal(err)
	}
	if got, err := CanonicalRoot(root); err != nil || got != root {
		t.Fatal(got, err)
	}
}
