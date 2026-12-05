package harnessmerge

import (
	"encoding/json"
	"os"
	"path/filepath"
	"syscall"
	"testing"
)

func mcpSource(name, argument string) string {
	return `{"schemaVersion":"aibox.managed-entries/v1","owner":"aibox","mcpServers":[{"name":"` + name + `","command":"/usr/local/bin/notes-mcp","args":["` + argument + `"]}]}`
}

// M2: an existing zero-byte .json target is not a document and is refused, not rewritten.
func TestZeroByteJSONTargetIsRefused(t *testing.T) {
	root := t.TempDir()
	t.Setenv("HOME", filepath.Join(root, "home"))
	project := filepath.Join(root, "work")
	_ = os.MkdirAll(project, 0o755)
	target := filepath.Join(project, ".mcp.json")
	if err := os.WriteFile(target, nil, 0o644); err != nil {
		t.Fatal(err)
	}
	source := writeSource(t, root, oneServer)
	result, err := Run(Options{Project: project, Sources: []*Source{source}, Harnesses: []string{"claude"}, Kind: "mcp"})
	if err != nil {
		t.Fatal(err)
	}
	file := result.Files[0]
	if file.Action != "refused" || file.Reason == nil || *file.Reason != ReasonUnparseable {
		t.Fatalf("a zero-byte target must be refused as unparseable: %+v", file)
	}
	if data, _ := os.ReadFile(target); len(data) != 0 {
		t.Fatalf("the zero-byte file was rewritten: %q", data)
	}
	// An absent file is still created.
	_ = os.Remove(target)
	result, _ = Run(Options{Project: project, Sources: []*Source{source}, Harnesses: []string{"claude"}, Kind: "mcp"})
	if result.Files[0].Action != "created" {
		t.Fatalf("an absent target must be created: %+v", result.Files[0])
	}
}

// M5, HS-122: once the user adds a pi name that is equivalent under - and _, the owned entry is
// not updated any more; the name is a collision.
func TestPiEquivalentNameBlocksUpdateOfOwnedEntry(t *testing.T) {
	root := t.TempDir()
	t.Setenv("HOME", filepath.Join(root, "home"))
	project := filepath.Join(root, "work")
	_ = os.MkdirAll(project, 0o755)
	options := func(body string) Options {
		return Options{Project: project, Sources: []*Source{writeSource(t, root, body)}, Harnesses: []string{"pi"}, Kind: "mcp"}
	}
	if _, err := Run(options(mcpSource("a-b", "one"))); err != nil {
		t.Fatal(err)
	}
	target := filepath.Join(project, ".pi", "mcp.json")
	data, _ := os.ReadFile(target)
	var document map[string]any
	if err := json.Unmarshal(data, &document); err != nil {
		t.Fatal(err)
	}
	added := false
	for _, member := range document {
		if servers, ok := member.(map[string]any); ok {
			if _, ok := servers["a-b"]; ok {
				servers["a_b"] = map[string]any{"command": "/bin/user"}
				added = true
			}
		}
	}
	if !added {
		t.Fatalf("no server container in %s", data)
	}
	edited, _ := json.Marshal(document)
	_ = os.WriteFile(target, edited, 0o644)
	result, err := Run(options(mcpSource("a-b", "two")))
	if err != nil {
		t.Fatal(err)
	}
	entries := result.Files[0].Entries
	if len(entries) != 1 || entries[0].Action != ActionSkipped || entries[0].Reason == nil || *entries[0].Reason != SkipCollision {
		t.Fatalf("the owned entry must be a collision: %+v", result.Files[0])
	}
	if after, _ := os.ReadFile(target); string(after) != string(edited) {
		t.Fatalf("the file changed:\n%s\n%s", edited, after)
	}
}

// makeDirectories sets the mode of the directories it creates and leaves existing ones alone.
func TestMakeDirectoriesChmodsOnlyWhatItCreated(t *testing.T) {
	old := syscall.Umask(0o077)
	defer syscall.Umask(old)
	project := t.TempDir()
	existing := filepath.Join(project, "existing")
	if err := os.Mkdir(existing, 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.Chmod(existing, 0o700); err != nil {
		t.Fatal(err)
	}
	created := filepath.Join(existing, "new", "deeper")
	if err := makeDirectories(created, project); err != nil {
		t.Fatal(err)
	}
	for path, want := range map[string]os.FileMode{existing: 0o700, filepath.Join(existing, "new"): 0o755, created: 0o755} {
		if info, err := os.Stat(path); err != nil || info.Mode().Perm() != want {
			t.Fatalf("%s: mode %v, want %v (%v)", path, info, want, err)
		}
	}
	// A link in place of a missing directory is never followed by the chmod.
	outside := filepath.Join(t.TempDir(), "outside")
	if err := os.Mkdir(outside, 0o700); err != nil {
		t.Fatal(err)
	}
	link := filepath.Join(project, "link")
	if err := os.Symlink(outside, link); err != nil {
		t.Fatal(err)
	}
	if err := makeDirectories(filepath.Join(link, "x"), project); err != nil {
		t.Fatal(err)
	}
	if info, _ := os.Stat(outside); info.Mode().Perm() != 0o700 {
		t.Fatalf("the directory behind a link was chmodded: %v", info.Mode())
	}
}
