package review_test

import (
	"encoding/json"
	"os"
	"path/filepath"
	"testing"

	"github.com/projectious-work/aibox/internal/review"
	"github.com/projectious-work/aibox/internal/review/reviewtest"
)

func validRecord() map[string]any {
	return map[string]any{"schemaVersion": "aibox.theme-selection/v1", "id": "gruvbox-dark", "family": "gruvbox", "mode": "dark", "effectiveMode": "dark",
		"modeSource": "configured", "variant": nil, "variantApplied": false, "from": "settings", "prompt": "default", "promptFontClass": "ascii",
		"emphasis": "standard", "emphasisRaised": false, "emphasisOverrides": map[string]any{}, "signals": map[string]any{"colorfgbg": nil, "noColor": false, "italic": nil}}
}

// The hand-written check of ParseSelection agrees with the frozen schema of workspace-theme@v1 on a valid record and on
// every single-member mutation.
func TestSelectionCheckAgreesWithTheFrozenSchema(t *testing.T) {
	schemaPath := filepath.Join(reviewtest.RepoRoot(), "docs", "specs", "workspace-theme", "v1", "schemas", "selection-record.schema.json")
	if _, err := os.Stat(schemaPath); err != nil {
		t.Fatal(err)
	}
	validate := func(doc map[string]any) bool { return reviewtest.ValidateSchemaFile(t, schemaPath, doc) == nil }
	mutations := map[string]func(m map[string]any){
		"valid":            func(m map[string]any) {},
		"extra member":     func(m map[string]any) { m["extra"] = 1 },
		"missing prompt":   func(m map[string]any) { delete(m, "prompt") },
		"family unknown":   func(m map[string]any) { m["family"] = "nope" },
		"id uppercase":     func(m map[string]any) { m["id"] = "Gruvbox" },
		"mode wrong":       func(m map[string]any) { m["mode"] = "sepia" },
		"effective auto":   func(m map[string]any) { m["effectiveMode"] = "auto" },
		"emphasis wrong":   func(m map[string]any) { m["emphasis"] = "loud" },
		"override role":    func(m map[string]any) { m["emphasisOverrides"] = map[string]any{"code_unknown": "bold"} },
		"override value":   func(m map[string]any) { m["emphasisOverrides"] = map[string]any{"diff_header": "huge"} },
		"override ok":      func(m map[string]any) { m["emphasisOverrides"] = map[string]any{"diff_header": "bold underline"} },
		"signals extra":    func(m map[string]any) { m["signals"].(map[string]any)["x"] = true },
		"colorfgbg ok":     func(m map[string]any) { m["signals"].(map[string]any)["colorfgbg"] = "15;0" },
		"colorfgbg bad":    func(m map[string]any) { m["signals"].(map[string]any)["colorfgbg"] = "x" },
		"noColor string":   func(m map[string]any) { m["signals"].(map[string]any)["noColor"] = "no" },
		"italic true":      func(m map[string]any) { m["signals"].(map[string]any)["italic"] = true },
		"variant string":   func(m map[string]any) { m["variant"] = "soft" },
		"variant number":   func(m map[string]any) { m["variant"] = 3 },
		"schemaVersion":    func(m map[string]any) { m["schemaVersion"] = "v2" },
		"raised string":    func(m map[string]any) { m["emphasisRaised"] = "yes" },
		"promptFontClass":  func(m map[string]any) { m["promptFontClass"] = "emoji" },
		"modeSource wrong": func(m map[string]any) { m["modeSource"] = "guess" },
	}
	for name, mutate := range mutations {
		m := validRecord()
		mutate(m)
		raw, _ := json.Marshal(m)
		_, err := review.ParseSelection(raw)
		if (err == nil) != validate(m) {
			t.Errorf("%s: ParseSelection ok=%v, schema ok=%v", name, err == nil, validate(m))
		}
	}
}

func TestRenderInputFromTheCatalogEqualsTheFixtureInputs(t *testing.T) {
	var in struct {
		Cases []struct {
			ID    string
			Input review.RenderInput
		}
	}
	reviewtest.Load(t, "fixtures/theme/inputs.json", &in)
	for _, c := range in.Cases {
		if c.Input.Theme == nil {
			continue
		}
		sel := review.Selection{ID: c.Input.Theme.ID, Family: c.Input.Theme.Family, EffectiveMode: c.Input.Theme.EffectiveMode, Emphasis: "standard", NoColor: c.Input.NoColor}
		if c.ID == "r07-emphasis-none" {
			sel.Emphasis = "none"
		}
		got, known := review.RenderInputFor(&sel, c.Input.Delta)
		if !known || review.Canonical(got) != review.Canonical(c.Input) {
			t.Errorf("%s:\n got %s\nwant %s", c.ID, review.Canonical(got), review.Canonical(c.Input))
		}
	}
	if _, known := review.RenderInputFor(&review.Selection{ID: "no-such-theme"}, true); known {
		t.Error("an unknown id is reported as known")
	}
}
