package tex

import (
	"encoding/json"
	"os"
	"reflect"
	"sort"
	"testing"
)

const specRoot = "../../docs/specs/workspace-preview/v3/"

func read(t *testing.T, rel string, v any) {
	t.Helper()
	b, err := os.ReadFile(specRoot + rel)
	if err != nil {
		t.Fatal(err)
	}
	if err := json.Unmarshal(b, v); err != nil {
		t.Fatalf("%s: %v", rel, err)
	}
}

func norm(t *testing.T, v any) any {
	t.Helper()
	b, _ := json.Marshal(v)
	var out any
	_ = json.Unmarshal(b, &out)
	return out
}

func validFixtures(t *testing.T) map[string]any {
	ents, _ := os.ReadDir(specRoot + "fixtures/latex/valid")
	out := map[string]any{}
	for _, e := range ents {
		var cfg any
		read(t, "fixtures/latex/valid/"+e.Name(), &cfg)
		out[e.Name()] = cfg
	}
	if len(out) == 0 {
		t.Fatal("no valid fixtures")
	}
	return out
}

func TestNormalizedConfigurationsEqualTheGolden(t *testing.T) {
	var golden map[string]any
	read(t, "fixtures/latex/normalized.golden.json", &golden)
	c := Load()
	for name, cfg := range validFixtures(t) {
		if got := norm(t, c.Validate(cfg)); !reflect.DeepEqual(got, golden[name]) {
			t.Errorf("%s:\n got %v\nwant %v", name, got, golden[name])
		}
	}
}

func TestPlansAndManifestsEqualTheGolden(t *testing.T) {
	var plans, manifests map[string]map[string]any
	read(t, "fixtures/latex/plans.golden.json", &plans)
	var mf map[string]any
	read(t, "fixtures/latex/manifests.golden.json", &mf)
	c := Load()
	_ = manifests
	for name, cfg := range validFixtures(t) {
		v := c.Validate(cfg)
		if !v.OK || len(v.Documents) == 0 {
			continue
		}
		for _, d := range v.Documents {
			got := norm(t, c.MakePlan(v, d.Name, "/ws"))
			if !reflect.DeepEqual(got, plans[name][d.Name]) {
				t.Errorf("%s/%s plan:\n got %v\nwant %v", name, d.Name, got, plans[name][d.Name])
			}
		}
		if got := norm(t, MakeManifest(v)); !reflect.DeepEqual(got, mf[name]) {
			t.Errorf("%s manifest: %v want %v", name, got, mf[name])
		}
	}
}

func TestInvalidConfigurationsEqualTheGolden(t *testing.T) {
	var in struct {
		Cases []struct {
			ID       string   `json:"id"`
			Config   any      `json:"config"`
			Expected []string `json:"expected"`
		} `json:"cases"`
	}
	read(t, "fixtures/latex/invalid-cases.json", &in)
	var golden map[string]any
	read(t, "fixtures/latex/invalid-cases.golden.json", &golden)
	c := Load()
	for _, tc := range in.Cases {
		v := c.Validate(tc.Config)
		if got := norm(t, v); !reflect.DeepEqual(got, golden[tc.ID]) {
			t.Errorf("%s:\n got %v\nwant %v", tc.ID, got, golden[tc.ID])
		}
		if tc.Expected != nil {
			exp := append([]string{}, tc.Expected...)
			sort.Strings(exp)
			if !reflect.DeepEqual(v.Errors, exp) {
				t.Errorf("%s: errors %v, expected %v", tc.ID, v.Errors, exp)
			}
		}
	}
	// the invalid files of fixtures/latex/invalid are rejected
	ents, _ := os.ReadDir(specRoot + "fixtures/latex/invalid")
	for _, e := range ents {
		var cfg any
		read(t, "fixtures/latex/invalid/"+e.Name(), &cfg)
		if c.Validate(cfg).OK {
			t.Errorf("%s is accepted", e.Name())
		}
	}
}

func TestBuildResultsEqualTheGolden(t *testing.T) {
	var in struct {
		Cases []struct {
			ID        string            `json:"id"`
			Config    any               `json:"config"`
			Names     []string          `json:"names"`
			Installed []string          `json:"installed"`
			Sources   []string          `json:"sources"`
			Outcomes  map[string]string `json:"outcomes"`
			LastGood  []string          `json:"lastGood"`
		} `json:"cases"`
	}
	read(t, "fixtures/latex/build-cases.json", &in)
	var golden map[string]any
	read(t, "fixtures/latex/build-cases.golden.json", &golden)
	c := Load()
	set := func(l []string) map[string]bool {
		m := map[string]bool{}
		for _, x := range l {
			m[x] = true
		}
		return m
	}
	for _, tc := range in.Cases {
		installed, sources, good := set(tc.Installed), set(tc.Sources), set(tc.LastGood)
		deps := Deps{
			Have:       func(t string) bool { return installed[t] },
			LastGood:   func(n string) bool { return good[n] },
			SourceHere: func(s string) bool { return sources[s] },
			Run: func(p Plan, d Document) Outcome {
				switch tc.Outcomes[d.Name] {
				case "fail":
					return Outcome{Status: "failed"}
				case "timeout":
					return Outcome{Status: "timeout"}
				}
				return Outcome{Status: "built"}
			},
		}
		got := norm(t, c.Build(tc.Config, tc.Names, "/ws", deps))
		if !reflect.DeepEqual(got, golden[tc.ID]) {
			t.Errorf("%s:\n got %v\nwant %v", tc.ID, got, golden[tc.ID])
		}
	}
}

