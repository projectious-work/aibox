package harnessmerge

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func writeSource(t *testing.T, dir, body string) *Source {
	t.Helper()
	file := filepath.Join(dir, "source.json")
	if err := os.WriteFile(file, []byte(body), 0o644); err != nil {
		t.Fatal(err)
	}
	data, _ := os.ReadFile(file)
	source, err := ParseSource(data)
	if err != nil {
		t.Fatal(err)
	}
	return source
}

const oneServer = `{"schemaVersion":"aibox.managed-entries/v1","owner":"aibox","mcpServers":[{"name":"notes","command":"/usr/local/bin/notes-mcp","args":[]}]}`

func TestPathCases(t *testing.T) {
	data, err := os.ReadFile(filepath.Join(fixtures(t), "path-cases.json"))
	if err != nil {
		t.Fatal(err)
	}
	var cases []struct {
		ID      string `json:"id"`
		Home    string
		Project string
		Links   []struct{ Path, To string }
		Files   []string
		Dirs    []string
		Target  string
		Refused *string
	}
	if err := json.Unmarshal(data, &cases); err != nil {
		t.Fatal(err)
	}
	for _, c := range cases {
		t.Run(c.ID, func(t *testing.T) {
			root, _ := filepath.EvalSymlinks(t.TempDir())
			for _, dir := range c.Dirs {
				if err := os.MkdirAll(filepath.Join(root, dir), 0o755); err != nil {
					t.Fatal(err)
				}
			}
			for _, file := range c.Files {
				_ = os.MkdirAll(filepath.Dir(filepath.Join(root, file)), 0o755)
				if err := os.WriteFile(filepath.Join(root, file), []byte("{}\n"), 0o644); err != nil {
					t.Fatal(err)
				}
			}
			for _, link := range c.Links {
				_ = os.MkdirAll(filepath.Dir(filepath.Join(root, link.Path)), 0o755)
				if err := os.Symlink(filepath.Join(root, link.To), filepath.Join(root, link.Path)); err != nil {
					t.Fatal(err)
				}
			}
			t.Setenv("HOME", filepath.Join(root, c.Home))
			harness := "claude"
			if strings.HasPrefix(c.Target, ".cursor") {
				harness = "cursor"
			}
			kind := "mcp"
			if strings.HasSuffix(c.Target, "settings.json") {
				kind = "hooks"
			}
			source := writeSource(t, root, oneServer)
			if kind == "hooks" {
				source = writeSource(t, root, `{"schemaVersion":"aibox.managed-entries/v1","owner":"aibox","hooks":[{"name":"a","event":"SessionStart","command":"true"}]}`)
			}
			result, err := Run(Options{Project: filepath.Join(root, c.Project), Sources: []*Source{source}, Harnesses: []string{harness}, Kind: kind})
			if err != nil {
				t.Fatal(err)
			}
			file := result.Files[0]
			if c.Refused == nil {
				if file.Action == "refused" {
					t.Fatalf("unexpected refusal %v", *file.Reason)
				}
				return
			}
			if file.Action != "refused" || *file.Reason != *c.Refused || !result.Refused {
				t.Fatalf("want refusal %s, got %+v", *c.Refused, file)
			}
			if kind == "hooks" {
				if _, err := os.Stat(filepath.Join(root, c.Home, ".claude")); err == nil {
					t.Fatal("a directory was created below the home")
				}
			}
		})
	}
}

func TestUnsetHomeRefuses(t *testing.T) {
	root := t.TempDir()
	t.Setenv("HOME", "")
	source := writeSource(t, root, oneServer)
	project := filepath.Join(root, "work")
	_ = os.Mkdir(project, 0o755)
	result, err := Run(Options{Project: project, Sources: []*Source{source}, Harnesses: []string{"claude"}, Kind: "mcp"})
	if err != nil || result.Files[0].Action != "refused" || *result.Files[0].Reason != ReasonPathEscape {
		t.Fatalf("an unset HOME must refuse: %+v %v", result, err)
	}
}

