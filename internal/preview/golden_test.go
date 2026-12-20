package preview

import (
	"encoding/hex"
	"encoding/json"
	"os"
	"reflect"
	"strings"
	"testing"
)

const specRoot = "../../docs/specs/workspace-preview/v3/"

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

// normalize round-trips a value through JSON so that it compares with a decoded golden.
func normalize(t *testing.T, v any) any {
	t.Helper()
	b, err := json.Marshal(v)
	if err != nil {
		t.Fatal(err)
	}
	var out any
	if err := json.Unmarshal(b, &out); err != nil {
		t.Fatal(err)
	}
	return out
}

func TestContractDataEqualsTheSpecification(t *testing.T) {
	var spec map[string]json.RawMessage
	readJSON(t, "interfaces.json", &spec)
	var mine map[string]json.RawMessage
	if err := json.Unmarshal(contractJSON, &mine); err != nil {
		t.Fatal(err)
	}
	for k, v := range mine {
		var a, b any
		_ = json.Unmarshal(v, &a)
		_ = json.Unmarshal(spec[k], &b)
		if k == "sandbox" { // the two prose notes that name a test seam are not embedded (scripts/gen-preview-data.py)
			network := b.(map[string]any)["network"].(map[string]any)
			delete(network, "noSocketForAibox")
			delete(network, "unavailable")
		}
		if !reflect.DeepEqual(a, b) {
			t.Errorf("data/contract.json member %s differs from interfaces.json; run scripts/gen-preview-data.py", k)
		}
	}
}

func TestFormatsEqualTheGolden(t *testing.T) {
	var golden []map[string]any
	readJSON(t, "fixtures/matrix/formats.golden.json", &golden)
	var got []map[string]any
	for _, f := range Load().Formats {
		var chain []string
		for _, s := range f.Chain {
			if s.Tool != "" {
				chain = append(chain, s.Tool)
			} else {
				chain = append(chain, s.Builtin)
			}
		}
		exts := f.Extensions
		if exts == nil {
			exts = []string{}
		}
		got = append(got, map[string]any{"id": f.ID, "previewer": f.Previewer, "extensions": exts, "chain": chain})
	}
	if !reflect.DeepEqual(normalize(t, got), normalize(t, golden)) {
		t.Fatal("formats differ from fixtures/matrix/formats.golden.json")
	}
}

func TestClassificationEqualsTheGolden(t *testing.T) {
	var in struct {
		Cases []struct{ ID, Path, HeadHex, Kind string } `json:"cases"`
	}
	readJSON(t, "fixtures/matrix/classification.json", &in)
	var golden map[string]any
	readJSON(t, "fixtures/matrix/classification.golden.json", &golden)
	for _, c := range in.Cases {
		head, _ := hex.DecodeString(c.HeadHex)
		got := normalize(t, Load().Classify(c.Path, head, c.Kind))
		if !reflect.DeepEqual(got, golden[c.ID]) {
			t.Errorf("%s: %v want %v", c.ID, got, golden[c.ID])
		}
	}
}

func TestRenderPlansEqualTheGolden(t *testing.T) {
	var in struct {
		Cases []struct {
			Case
			ID string `json:"id"`
		} `json:"cases"`
	}
	readJSON(t, "fixtures/matrix/render-cases.json", &in)
	var golden map[string]any
	readJSON(t, "fixtures/matrix/render-cases.golden.json", &golden)
	if len(in.Cases) == 0 {
		t.Fatal("no cases")
	}
	for _, c := range in.Cases {
		got := normalize(t, Load().PlanRender(c.Case))
		if !reflect.DeepEqual(got, golden[c.ID]) {
			t.Errorf("%s:\n got %v\nwant %v", c.ID, got, golden[c.ID])
		}
	}
}

func TestSanitizerEqualsTheGolden(t *testing.T) {
	var in struct {
		Cases []struct{ ID, InputHex, Class string } `json:"cases"`
	}
	readJSON(t, "fixtures/sanitizer/cases.json", &in)
	var golden map[string]string
	readJSON(t, "fixtures/sanitizer/cases.golden.json", &golden)
	for _, c := range in.Cases {
		b, _ := hex.DecodeString(c.InputHex)
		if got := Sanitize(b, c.Class); got != golden[c.ID] {
			t.Errorf("%s: %q want %q", c.ID, got, golden[c.ID])
		}
	}
}

func TestBoundsEqualTheGolden(t *testing.T) {
	var in struct {
		Cases []struct {
			ID                 string
			Gen                struct{ Lines, Cols int }
			MaxLines, MaxBytes int
		} `json:"cases"`
	}
	readJSON(t, "fixtures/matrix/bounds-cases.json", &in)
	var golden map[string]map[string]any
	readJSON(t, "fixtures/matrix/bounds-cases.golden.json", &golden)
	for _, c := range in.Cases {
		lines := make([]string, c.Gen.Lines)
		for i := range lines {
			lines[i] = strings.Repeat("x", c.Gen.Cols)
		}
		text, trunc := CapText(strings.Join(lines, "\n"), c.MaxLines, c.MaxBytes, 1000)
		got := map[string]any{"lines": float64(len(strings.Split(text, "\n"))), "bytes": float64(len(text)), "truncated": trunc}
		if !reflect.DeepEqual(got, golden[c.ID]) {
			t.Errorf("%s: %v want %v", c.ID, got, golden[c.ID])
		}
	}
}

func TestImagePixelsFromHeaders(t *testing.T) {
	png := append([]byte("\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"), 0, 0, 0x27, 0x10, 0, 0, 0x27, 0x10)
	if got, ok := imagePixels(png, "png"); !ok || got != 100000000 {
		t.Fatalf("png %d", got)
	}
	gif := []byte("GIF89a\x10\x00\x20\x00")
	if got, ok := imagePixels(gif, "gif"); !ok || got != 512 {
		t.Fatalf("gif %d", got)
	}
	if _, ok := imagePixels([]byte("x"), "png"); ok {
		t.Fatal("short header")
	}
}
