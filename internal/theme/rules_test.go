package theme

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"math"
	"os"
	"reflect"
	"sort"
	"strings"
	"testing"
)

func TestCatalogCounts(t *testing.T) {
	if len(Families()) != 37 || len(Variants()) != 82 || len(Presets()) != 8 {
		t.Fatalf("%d families %d variants %d presets", len(Families()), len(Variants()), len(Presets()))
	}
	dark, light := 0, 0
	for _, v := range Variants() {
		if v.Mode == "dark" {
			dark++
		} else {
			light++
		}
	}
	if dark != 57 || light != 25 {
		t.Fatalf("%d dark %d light", dark, light)
	}
}

// TestEmbeddedCatalogEqualsTheSpec: the embedded catalog is byte-equal to docs/specs/workspace-theme/v1/catalog (TH-014).
func TestEmbeddedCatalogEqualsTheSpec(t *testing.T) {
	for _, rel := range CatalogFiles() {
		want, err := os.ReadFile(specRoot + "catalog/" + rel)
		if err != nil {
			t.Fatalf("%s: %v", rel, err)
		}
		got, _ := CatalogFile(rel)
		a, b := sha256.Sum256(got), sha256.Sum256(want)
		if hex.EncodeToString(a[:]) != hex.EncodeToString(b[:]) {
			t.Errorf("%s differs from the specification", rel)
		}
	}
	if n := len(CatalogFiles()); n != 3+8+4 {
		t.Errorf("%d catalog files", n)
	}
}

func TestReachableAndResolutionTable(t *testing.T) {
	var reach struct {
		IDs []string `json:"ids"`
	}
	readJSON(t, "fixtures/selection/reachable.json", &reach)
	var table struct {
		Rows []struct {
			Family    string  `json:"family"`
			Mode      string  `json:"mode"`
			Variant   *string `json:"variant"`
			Colorfgbg *string `json:"colorfgbg"`
			Expected  *struct {
				ID             string `json:"id"`
				EffectiveMode  string `json:"effectiveMode"`
				ModeSource     string `json:"modeSource"`
				VariantApplied bool   `json:"variantApplied"`
			} `json:"expected"`
			Error *struct{ Code string } `json:"error"`
		} `json:"rows"`
	}
	readJSON(t, "fixtures/selection/resolution-table.json", &table)
	reached := map[string]bool{}
	for i, r := range table.Rows {
		sel, err := ResolveSelection(r.Family, r.Mode, r.Variant, r.Colorfgbg)
		if r.Error != nil {
			if te, ok := err.(*Error); !ok || te.Code != r.Error.Code {
				t.Errorf("row %d (%s %s): want refusal, got %v", i, r.Family, r.Mode, err)
			}
			continue
		}
		if err != nil || sel.ID != r.Expected.ID || sel.EffectiveMode != r.Expected.EffectiveMode || sel.ModeSource != r.Expected.ModeSource || sel.VariantApplied != r.Expected.VariantApplied {
			t.Errorf("row %d (%s %s): %+v %v, want %+v", i, r.Family, r.Mode, sel, err, r.Expected)
		}
		reached[sel.ID] = true
	}
	var want []string
	for id := range reached {
		want = append(want, id)
	}
	sort.Strings(want)
	sort.Strings(reach.IDs)
	if !reflect.DeepEqual(want, reach.IDs) || len(want) != 82 {
		t.Errorf("reachable ids: %d, want 82 equal to the fixture", len(want))
	}
}