func TestWatchSchedulesAndSetsEqualTheGolden(t *testing.T) {
	var in struct {
		Cases []struct {
			ID        string       `json:"id"`
			Events    []WatchEvent `json:"events"`
			Durations []int        `json:"durations"`
			Results   []string     `json:"results"`
		} `json:"cases"`
		WatchSetCases []struct {
			ID        string `json:"id"`
			Workspace string `json:"workspace"`
			CacheDir  string `json:"cache_dir"`
			Source    string `json:"source"`
			Fls       string `json:"fls"`
		} `json:"watchSetCases"`
	}
	read(t, "fixtures/latex/watch-cases.json", &in)
	var golden struct {
		Schedules map[string]any `json:"schedules"`
		WatchSets map[string]any `json:"watchSets"`
	}
	read(t, "fixtures/latex/watch-cases.golden.json", &golden)
	c := Load()
	for _, tc := range in.Cases {
		got := norm(t, c.Schedule(tc.Events, tc.Durations, tc.Results))
		if !reflect.DeepEqual(got, golden.Schedules[tc.ID]) {
			t.Errorf("%s:\n got %v\nwant %v", tc.ID, got, golden.Schedules[tc.ID])
		}
	}
	for _, tc := range in.WatchSetCases {
		got := norm(t, WatchSet(tc.Workspace, tc.CacheDir, tc.Source, tc.Fls))
		if !reflect.DeepEqual(got, golden.WatchSets[tc.ID]) {
			t.Errorf("%s: %v want %v", tc.ID, got, golden.WatchSets[tc.ID])
		}
	}
}

func TestExposureEqualsTheGolden(t *testing.T) {
	var in struct {
		ComposeDir string `json:"composeDir"`
		CacheDir   string `json:"cacheDir"`
		Cases      []struct {
			ID      string         `json:"id"`
			Compose map[string]any `json:"compose"`
		} `json:"cases"`
	}
	read(t, "fixtures/recipes/exposure-cases.json", &in)
	var golden map[string]any
	read(t, "fixtures/recipes/exposure.golden.json", &golden)
	for _, tc := range in.Cases {
		got := norm(t, Exposure(tc.Compose, in.ComposeDir, in.CacheDir))
		if !reflect.DeepEqual(got, golden[tc.ID]) {
			t.Errorf("%s: %v want %v", tc.ID, got, golden[tc.ID])
		}
	}
}

// F2 (PV-122, latex.build.order): `build b a` builds b, then a; a name given twice builds once, at its first place.
// The two documents are given in the reverse of the definition order, which is what the old code could not do.
func TestBuildOrderIsTheOrderGiven(t *testing.T) {
	var cfg any
	read(t, "fixtures/latex/valid/two-documents.json", &cfg)
	c := Load()
	v := c.Validate(cfg)
	if !v.OK || len(v.Documents) < 2 {
		t.Fatalf("the fixture needs two documents: %+v", v)
	}
	first, second := v.Documents[0].Name, v.Documents[1].Name
	for _, tc := range []struct {
		names, want []string
	}{
		{[]string{second, first}, []string{second, first}},
		{[]string{second, first, second}, []string{second, first}},
		{[]string{first, second}, []string{first, second}},
		{[]string{first}, []string{first}},
		{nil, []string{first, second}}, // without names: the definition order
	} {
		var got []string
		res := c.Build(cfg, tc.names, "/ws", Deps{
			Have: func(string) bool { return true }, LastGood: func(string) bool { return false }, SourceHere: func(string) bool { return true },
			Run: func(p Plan, d Document) Outcome { got = append(got, d.Name); return Outcome{Status: "built"} },
		})
		if !reflect.DeepEqual(got, tc.want) {
			t.Errorf("build %v: the engine ran %v, want %v", tc.names, got, tc.want)
		}
		var listed []string
		for _, d := range res.Documents {
			listed = append(listed, d.Name)
		}
		if !reflect.DeepEqual(listed, tc.want) {
			t.Errorf("build %v: the result lists %v, want %v", tc.names, listed, tc.want)
		}
	}
}

// F17 (previewSite.exposure): a service that is named but empty (`latex-preview:` with no value) is a service that
// restricts nothing, not an absent one: the rules of an unrestricted service fire.
func TestEmptyPreviewServiceIsAnalysedAsAServiceWithNoRestrictions(t *testing.T) {
	got := Exposure(map[string]any{"services": map[string]any{ServiceName: nil}}, ".", ".latex-cache")
	has := map[string]bool{}
	for _, id := range got {
		has[id] = true
	}
	if has["preview_service_absent"] || !has["preview_image_unpinned"] || !has["preview_user_root"] || !has["preview_rootfs_writable"] {
		t.Fatalf("%v", got)
	}
	if abs := Exposure(map[string]any{"services": map[string]any{"other": map[string]any{}}}, ".", ".latex-cache"); len(abs) != 1 || abs[0] != "preview_service_absent" {
		t.Fatalf("control: an absent service: %v", abs)
	}
}
