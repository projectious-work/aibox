//go:build trtest

package lifecycle

import (
	"os"
	"os/exec"
	"path/filepath"
	"testing"
)

// Both forms are applied in order; a file that is missing or malformed, a path
// that is not local and a failed write are errors, and end the executable with
// a non-zero status.
func TestSeamFile(t *testing.T) {
	const variable = "AIBOX_TEST_TR_SWAP_AFTER_READ"
	if root := os.Getenv("SEAM_CHILD_ROOT"); root != "" {
		mustApplySeam(variable, root)
		return
	}
	apply := func(t *testing.T, root, list string) error {
		name := filepath.Join(t.TempDir(), "changes.json")
		if err := os.WriteFile(name, []byte(list), 0o644); err != nil {
			t.Fatal(err)
		}
		t.Setenv(variable, name)
		return applySeam(variable, root)
	}
	root, outside := t.TempDir(), filepath.Join(t.TempDir(), "outside")
	if err := os.Mkdir(filepath.Join(root, "dir"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := apply(t, root, `[{"path":"a","content":"1"},{"path":"a","symlink":"`+outside+`"},{"path":"a","content":"2"},{"path":"dir","symlink":"a"}]`); err != nil {
		t.Fatal(err)
	}
	if data, err := os.ReadFile(filepath.Join(root, "dir")); err != nil || string(data) != "2" {
		t.Fatalf("%q %v", data, err)
	}
	if _, err := os.Lstat(outside); err == nil {
		t.Fatal("content was written through a link")
	}
	for _, list := range []string{``, `{}`, `null`, `[] []`, `[{"path":"a"}]`, `[{"path":"a","content":"","symlink":"b"}]`,
		`[{"path":"a","contents":""}]`, `[{"path":"../x","content":""}]`, `[{"path":"/x","content":""}]`,
		`[{"path":"none/x","content":""}]`, `[{"path":"none/x","symlink":"a"}]`} {
		if apply(t, root, list) == nil {
			t.Errorf("accepted %q", list)
		}
	}
	child := exec.Command(os.Args[0], "-test.run=^TestSeamFile$")
	child.Env = append(os.Environ(), "SEAM_CHILD_ROOT="+root, variable+"="+filepath.Join(root, "absent"))
	out, err := child.CombinedOutput()
	if child.ProcessState.ExitCode() != seamExit || len(out) == 0 {
		t.Fatalf("status %v, output %q", err, out)
	}
}