func TestEmphasisGoldens(t *testing.T) {
	var d struct {
		Resolution []struct {
			Requested string `json:"requested"`
			Minimum   string `json:"minimum"`
			NoColor   bool   `json:"noColor"`
			Italic    *bool  `json:"italic"`
			Expected  *struct {
				Level  string `json:"level"`
				Raised bool   `json:"raised"`
			} `json:"expected"`
			Error *struct{ Code string } `json:"error"`
		} `json:"resolution"`
		RoleAttributes map[string]map[string]string `json:"roleAttributes"`
		OverrideClamp  []struct {
			Level    string            `json:"level"`
			Override map[string]string `json:"override"`
			Expected string            `json:"expected"`
		} `json:"overrideClamp"`
	}
	readJSON(t, "fixtures/emphasis/cases.json", &d)
	for i, c := range d.Resolution {
		level, raised, err := ResolveEmphasis(c.Requested, c.Minimum, c.NoColor, c.Italic)
		if c.Error != nil {
			if err == nil {
				t.Errorf("case %d: want refusal", i)
			}
			continue
		}
		if err != nil || level != c.Expected.Level || raised != c.Expected.Raised {
			t.Errorf("case %d: %s %v %v", i, level, raised, err)
		}
	}
	for level, roles := range d.RoleAttributes {
		for role, want := range roles {
			if got := RoleAttrs(level, role, nil); got != want {
				t.Errorf("%s %s: %q != %q", level, role, got, want)
			}
		}
	}
	for _, c := range d.OverrideClamp {
		if got := RoleAttrs(c.Level, "code_comment", c.Override); got != c.Expected {
			t.Errorf("clamp %s: %q != %q", c.Level, got, c.Expected)
		}
	}
	if len(Roles) != 35 {
		t.Errorf("%d roles", len(Roles))
	}
}

func TestContrastAudit(t *testing.T) {
	var d struct {
		Rows []struct {
			ID           string             `json:"id"`
			Checks       map[string]float64 `json:"checks"`
			MinTextRatio float64            `json:"minTextRatio"`
		} `json:"rows"`
		Exceptions []struct {
			ID    string  `json:"id"`
			Check string  `json:"check"`
			Floor float64 `json:"floor"`
		} `json:"exceptions"`
	}
	readJSON(t, "fixtures/accessibility/contrast.json", &d)
	if len(d.Rows) != 82 || len(d.Exceptions) != 8 {
		t.Fatalf("%d rows %d exceptions", len(d.Rows), len(d.Exceptions))
	}
	failing := map[string]bool{}
	for _, r := range d.Rows {
		v, _ := VariantByID(r.ID)
		minText := math.MaxFloat64
		for _, c := range Checks(v) {
			if got := Round2(c.Ratio); got != r.Checks[c.Name] {
				t.Errorf("%s %s: %v != %v", r.ID, c.Name, got, r.Checks[c.Name])
			}
			if c.Ratio < c.Floor {
				failing[r.ID+" "+c.Name] = true
			}
			if strings.HasPrefix(c.Name, "text.") && Round2(c.Ratio) < minText {
				minText = Round2(c.Ratio)
			}
		}
		if minText != r.MinTextRatio {
			t.Errorf("%s: min text %v != %v", r.ID, minText, r.MinTextRatio)
		}
	}
	for _, e := range d.Exceptions {
		if !failing[e.ID+" "+e.Check] {
			t.Errorf("exception %s %s does not fail", e.ID, e.Check)
		}
		delete(failing, e.ID+" "+e.Check)
	}
	if len(failing) != 0 {
		t.Errorf("failing checks outside the exceptions: %v", failing)
	}
}

