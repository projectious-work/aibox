package knowledge

import (
	"encoding/json"
	"os"
	"regexp"
	"strings"
	"testing"
)

var (
	markdownLink   = regexp.MustCompile(`\[([^\]]*)\]\([^)]*\)`)
	markdownPrefix = regexp.MustCompile(`(?m)^\s*(?:[-*+]|\d+\.|>|#+)\s+`)
)

// plainWords reduces Markdown to its words: marks, letter case and line breaks do
// not count.
func plainWords(text string) string {
	text = markdownLink.ReplaceAllString(text, "$1")
	text = markdownPrefix.ReplaceAllString(text, "")
	text = strings.NewReplacer("`", "", "*", "").Replace(text)
	return strings.Join(strings.Fields(strings.ToLower(text)), " ")
}

// TR-001 and TR-072: the security page states the claims, the costs and the
// release note of trust-boundary@v1 in the same words.
func TestSecurityPageStatesTheClaimsAndCosts(t *testing.T) {
	data, err := os.ReadFile("../../docs/specs/trust-boundary/v1/interfaces.json")
	if err != nil {
		t.Fatal(err)
	}
	var contract struct {
		Claims struct {
			Holds                  string
			Conditions, NotClaimed []string
		}
		Docs struct {
			SecurityPage, ReleaseNote string
			Costs                     []string
		}
	}
	if err := json.Unmarshal(data, &contract); err != nil {
		t.Fatal(err)
	}
	page, err := os.ReadFile("../../" + contract.Docs.SecurityPage)
	if err != nil {
		t.Fatal(err)
	}
	stated := plainWords(string(page))
	items := append([]string{contract.Claims.Holds, contract.Docs.ReleaseNote}, contract.Claims.Conditions...)
	items = append(append(items, contract.Claims.NotClaimed...), contract.Docs.Costs...)
	if len(items) < 20 {
		t.Fatalf("only %d statements read from the contract", len(items))
	}
	for _, item := range items {
		if !strings.Contains(stated, plainWords(item)) {
			t.Errorf("the security page does not state: %s", item)
		}
	}
}
