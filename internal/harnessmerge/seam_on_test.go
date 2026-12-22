//go:build trtest

package harnessmerge

import (
	"os"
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
