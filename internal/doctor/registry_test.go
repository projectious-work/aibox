package doctor

import (
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
)

func readJSON(t *testing.T, path string) any {
	t.Helper()
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	var v any
	if err := json.Unmarshal(raw, &v); err != nil {
		t.Fatal(err)
	}
	return v
}

func TestRegistryMatchesGolden(t *testing.T) {
	var got []any
	for _, r := range Registry() {
		reasons := map[string]any{}
		for _, x := range r.Reasons {
			reasons[x.Name] = map[string]any{"status": x.Status, "message": x.Message}
		}
		var exit any
		if r.Exit != 0 {
			exit = float64(r.Exit)
		}
		scopes := []any{}
		for _, s := range r.Scopes {
			scopes = append(scopes, s)
		}
		got = append(got, map[string]any{"code": r.Code, "severity": r.Severity, "scopes": scopes, "needs": r.Needs, "exit": exit,
			"guide": r.Guide, "reasons": reasons, "remediation": r.Remediation})
	}
	want := readJSON(t, filepath.Join(fixtures, "registry.golden.json"))
	if !reflect.DeepEqual(any(got), want) {
		t.Fatal("the registry differs from fixtures/registry.golden.json")
	}
	if len(got) != 45 {
		t.Fatalf("%d codes", len(got))
	}
}

func TestRemediationMatchesGolden(t *testing.T) {
	want := readJSON(t, filepath.Join(fixtures, "remediation.golden.json")).(map[string]any)
	for _, code := range Codes() {
		if want[code] != Remediation(code) {
			t.Errorf("%s: %q", code, Remediation(code))
		}
		if !strings.HasSuffix(Remediation(code), " for the steps.") {
			t.Errorf("%s: no guide", code)
		}
	}
}

func TestExitCasesMatchTheGolden(t *testing.T) {
	var cases struct {
		Cases []struct {
			ID       string
			Findings []struct{ Code, Status, Reason string }
			Complete bool
			Explicit bool
		}
	}
	raw, _ := os.ReadFile(filepath.Join(fixtures, "exit/cases.json"))
	if err := json.Unmarshal(raw, &cases); err != nil {
		t.Fatal(err)
	}
	golden := readJSON(t, filepath.Join(fixtures, "exit/cases.golden.json"))
	want := map[string]float64{}
	switch g := golden.(type) {
	case map[string]any:
		for k, v := range g {
			if f, ok := v.(float64); ok {
				want[k] = f
			}
			if m, ok := v.(map[string]any); ok {
				if f, ok := m["exit"].(float64); ok {
					want[k] = f
				}
			}
		}
	case []any:
		for _, e := range g {
			m := e.(map[string]any)
			want[m["id"].(string)] = m["exit"].(float64)
		}
	}
	if len(want) == 0 {
		t.Fatalf("golden shape not understood: %T", golden)
	}
	for _, c := range cases.Cases {
		var fs []Finding
		for _, f := range c.Findings {
			fs = append(fs, Finding{Code: f.Code, Severity: Severity(f.Code), Status: f.Status, Message: "[" + f.Reason + "] x"})
		}
		if got := ExitClass(fs, c.Complete, c.Explicit); float64(got) != want[c.ID] {
			t.Errorf("%s: exit %d, want %v", c.ID, got, want[c.ID])
		}
	}
}

func TestCustomizationSchemaCopyIsCurrent(t *testing.T) {
	want, _ := os.ReadFile("../../docs/specs/workspace-customization/v1/schemas/customization.schema.json")
	if string(want) != string(customizationSchemaText) {
		t.Fatal("internal/doctor/customization.schema.json differs from the specification")
	}
}

func TestCatalogCopyIsCurrent(t *testing.T) {
	spec := readJSON(t, "../../docs/specs/tool-catalog/v1/catalog/v1-05-features.json").(map[string]any)
	if spec["registry"] != catalog.Registry {
		t.Fatal("registry differs")
	}
	feats := spec["features"].([]any)
	if len(feats) != len(catalog.Features) {
		t.Fatalf("%d features, copy has %d", len(feats), len(catalog.Features))
	}
	for _, f := range feats {
		m := f.(map[string]any)
		got, _ := json.Marshal(catalog.Features[m["id"].(string)])
		want, _ := json.Marshal(m["options"])
		if string(got) != string(want) {
			t.Errorf("%v: options differ", m["id"])
		}
	}
}