func TestChooserGoldens(t *testing.T) {
	var d struct {
		Apply []struct {
			Current  *Choice `json:"current"`
			Action   string  `json:"action"`
			Target   string  `json:"target"`
			Expected *struct {
				Family  string  `json:"family"`
				Mode    string  `json:"mode"`
				Variant *string `json:"variant"`
			} `json:"expected"`
			Error *struct{ Code string } `json:"error"`
		} `json:"apply"`
		Menus map[string]string `json:"menus"`
	}
	readJSON(t, "fixtures/chooser/cases.json", &d)
	for i, c := range d.Apply {
		var got Choice
		var err error
		if c.Action == "theme" {
			got, err = ChoiceTheme(c.Target)
		} else {
			got, err = ChoiceToggle(c.Current)
		}
		if c.Error != nil {
			if err == nil {
				t.Errorf("apply %d: want refusal", i)
			}
			continue
		}
		if err != nil || got.Family != c.Expected.Family || got.Mode != c.Expected.Mode || !reflect.DeepEqual(got.Variant, c.Expected.Variant) {
			t.Errorf("apply %d: %+v %v", i, got, err)
		}
	}
	def := DefaultThemeSwitch()
	off := def
	off.Enabled = false
	reserved := def
	reserved.Themes = []string{"red", "rose-pine", "rose-pine-moon", "rose-pine-dawn"}
	for name, sw := range map[string]ThemeSwitch{"default": def, "disabled": off, "reservedKeys": reserved} {
		got, err := ChooserMenu(sw)
		if err != nil || got != d.Menus[name] {
			t.Errorf("menu %s: %q (%v) != %q", name, got, err, d.Menus[name])
		}
	}
	for _, bad := range []func(*ThemeSwitch){
		func(s *ThemeSwitch) { s.Themes = []string{"nord", "nord"} },
		func(s *ThemeSwitch) { s.Themes = []string{"vs-code"} },
		func(s *ThemeSwitch) { s.PrefixKey = "TT" },
		func(s *ThemeSwitch) { s.PrefixKey = "`" },
		func(s *ThemeSwitch) { s.Themes = make([]string, 33) },
	} {
		s := def
		bad(&s)
		if _, err := ChooserMenu(s); err == nil {
			t.Errorf("%+v accepted", s)
		}
	}
}

func TestLivenessAndOverridesGoldens(t *testing.T) {
	var live []struct {
		Name  string `json:"name"`
		State struct {
			FeatureSelected bool     `json:"featureSelected"`
			MarkerState     string   `json:"markerState"`
			TmuxServer      bool     `json:"tmuxServer"`
			NativeOverrides []string `json:"nativeOverrides"`
		} `json:"state"`
		Expected Liveness `json:"expected"`
	}
	readJSON(t, "fixtures/liveness/cases.json", &live)
	for _, c := range live {
		got := ComputeLiveness(LiveState{c.State.FeatureSelected, c.State.MarkerState, c.State.TmuxServer, c.State.NativeOverrides})
		a, _ := json.Marshal(got)
		b, _ := json.Marshal(c.Expected)
		if string(a) != string(b) {
			t.Errorf("%s:\n%s\n%s", c.Name, a, b)
		}
	}
	var ov []struct {
		Name     string                   `json:"name"`
		Existing map[string]string        `json:"existing"`
		Expected map[string]OverrideState `json:"expected"`
	}
	readJSON(t, "fixtures/overrides/cases.json", &ov)
	for _, c := range ov {
		got := ComputeOverrides(c.Existing)
		a, _ := json.Marshal(got)
		b, _ := json.Marshal(c.Expected)
		if string(a) != string(b) {
			t.Errorf("%s:\n%s\n%s", c.Name, a, b)
		}
	}
}

func TestFeatureMatching(t *testing.T) {
	var d struct {
		Rows []struct {
			Reference string `json:"reference"`
			Selects   bool   `json:"selects"`
			TagMajor  *int   `json:"tagMajor"`
		} `json:"rows"`
	}
	data, err := os.ReadFile("../../docs/specs/terminal-workspace/v3/fixtures/refresh/theme-feature-match.json")
	if err != nil {
		t.Fatal(err)
	}
	if err := json.Unmarshal(data, &d); err != nil || len(d.Rows) == 0 {
		t.Fatal(err)
	}
	for _, r := range d.Rows {
		sel, major := FeatureSelects(r.Reference, "theme")
		wantMajor := -1
		if r.TagMajor != nil {
			wantMajor = *r.TagMajor
		}
		if sel != r.Selects || (sel && major != wantMajor) {
			t.Errorf("%s: %v %d, want %v %d", r.Reference, sel, major, r.Selects, wantMajor)
		}
	}
}
