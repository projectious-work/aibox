package theme

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"os"
	"path/filepath"
	"sort"
	"testing"
)

const specRoot = "../../docs/specs/workspace-theme/v1/"

func readJSON(t *testing.T, rel string, v any) {
	t.Helper()
	data, err := os.ReadFile(specRoot + rel)
	if err != nil {
		t.Fatal(err)
	}
	if err := json.Unmarshal(data, v); err != nil {
		t.Fatalf("%s: %v", rel, err)
	}
}

type renderInput struct {
	Theme       string            `json:"theme"`
	Mode        string            `json:"mode"`
	Variant     *string           `json:"variant"`
	Prompt      string            `json:"prompt"`
	Emphasis    string            `json:"emphasis"`
	Overrides   map[string]string `json:"overrides"`
	Signals     Signals           `json:"signals"`
	ThemeSwitch map[string]any    `json:"themeSwitch"`
	Choice      string            `json:"choice"`
	ThemeLayer  string            `json:"themeLayer"`
}

func (r renderInput) inputs(t *testing.T) Inputs {
	sw, err := MergeThemeSwitch(r.ThemeSwitch)
	if err != nil {
		t.Fatal(err)
	}
	return Inputs{Theme: r.Theme, Mode: r.Mode, Variant: r.Variant, Prompt: r.Prompt, Emphasis: r.Emphasis, Overrides: r.Overrides,
		Signals: r.Signals, ThemeSwitch: &sw, Choice: r.Choice, ThemeLayer: r.ThemeLayer}
}

func TestRenderEqualsTheGoldenFiles(t *testing.T) {
	all, _ := filepath.Glob(specRoot + "fixtures/render/r*-*")
	var dirs []string
	for _, d := range all {
		if info, err := os.Stat(d); err == nil && info.IsDir() {
			dirs = append(dirs, d)
		}
	}
	if len(dirs) != 10 {
		t.Fatalf("%d render cases", len(dirs))
	}
	for _, d := range dirs {
		d := d
		t.Run(filepath.Base(d), func(t *testing.T) {
			var in renderInput
			data, _ := os.ReadFile(filepath.Join(d, "input.json"))
			if err := json.Unmarshal(data, &in); err != nil {
				t.Fatal(err)
			}
			res, err := Render(in.inputs(t))
			if err != nil {
				t.Fatal(err)
			}
			if len(res.Files) != len(FilePaths) {
				t.Fatalf("%d files", len(res.Files))
			}
			for _, p := range FilePaths {
				want, err := os.ReadFile(filepath.Join(d, "files", p))
				if err != nil {
					t.Fatal(err)
				}
				if string(res.Files[p]) != string(want) {
					t.Errorf("%s differs\n--- got\n%s\n--- want\n%s", p, res.Files[p], want)
				}
			}
		})
	}
}

func TestRenderDigestsOfAll82Variants(t *testing.T) {
	var d struct {
		Rows []struct {
			ID       string            `json:"id"`
			Emphasis string            `json:"emphasis"`
			Sha      map[string]string `json:"sha256"`
			Error    *struct {
				Code string `json:"code"`
			} `json:"error"`
		} `json:"rows"`
	}
	readJSON(t, "fixtures/render/digests.json", &d)
	seen := map[string]bool{}
	italic := true
	for _, r := range d.Rows {
		res, err := Render(Inputs{Choice: r.ID, Emphasis: r.Emphasis, Signals: Signals{Italic: &italic}})
		if r.Error != nil {
			if te, ok := err.(*Error); !ok || te.Code != r.Error.Code {
				t.Errorf("%s/%s: want %s, got %v", r.ID, r.Emphasis, r.Error.Code, err)
			}
			seen[r.ID] = true
			continue
		}
		if err != nil {
			t.Errorf("%s/%s: %v", r.ID, r.Emphasis, err)
			continue
		}
		seen[r.ID] = true
		for p, want := range r.Sha {
			sum := sha256.Sum256(res.Files[p])
			if got := hex.EncodeToString(sum[:]); got != want {
				t.Errorf("%s/%s %s: %s != %s", r.ID, r.Emphasis, p, got, want)
			}
		}
	}
	if len(seen) != 82 {
		t.Errorf("%d variants covered", len(seen))
	}
}

func TestInvalidInputsAreRefused(t *testing.T) {
	var cases []struct {
		Input renderInput `json:"input"`
		Error struct {
			Code string `json:"code"`
		} `json:"error"`
	}
	readJSON(t, "fixtures/render/invalid-inputs.json", &cases)
	for i, c := range cases {
		_, err := Render(c.Input.inputs(t))
		te, ok := err.(*Error)
		if !ok || te.Code != c.Error.Code {
			t.Errorf("case %d: %v", i, err)
		}
	}
}

var _ = sort.Strings
