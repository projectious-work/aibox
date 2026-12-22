//go:build trtest

package harnessmerge

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
)

// beforeWrite applies the file of AIBOX_TEST_TR_BEFORE_WRITE after the read and
// before the rename (testSeams). It exists in builds with the tag trtest only.
func beforeWrite(project string) {
	mustApplySeam("AIBOX_TEST_TR_BEFORE_WRITE", project)
}

// RefusedSeam refuses no variable in a build with the tag trtest.
func RefusedSeam([]string) string { return "" }

// seamChange is one entry of a seam file: {"path","content"} writes a file,
// {"path","symlink"} replaces whatever is at the path with a link. The entries
// are applied in order; paths are relative to the project root.
type seamChange struct {
	Path    string  `json:"path"`
	Content *string `json:"content"`
	Symlink *string `json:"symlink"`
}

// applySeam applies the file that the variable names. An unset variable does
// nothing; every failure is returned, so that a test cannot pass although its
// change never took place.
func applySeam(variable, root string) error {
	name, set := os.LookupEnv(variable)
	if !set {
		return nil
	}
	data, err := os.ReadFile(name)
	if err != nil {
		return err
	}
	var changes []seamChange
	decoder := json.NewDecoder(bytes.NewReader(data))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&changes); err != nil {
		return err
	}
	if _, err := decoder.Token(); err != io.EOF || changes == nil {
		return errors.New("the file is not one JSON array")
	}
	for _, change := range changes {
		if !filepath.IsLocal(change.Path) || filepath.Clean(change.Path) == "." {
			return fmt.Errorf("the path %q is not below the project root", change.Path)
		}
		if (change.Content == nil) == (change.Symlink == nil) {
			return fmt.Errorf("the entry of %q needs exactly one of content and symlink", change.Path)
		}
		path := filepath.Join(root, change.Path)
		if change.Symlink != nil {
			if err := os.RemoveAll(path); err != nil {
				return err
			}
			if err := os.Symlink(*change.Symlink, path); err != nil {
				return err
			}
			continue
		}
		// a link at the path is replaced, not written through
		if info, err := os.Lstat(path); err == nil && info.Mode()&os.ModeSymlink != 0 {
			if err := os.Remove(path); err != nil {
				return err
			}
		}
		if err := os.WriteFile(path, []byte(*change.Content), 0o644); err != nil {
			return err
		}
	}
	return nil
}

// mustApplySeam ends the test executable where the seam cannot be applied.
func mustApplySeam(variable, root string) {
	if err := applySeam(variable, root); err != nil {
		fmt.Fprintf(os.Stderr, "%s: %v\n", variable, err)
		os.Exit(seamExit)
	}
}

// seamExit is the status of a test executable whose seam failed.
const seamExit = 70
