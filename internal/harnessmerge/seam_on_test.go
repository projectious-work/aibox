//go:build trtest

package harnessmerge

import (
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

// TR-060, J-TR-15: a parent or the target replaced by a link during a run
// gives a refusal and leaves the outside directory unchanged.
func TestLinksPlacedDuringARun(t *testing.T) {
	for name, change := range map[string]string{
		"parent": `[{"path":".cursor","symlink":"OUT"}]`,
		"target": `[{"path":".cursor/mcp.json","symlink":"OUT/mcp.json"}]`,
		"none":   `[]`,
	} {
		t.Run(name, func(t *testing.T) {
			base := t.TempDir()
			project, outside, home := filepath.Join(base, "project"), filepath.Join(base, "outside"), filepath.Join(base, "home")
			for _, directory := range []string{filepath.Join(project, ".cursor"), outside, home} {
				if err := os.MkdirAll(directory, 0o755); err != nil {
					t.Fatal(err)
				}
			}
			t.Setenv("HOME", home)
			keep := filepath.Join(outside, "mcp.json")
			if err := os.WriteFile(keep, []byte("{}"), 0o644); err != nil {
				t.Fatal(err)
			}
			list := filepath.Join(base, "changes.json")
			if err := os.WriteFile(list, []byte(strings.ReplaceAll(change, "OUT", outside)), 0o644); err != nil {
				t.Fatal(err)
			}
			t.Setenv("AIBOX_TEST_TR_BEFORE_WRITE", list)
			source, err := ParseSource([]byte(`{"schemaVersion":"aibox.managed-entries/v1","owner":"test","mcpServers":[{"name":"a","command":"true"}]}`))
			if err != nil {
				t.Fatal(err)
			}
			result, err := Run(Options{Project: project, Sources: []*Source{source}, Harnesses: []string{"cursor"}, Kind: "mcp"})
			if err != nil {
				t.Fatal(err)
			}
			if result.Refused != (name != "none") {
				t.Errorf("refused %v: %+v", result.Refused, result.Files)
			}
			if data, _ := os.ReadFile(keep); string(data) != "{}" {
				t.Errorf("outside changed: %s", data)
			}
			if entries, _ := os.ReadDir(outside); len(entries) != 1 {
				t.Errorf("outside holds %v", entries)
			}
		})
	}
}

// Both forms are applied in order; a file that is missing or malformed, a path
// that is not local and a failed write are errors, and end the executable with
// a non-zero status.
func TestSeamFile(t *testing.T) {
	const variable = "AIBOX_TEST_TR_BEFORE_WRITE"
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
