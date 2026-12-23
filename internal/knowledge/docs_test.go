package knowledge

import (
	"encoding/json"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
)

// TestInterfacePagesFollowTheContract checks the sections and the mustMention
// terms of interfaces.json docs against the six interface pages and the four
// guide pages, and that every relative link resolves.
func TestInterfacePagesFollowTheContract(t *testing.T) {
	root := "../.."
	raw, err := os.ReadFile(filepath.Join(root, "docs/specs/operator-interface/v6/interfaces.json"))
	if err != nil {
		t.Fatal(err)
	}
	var spec struct {
		Docs struct {
			Sections    map[string][]string `json:"sections"`
			MustMention map[string][]string `json:"mustMention"`
		} `json:"docs"`
	}
	if err := json.Unmarshal(raw, &spec); err != nil {
		t.Fatal(err)
	}
	site := filepath.Join(root, "docs-site/content/docs")
	link := regexp.MustCompile(`\]\((\.[^)#]*)(#[^)]*)?\)`)
	for page, sections := range spec.Docs.Sections {
		dir := "interfaces"
		if strings.HasPrefix(page, "guides/") {
			dir, page = "guides", strings.TrimPrefix(page, "guides/")
		}
		path := filepath.Join(site, dir, page)
		body, err := os.ReadFile(path)
		if err != nil {
			t.Errorf("%s: %v", path, err)
			continue
		}
		text := string(body)
		for _, section := range sections {
			if !regexp.MustCompile(`(?m)^## .*` + regexp.QuoteMeta(section) + `\s*$`).MatchString(text) {
				t.Errorf("%s lacks the section %s", path, section)
			}
		}
		if dir == "interfaces" {
			for _, term := range spec.Docs.MustMention[page] {
				if !strings.Contains(text, term) {
					t.Errorf("%s does not mention %q", path, term)
				}
			}
		}
		for _, m := range link.FindAllStringSubmatch(text, -1) {
			target := filepath.Join(filepath.Dir(path), m[1])
			if _, err := os.Stat(target); err != nil {
				if _, err2 := os.Stat(filepath.Join(target, "_index.md")); err2 != nil {
					t.Errorf("%s: link %s does not resolve", path, m[1])
				}
			}
		}
	}
}

// TestResourceTablesAreTheGeneratedIndexes fails when a row of the guide or
// template table of resources.md differs from the committed index (OI-302).
func TestResourceTablesAreTheGeneratedIndexes(t *testing.T) {
	page, err := os.ReadFile("../../docs-site/content/docs/interfaces/resources.md")
	if err != nil {
		t.Fatal(err)
	}
	type item struct{ URI, Title, Summary string }
	var guides struct {
		Topics []item `json:"topics"`
	}
	var templates struct {
		Templates []item `json:"templates"`
	}
	for file, into := range map[string]any{"guide-index.json": &guides, "template-index.json": &templates} {
		raw, err := os.ReadFile(filepath.Join("generated", file))
		if err != nil {
			t.Fatal(err)
		}
		if err := json.Unmarshal(raw, into); err != nil {
			t.Fatal(err)
		}
	}
	var want []string
	for _, i := range guides.Topics {
		want = append(want, "| `"+i.URI+"` | "+i.Title+" | "+i.Summary+" |")
	}
	for _, i := range templates.Templates {
		want = append(want, "| `"+i.URI+"` | "+i.Title+" | "+i.Summary+" |")
	}
	var got []string
	for _, line := range strings.Split(string(page), "\n") {
		if strings.HasPrefix(line, "| `aibox://") {
			got = append(got, line)
		}
	}
	if strings.Join(got, "\n") != strings.Join(want, "\n") {
		t.Fatalf("resources.md rows differ from the indexes:\n got %q\nwant %q", got, want)
	}
}
