package knowledge

import (
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"regexp"
	"slices"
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
	site0, guide0 := regexp.MustCompile(site.Stale.TextPattern), regexp.MustCompile(guide.Stale.TextPattern)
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

// guide builds a guide body that is clean except for the extra text of the case.
func guide(t *testing.T, extra string) string {
	t.Helper()
	raw, err := os.ReadFile(filepath.Join(guidanceFixtures, "guides/good/doctor-sample.md"))
	if err != nil {
		t.Fatal(err)
	}
	return string(raw) + "\n" + extra + "\n"
}

func lintReasons(t *testing.T, extra string) []string {
	t.Helper()
	got := Lint(guide(t, extra), fixtureLint(t, ""))
	if got == nil {
		got = []string{}
	}
	return got
}

func TestGuideLintFindsWhatItClaims(t *testing.T) {
	if got := lintReasons(t, ""); len(got) != 0 {
		t.Fatalf("the good sample is not clean: %v", got)
	}
	for name, c := range map[string]struct {
		extra string
		want  []string
	}{
		// F20: an autolink does not switch the raw HTML rule off for the whole guide
		"autolink with raw html":     {"See <https://example.com/a> and <script>x</script>.", []string{"raw_html"}},
		"autolink alone":             {"See <https://example.com/a> and <me@example.com>.", []string{}},
		"raw html in a code span":    {"Write `<script>` to see.", []string{}},
		"raw html first, autolink":   {"<div>x</div> <https://example.com>", []string{"raw_html"}},
		"reference link broken":      {"See [the guide][g].\n\n[g]: nowhere.md", []string{"link_broken"}},
		"reference link ok":          {"See [the guide][g].\n\n[g]: start.md", []string{}},
		"reference without a target": {"See [the guide][missing].", []string{"link_broken"}},
		"collapsed reference":        {"See [start][].\n\n[start]: start.md", []string{}},
		"sudo prefix":                {"```sh\nsudo aibox bad\n```", []string{"unknown_command"}},
		"cd and":                     {"```sh\ncd x && aibox bad\n```", []string{"unknown_command"}},
		"environment assignment":     {"```sh\nFOO=1 aibox doctor --nope\n```", []string{"unknown_flag"}},
		"continuation line":          {"```sh\naibox doctor \\\n  --context local \\\n  --nope\n```", []string{"unknown_flag"}},
		"continuation line ok":       {"```sh\naibox doctor \\\n  --context local\n```", []string{}},
		"pipe":                       {"```sh\naibox doctor --format json | aibox bad\n```", []string{"unknown_command"}},
		"command in prose":           {"Run aibox bad to see.", []string{}},
		"prompt":                     {"```sh\n$ aibox doctor --nope\n```", []string{"unknown_flag"}},
	} {
		if got := lintReasons(t, c.extra); !reflect.DeepEqual(got, c.want) {
			t.Errorf("%s: got %v want %v", name, got, c.want)
		}
	}
}

// m31: every hidden or bidirectional control character that GD-026 lists is hidden content.
func TestEveryHiddenCharacterIsFound(t *testing.T) {
	var points []rune
	for _, r := range [][2]rune{{0x200b, 0x200f}, {0x202a, 0x202e}, {0x2060, 0x2064}, {0x2066, 0x2069}, {0xfeff, 0xfeff}} {
		for c := r[0]; c <= r[1]; c++ {
			points = append(points, c)
		}
	}
	for _, c := range points {
		if got := lintReasons(t, "a"+string(c)+"b"); !reflect.DeepEqual(got, []string{"hidden_content"}) {
			t.Errorf("U+%04X: %v", c, got)
		}
	}
	for name, extra := range map[string]string{"comment": "<!-- x -->", "shortcode": "{{< x >}}", "percent shortcode": "{{% x %}}"} {
		if got := lintReasons(t, extra); !slices.Contains(got, "hidden_content") {
			t.Errorf("%s: %v", name, got)
		}
	}
}

// m33 and GD-025: a link to a directory resolves only where the directory has a page.
func TestLinkToADirectoryNeedsItsPage(t *testing.T) {
	root := t.TempDir()
	for _, f := range []string{"docs/guides/a.md", "docs/with/_index.md", "docs/without/x.txt"} {
		if err := os.MkdirAll(filepath.Dir(filepath.Join(root, f)), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(filepath.Join(root, f), []byte("x"), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	if err := os.WriteFile(filepath.Join(filepath.Dir(root), "outside.md"), []byte("x"), 0o644); err != nil {
		t.Fatal(err)
	}
	ctx := (&lintProfile{}).contextFor(Options{Root: root}, GuideSource{ID: "a", Source: "docs/guides/a.md"})
	for target, want := range map[string]bool{"a.md": true, "../with": true, "../with/": true, "../without": false, "../missing.md": false, "../../../outside.md": false, "../../..": false} {
		if got := ctx.LinkOK(target); got != want {
			t.Errorf("%q: %v want %v", target, got, want)
		}
	}
}