func TestDryRunWritesNothingAndMatches(t *testing.T) {
	root := t.TempDir()
	t.Setenv("HOME", filepath.Join(root, "home"))
	project := filepath.Join(root, "work")
	_ = os.MkdirAll(project, 0o755)
	source := writeSource(t, root, oneServer)
	dry, err := Run(Options{Project: project, Sources: []*Source{source}, Harnesses: []string{"pi", "continue"}, Kind: "mcp", DryRun: true})
	if err != nil {
		t.Fatal(err)
	}
	if entries, _ := os.ReadDir(project); len(entries) != 0 {
		t.Fatalf("dry run created %v", entries)
	}
	real, err := Run(Options{Project: project, Sources: []*Source{source}, Harnesses: []string{"pi", "continue"}, Kind: "mcp"})
	if err != nil {
		t.Fatal(err)
	}
	dry.DryRun = false
	a, _ := json.Marshal(dry)
	b, _ := json.Marshal(real)
	if string(a) != string(b) {
		t.Fatalf("dry run differs from the real run\n%s\n%s", a, b)
	}
	info, err := os.Stat(filepath.Join(project, ".pi"))
	if err != nil || info.Mode().Perm() != 0o755 {
		t.Fatalf("new directory mode: %v %v", info, err)
	}
	info, _ = os.Stat(filepath.Join(project, ".pi", "mcp.json"))
	if info.Mode().Perm() != 0o644 {
		t.Fatalf("new file mode %v", info.Mode())
	}
}

func TestSecondRunDoesNotTouchTheFile(t *testing.T) {
	root := t.TempDir()
	t.Setenv("HOME", filepath.Join(root, "home"))
	project := filepath.Join(root, "work")
	_ = os.MkdirAll(project, 0o755)
	source := writeSource(t, root, oneServer)
	options := Options{Project: project, Sources: []*Source{source}, Harnesses: []string{"claude"}, Kind: "mcp"}
	if _, err := Run(options); err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(project, ".mcp.json")
	before, _ := os.Stat(path)
	past := before.ModTime().Add(-3600e9)
	_ = os.Chtimes(path, past, past)
	second, _ := Run(options)
	after, _ := os.Stat(path)
	if second.Files[0].Action != "unchanged" || !after.ModTime().Equal(past) || !os.SameFile(before, after) {
		t.Fatalf("a second run rewrote the file: %+v", second.Files[0])
	}
}

func TestSourceValidation(t *testing.T) {
	bad := []string{
		`{}`, `[]`, `{"schemaVersion":"x","owner":"aibox","mcpServers":[]}`,
		`{"schemaVersion":"aibox.managed-entries/v1","owner":"Aibox","mcpServers":[]}`,
		`{"schemaVersion":"aibox.managed-entries/v1","owner":"aibox"}`,
		`{"schemaVersion":"aibox.managed-entries/v1","owner":"aibox","mcpServers":[{"name":"a","command":"c","env":{"TOKEN":"x"}}]}`,
		`{"schemaVersion":"aibox.managed-entries/v1","owner":"aibox","mcpServers":[{"name":"a","command":"c\nd"}]}`,
		`{"schemaVersion":"aibox.managed-entries/v1","owner":"aibox","mcpServers":[{"name":"a","command":"c","envPassthrough":["lower"]}]}`,
		`{"schemaVersion":"aibox.managed-entries/v1","owner":"aibox","hooks":[{"name":"a","event":"E","command":"c","timeoutSeconds":0}]}`,
		`{"schemaVersion":"aibox.managed-entries/v1","owner":"aibox","hooks":[{"name":"a","event":"E","command":"c","harnesses":["pi"]}]}`,
		`{"schemaVersion":"aibox.managed-entries/v1","owner":"aibox","mcpServers":[],"mcpServers":[]}`,
	}
	for _, text := range bad {
		if _, err := ParseSource([]byte(text)); err == nil {
			t.Errorf("accepted %s", text)
		}
	}
	if _, err := ParseSource([]byte(strings.Repeat(" ", MaxSourceBytes+1))); err == nil {
		t.Error("accepted an oversized source")
	}
}

func TestHashCoversEveryMember(t *testing.T) {
	entry := NewObject()
	entry.Set("command", "x")
	entry.Set("args", []Value{"a"})
	first := Digest(entry)
	entry.Set("extra", "y")
	if Digest(entry) == first {
		t.Fatal("a member added by the user must change the hash")
	}
	// canonical form: sorted keys, compact, no ASCII escaping
	value, _ := ParseStrict([]byte(`{"b":"é","a":[1,true,null]}`))
	var builder strings.Builder
	canonical(&builder, value)
	if builder.String() != `{"a":[1,true,null],"b":"é"}` {
		t.Fatalf("canonical form %s", builder.String())
	}
}

func TestStrictJSON(t *testing.T) {
	for _, bad := range []string{`{"a":1,"a":2}`, `{"a":1,}`, `// c` + "\n{}", `{"a":NaN}`, `{} {}`, `{"a":1} x`, "\ufeff{}"} {
		if _, err := ParseStrict([]byte(bad)); err == nil {
			t.Errorf("accepted %q", bad)
		}
	}
	if _, err := ParseStrict([]byte(strings.Repeat("[", 600) + strings.Repeat("]", 600))); err == nil {
		t.Error("accepted nesting beyond the limit")
	}
}
