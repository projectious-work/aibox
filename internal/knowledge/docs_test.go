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
	raw, err := os.ReadFile(filepath.Join(root, "spec/operator-interface/v1/interfaces.json"))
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
