package harnessmerge

import (
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"runtime"
	"testing"
)

func fixtures(t *testing.T) string {
	t.Helper()
	_, file, _, _ := runtime.Caller(0)
	return filepath.Join(filepath.Dir(file), "..", "..", "docs", "specs", "harness-state", "v2", "fixtures", "merge")
}

type mergeCase struct {
	ID      string          `json:"id"`
	Harness string          `json:"harness"`
	Kind    string          `json:"kind"`
	Source  string          `json:"source"`
	Before  json.RawMessage `json:"before"`
	After   json.RawMessage `json:"after"`
	Deleted []string        `json:"deleted"`
	Refused string          `json:"refused"`
	Results []struct {
		Name   string  `json:"name"`
		Action string  `json:"action"`
		Reason *string `json:"reason"`
	} `json:"results"`
}

func paths(t *testing.T, raw json.RawMessage) []string {
	t.Helper()
	if len(raw) == 0 || string(raw) == "null" {
		return nil
	}
	var one string
	if json.Unmarshal(raw, &one) == nil {
		return []string{one}
	}
	var many []string
	if err := json.Unmarshal(raw, &many); err != nil {
		t.Fatal(err)
	}
	return many
}

func sourceOf(t *testing.T, dir, name string) *Source {
	t.Helper()
	data, err := os.ReadFile(filepath.Join(dir, name))
	if err != nil {
		t.Fatal(err)
	}
	source, err := ParseSource(data)
	if err != nil {
		t.Fatal(err)
	}
	return source
}

// place copies the before files of a case into the native location of its
// harness below the project.
func place(t *testing.T, project string, c mergeCase, files []string) {
	t.Helper()
	found, _ := target(c.Harness, c.Kind)
	for _, file := range files {
		data, err := os.ReadFile(filepath.Join(fixtures(t), file))
		if err != nil {
			t.Fatal(err)
		}
		destination := filepath.Join(project, found.File)
		if found.Format == "perfile" {
			destination = filepath.Join(project, ".continue", "mcpServers", filepath.Base(file))
		}
		if err := os.MkdirAll(filepath.Dir(destination), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(destination, data, 0o644); err != nil {
			t.Fatal(err)
		}
	}
}

func TestMergeGoldens(t *testing.T) {
	dir := fixtures(t)
	data, err := os.ReadFile(filepath.Join(dir, "cases.json"))
	if err != nil {
		t.Fatal(err)
	}
	var cases []mergeCase
	if err := json.Unmarshal(data, &cases); err != nil {
		t.Fatal(err)
	}
	for _, c := range cases {
		t.Run(c.ID, func(t *testing.T) {
			home := t.TempDir()
			t.Setenv("HOME", home)
			project := filepath.Join(t.TempDir(), "work")
			if err := os.Mkdir(project, 0o755); err != nil {
				t.Fatal(err)
			}
			place(t, project, c, paths(t, c.Before))
			found, _ := target(c.Harness, c.Kind)
			before := map[string][]byte{}
			snapshot := func() map[string][]byte {
				out := map[string][]byte{}
				_ = filepath.Walk(project, func(path string, info os.FileInfo, err error) error {
					if err == nil && info.Mode().IsRegular() {
						content, _ := os.ReadFile(path)
						rel, _ := filepath.Rel(project, path)
						out[rel] = content
					}
					return nil
				})
				return out
			}
			before = snapshot()
			result, err := Run(Options{Project: project, Sources: []*Source{sourceOf(t, dir, c.Source)},
				Harnesses: []string{c.Harness}, Kind: c.Kind})
			if err != nil {
				t.Fatal(err)
			}
			if len(result.Files) != 1 {
				t.Fatalf("files: %d", len(result.Files))
			}
			file := result.Files[0]
			if c.Refused != "" {
				if file.Action != "refused" || file.Reason == nil || *file.Reason != c.Refused || !result.Refused {
					t.Fatalf("expected refusal %s, got %+v", c.Refused, file)
				}
				if !reflect.DeepEqual(before, snapshot()) {
					t.Fatalf("a refused file changed")
				}
				return
			}
			var got, want []EntryOutput
			got = file.Entries
			for _, r := range c.Results {
				want = append(want, EntryOutput{Name: r.Name, Action: r.Action, Reason: r.Reason})
			}
			if !reflect.DeepEqual(got, want) {
				t.Fatalf("entries differ\n got %+v\nwant %+v (%+v)", got, want, file)
			}
			after := snapshot()
			afterFiles := paths(t, c.After)
			if len(afterFiles) == 0 {
				if !reflect.DeepEqual(after, before) && len(c.Deleted) == 0 {
					t.Fatalf("a no-write case changed the project: %v", after)
				}
			}
			for _, expected := range afterFiles {
				content, err := os.ReadFile(filepath.Join(dir, expected))
				if err != nil {
					t.Fatal(err)
				}
				name := found.File
				if found.Format == "perfile" {
					name = filepath.Join(".continue", "mcpServers", filepath.Base(expected))
				}
				if string(after[name]) != string(content) {
					t.Fatalf("%s differs:\n%s\nwant:\n%s", name, after[name], content)
				}
			}
			for _, stem := range c.Deleted {
				if _, still := after[filepath.Join(".continue", "mcpServers", stem+".json")]; still {
					t.Fatalf("%s was not deleted", stem)
				}
			}
			// a second run is a no-op
			second, err := Run(Options{Project: project, Sources: []*Source{sourceOf(t, dir, c.Source)},
				Harnesses: []string{c.Harness}, Kind: c.Kind})
			if err != nil {
				t.Fatal(err)
			}
			if second.Files[0].Action != "unchanged" {
				t.Fatalf("second run action %s", second.Files[0].Action)
			}
		})
	}
}
