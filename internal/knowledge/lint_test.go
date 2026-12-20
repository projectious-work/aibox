package knowledge

import (
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"testing"
)

const guidanceFixtures = "../../docs/specs/guidance/v2/fixtures"

func readJSON(t *testing.T, path string, into any) {
	t.Helper()
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	if err := json.Unmarshal(raw, into); err != nil {
		t.Fatalf("%s: %v", path, err)
	}
}

// fixtureLint is the context of the reference checker (lint_ctx): the grammar and the URIs of the fixtures and the
// pages of the catalog as the resolvable links.
func fixtureLint(t *testing.T, id string) LintContext {
	t.Helper()
	var grammar map[string][]string
	readJSON(t, filepath.Join(guidanceFixtures, "guides/grammar.json"), &grammar)
	var uris []string
	readJSON(t, filepath.Join(guidanceFixtures, "guides/uris.json"), &uris)
	var profile struct {
		Stale struct {
			TextPattern string `json:"textPattern"`
		} `json:"stale"`
	}
	readJSON(t, filepath.Join(guidanceFixtures, "guides/profile.json"), &profile)
	var catalog struct {
		Guides []struct {
			ID string `json:"id"`
		} `json:"guides"`
	}
	readJSON(t, filepath.Join(guidanceFixtures, "catalog.golden.json"), &catalog)
	pages := map[string]bool{"start.md": true, "operations.md": true, "authority.md": true, "lifecycle.md": true}
	for _, g := range catalog.Guides {
		pages[g.ID+".md"] = true
	}
	known := map[string]bool{}
	for _, u := range uris {
		known[u] = true
	}
	return LintContext{ID: id, Grammar: grammar, URIs: known, LinkOK: func(target string) bool { return pages[target] }, StalePattern: profile.Stale.TextPattern}
}

// GD-022: the lint returns exactly the reasons of lint.golden.json for every sample.
func TestLintMatchesTheGolden(t *testing.T) {
	var golden map[string][]string
	readJSON(t, filepath.Join(guidanceFixtures, "guides/lint.golden.json"), &golden)
	read := func(rel string) string {
		raw, err := os.ReadFile(filepath.Join(guidanceFixtures, "guides", rel))
		if err != nil {
			t.Fatal(err)
		}
		return string(raw)
	}
	got := map[string][]string{
		"good/doctor-sample.md":                            Lint(read("good/doctor-sample.md"), fixtureLint(t, "")),
		"good/processkit-sample.md":                        Lint(read("good/processkit-sample.md"), fixtureLint(t, "processkit")),
		"good/processkit-sample.md (as an ordinary guide)": Lint(read("good/processkit-sample.md"), fixtureLint(t, "")),
	}
	bad, _ := filepath.Glob(filepath.Join(guidanceFixtures, "guides/bad/*.md"))
	for _, p := range bad {
		rel := "bad/" + filepath.Base(p)
		got[rel] = Lint(read(rel), fixtureLint(t, ""))
	}
	for name, want := range golden {
		if want == nil {
			want = []string{}
		}
		have := got[name]
		if have == nil {
			have = []string{}
		}
		if !reflect.DeepEqual(have, want) {
			t.Errorf("%s: got %v want %v", name, have, want)
		}
	}
	if len(got) != len(golden) {
		t.Errorf("the lint has %d samples, the golden %d", len(got), len(golden))
	}
}

// GD-023: the guide stale pattern holds every alternative of the docs-matrix pattern and matches what it matches.
func TestGuideStalePatternCoversTheSitePattern(t *testing.T) {
	var site struct {
		Stale struct {
			TextPattern string `json:"textPattern"`
		} `json:"stale"`
	}
	readJSON(t, "../../docs-site/docs-matrix.json", &site)
	var guide struct {
		Stale struct {
			TextPattern string `json:"textPattern"`
		} `json:"stale"`
	}
	readJSON(t, "../../docs-site/guide-lint.json", &guide)
	if guide.Stale.TextPattern != fixtureLint(t, "").StalePattern {
		t.Fatalf("docs-site/guide-lint.json differs from the profile fixture: %s", guide.Stale.TextPattern)
	}
	site0, guide0 := regexpMust(site.Stale.TextPattern), regexpMust(guide.Stale.TextPattern)
	for _, sample := range []string{"aibox.toml", "aibox sync", "aibox apply", "run aibox sync now", "x:aibox apply", "(aibox sync)", "$aibox apply --yes", "cat aibox.toml"} {
		if !site0.MatchString(sample) || !guide0.MatchString(sample) {
			t.Errorf("%q is not matched by both patterns", sample)
		}
	}
}

// The grammar of the fixtures is the command grammar of the product's operator-interface contract.
func TestLintGrammarFixtureIsTheContractCLI(t *testing.T) {
	raw, err := os.ReadFile("../../docs/specs/operator-interface/v4/interfaces.json")
	if err != nil {
		t.Fatal(err)
	}
	want, err := GrammarFromContract(raw)
	if err != nil {
		t.Fatal(err)
	}
	var have map[string][]string
	readJSON(t, filepath.Join(guidanceFixtures, "guides/grammar.json"), &have)
	if !reflect.DeepEqual(have, want) {
		t.Fatalf("grammar.json differs from the cli of operator-interface@v4:\n got %v\nwant %v", have, want)
	}
}
