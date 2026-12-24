package harnessmerge

import (
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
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
	root, err := os.OpenRoot(project)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = root.Close() }()
	created := filepath.Join(existing, "new", "deeper")
	if err := makeDirectories(root, "existing/new/deeper"); err != nil {
		t.Fatal(err)
	}
	for path, want := range map[string]os.FileMode{existing: 0o700, filepath.Join(existing, "new"): 0o755, created: 0o755} {
		if info, err := os.Stat(path); err != nil || info.Mode().Perm() != want {
			t.Fatalf("%s: mode %v, want %v (%v)", path, info, want, err)
		}
	}
	// A link that leaves the project is not followed (TR-060).
	outside := filepath.Join(t.TempDir(), "outside")
	if err := os.Mkdir(outside, 0o700); err != nil {
		t.Fatal(err)
	}
	link := filepath.Join(project, "link")
	if err := os.Symlink(outside, link); err != nil {
		t.Fatal(err)
	}
	if err := makeDirectories(root, "link/x"); err == nil {
		t.Fatal("a directory was made behind a link")
	}
	if entries, _ := os.ReadDir(outside); len(entries) != 0 {
		t.Fatalf("outside holds %v", entries)
	}
	if info, _ := os.Stat(outside); info.Mode().Perm() != 0o700 {
		t.Fatalf("the directory behind a link was chmodded: %v", info.Mode())
	}
}

// M11: the rows of a run with both kinds and no --harness follow the order of the unsupported-rows
// fixture, a real product run: first the mcp rows (claude, cursor, gemini, codex, continue, pi, then
// the unsupported identities), then the hooks rows (claude, codex, gemini, cursor, then the rest).
func TestRowOrderMatchesUnsupportedRowsFixture(t *testing.T) {
	data, err := os.ReadFile(filepath.Join(fixtures(t), "unsupported-rows.json"))
	if err != nil {
		t.Fatal(err)
	}
	var fixture struct {
		Files []struct{ Harness, Kind string } `json:"files"`
	}
	if err := json.Unmarshal(data, &fixture); err != nil {
		t.Fatal(err)
	}
	root := t.TempDir()
	t.Setenv("HOME", filepath.Join(root, "home"))
	project := filepath.Join(root, "work")
	_ = os.MkdirAll(project, 0o755)
	body := `{"schemaVersion":"aibox.managed-entries/v1","owner":"aibox","mcpServers":[{"name":"notes","command":"/usr/local/bin/notes-mcp","args":[]}],` +
		`"hooks":[{"name":"banner","event":"SessionStart","command":"echo ready"}]}`
	result, err := Run(Options{Project: project, Sources: []*Source{writeSource(t, root, body)}, Included: []string{"claude", "aider", "continue", "copilot", "opencode", "hermes", "tau", "vibe", "pi"}, Kind: "all"})
	if err != nil {
		t.Fatal(err)
	}
	var got, want []string
	for _, file := range result.Files {
		got = append(got, file.Harness+"/"+file.Kind)
	}
	for _, file := range fixture.Files {
		want = append(want, file.Harness+"/"+file.Kind)
	}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("row order differs\n got %v\nwant %v", got, want)
	}
}

// M5 (v2): names are processed in code-point order. When the new name sorts before the old one
// (a_b to a-b) the first run skips it as name_collision and removes the old name and the second run
// adds it; when the old name sorts first (a-b to a_b) one run completes the rename.
func TestPiRenameBehaviourFollowsCodePointOrder(t *testing.T) {
	servers := func(t *testing.T, project string) map[string]bool {
		data, err := os.ReadFile(filepath.Join(project, ".pi", "mcp.json"))
		if err != nil {
			t.Fatal(err)
		}
		var document map[string]any
		if err := json.Unmarshal(data, &document); err != nil {
			t.Fatal(err)
		}
		out := map[string]bool{}
		for _, member := range document {
			if group, ok := member.(map[string]any); ok {
				for name := range group {
					out[name] = true
				}
			}
		}
		return out
	}
	setup := func(t *testing.T, old string) (string, func(name string) *Result) {
		root := t.TempDir()
		t.Setenv("HOME", filepath.Join(root, "home"))
		project := filepath.Join(root, "work")
		_ = os.MkdirAll(project, 0o755)
		run := func(name string) *Result {
			result, err := Run(Options{Project: project, Sources: []*Source{writeSource(t, root, mcpSource(name, "x"))}, Harnesses: []string{"pi"}, Kind: "mcp"})
			if err != nil {
				t.Fatal(err)
			}
			return result
		}
		run(old)
		return project, run
	}
	t.Run("new name sorts before old", func(t *testing.T) {
		project, run := setup(t, "a_b")
		first := run("a-b")
		found := false
		for _, entry := range first.Files[0].Entries {
			if entry.Name == "a-b" && entry.Action == ActionSkipped && entry.Reason != nil && *entry.Reason == SkipCollision {
				found = true
			}
		}
		if !found {
			t.Fatalf("first run must skip a-b as name_collision: %+v", first.Files[0].Entries)
		}
		if got := servers(t, project); got["a_b"] || got["a-b"] {
			t.Fatalf("after the first run the old name is removed and the new one absent: %v", got)
		}
		run("a-b")
		if got := servers(t, project); !got["a-b"] || got["a_b"] {
			t.Fatalf("after the second run only the new name remains: %v", got)
		}
	})
	t.Run("old name sorts first", func(t *testing.T) {
		project, run := setup(t, "a-b")
		run("a_b")
		if got := servers(t, project); !got["a_b"] || got["a-b"] {
			t.Fatalf("one run must complete the rename: %v", got)
		}
	})
}
