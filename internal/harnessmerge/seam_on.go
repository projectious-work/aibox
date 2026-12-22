//go:build trtest

package harnessmerge

import (
	"encoding/json"
	"os"
	"path/filepath"
)

// beforeWrite applies the changes of the file that AIBOX_TEST_TR_BEFORE_WRITE
// names (testSeams), after the read and before the rename: a JSON array of
// {"path", "symlink"} or {"path", "content"}, paths relative to the project.
// It exists in builds with the tag trtest only.
func beforeWrite(project string) {
	name := os.Getenv("AIBOX_TEST_TR_BEFORE_WRITE")
	if name == "" {
		return
	}
	data, err := os.ReadFile(name)
	if err != nil {
		return
	}
	var changes []struct{ Path, Content, Symlink string }
	if json.Unmarshal(data, &changes) != nil {
		return
	}
	for _, change := range changes {
		if !filepath.IsLocal(change.Path) {
			continue
		}
		path := filepath.Join(project, change.Path)
		if change.Symlink == "" {
			_ = os.WriteFile(path, []byte(change.Content), 0o644)
			continue
		}
		_ = os.RemoveAll(path)
		_ = os.Symlink(change.Symlink, path)
	}
}

// RefusedSeam refuses no variable in a build with the tag trtest.
func RefusedSeam([]string) string { return "" }
