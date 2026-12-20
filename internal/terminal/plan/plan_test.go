package plan

import (
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"testing"
)

func specFile(t *testing.T, rel string) []byte {
	t.Helper()
	dir, _ := os.Getwd()
	for {
		p := filepath.Join(dir, "docs/specs/terminal-workspace/v3", rel)
		if data, err := os.ReadFile(p); err == nil {
			return data
		}
		parent := filepath.Dir(dir)
		if parent == dir {
			t.Fatalf("spec file %s not found", rel)
		}
		dir = parent
	}
}

// TestPlansEqualTheGolden compares every case of fixtures/plan/cases.json
// (TW-030 to TW-037) by decoded JSON value.
func TestPlansEqualTheGolden(t *testing.T) {
	var cases []struct {
		ID          string         `json:"id"`
		Definition  map[string]any `json:"definition"`
		ProjectRoot string         `json:"projectRoot"`
		Args        struct {
			Layout string `json:"layout"`
		} `json:"args"`
		Expected json.RawMessage `json:"expected"`
	}
	if err := json.Unmarshal(specFile(t, "fixtures/plan/cases.json"), &cases); err != nil {
		t.Fatal(err)
	}
	if len(cases) < 20 {
		t.Fatalf("only %d cases", len(cases))
	}
	for _, c := range cases {
		t.Run(c.ID, func(t *testing.T) {
			got, err := Build(c.Definition, c.ProjectRoot, c.Args.Layout)
			if err != nil {
				t.Fatal(err)
			}
			data, err := Marshal(got)
			if err != nil {
				t.Fatal(err)
			}
			var gotV, wantV any
			if err := json.Unmarshal(data, &gotV); err != nil {
				t.Fatal(err)
			}
			if err := json.Unmarshal(c.Expected, &wantV); err != nil {
				t.Fatal(err)
			}
			if !reflect.DeepEqual(gotV, wantV) {
				g, _ := json.MarshalIndent(gotV, "", " ")
				w, _ := json.MarshalIndent(wantV, "", " ")
				t.Errorf("plan differs\ngot:\n%s\nwant:\n%s", g, w)
			}
			if _, err := Parse(data); err != nil {
				t.Errorf("own plan does not parse: %v", err)
			}
		})
	}
}

func TestUnknownLayoutIsRefused(t *testing.T) {
	if _, err := Build(Definition{}, "/p", "grid"); err == nil {
		t.Fatal("unknown layout accepted")
	}
}

func TestSessionNameSanitizing(t *testing.T) {
	for in, want := range map[string]string{"my.project:x y": "my-project-xy", "--a--b--": "a-b", "ä": "", "a_b": "a_b"} {
		if got := SanitizeSession(in); got != want {
			t.Errorf("%q: got %q want %q", in, got, want)
		}
	}
	if SessionName(Definition{"name": "  "}, "/") != "aibox" {
		t.Error("fallback is aibox")
	}
}
