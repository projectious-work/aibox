package knowledge

import (
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// copyFixture returns a writable copy of the fixture store and its options.
func copyFixture(t *testing.T) (string, Options) {
	t.Helper()
	root := t.TempDir()
	copyTree(t, fixtureStore, root)
	return root, fixtureOptions(t, root)
}

func reasonOf(t *testing.T, err error) string {
	t.Helper()
	var f *Failure
	if !errors.As(err, &f) {
		t.Fatalf("got %v, want a Failure", err)
	}
	return f.Reason
}

// A guide with its own sections list is checked against that list, not
// against GuideSections (processkit-integration@v1 docs.guideTopic).
func TestGuideWithOwnSections(t *testing.T) {
	root, _ := copyFixture(t)
	src := filepath.Join(root, "docs-site/content/docs/alpha.md")
	body, _ := os.ReadFile(src)
	text := string(body)
	custom := text[:strings.Index(text, "## applies-to")] + "## snippet\n\nx\n\n## pin\n\ny\n"
	if err := os.WriteFile(src, []byte(custom), 0o644); err != nil {
		t.Fatal(err)
	}
	rewriteManifest(t, root, func(m *Manifest) { m.Guides[0].Sections = []string{"snippet", "pin"} })
	opts := fixtureOptions(t, root)
	if _, err := Generate(opts); err != nil {
		t.Fatalf("own sections not accepted: %v", err)
	}
	rewriteManifest(t, root, func(m *Manifest) { m.Guides[0].Sections = []string{"pin", "snippet"} })
	if _, err := Generate(fixtureOptions(t, root)); reasonOf(t, err) != ReasonMissingSection {
		t.Fatalf("wrong order: got %v", err)
	}
	rewriteManifest(t, root, func(m *Manifest) { m.Guides[0].Sections = nil })
	if _, err := Generate(fixtureOptions(t, root)); reasonOf(t, err) != ReasonMissingSection {
		t.Fatalf("without a list the six sections apply: got %v", err)
	}
}

// V1-15 owns the topic processkit; the other reserved ids stay reserved.
func TestProcesskitIsNoLongerReserved(t *testing.T) {
	root, _ := copyFixture(t)
	rewriteManifest(t, root, func(m *Manifest) { m.Guides[0].ID = "processkit"; m.Guides[1].Related = nil })
	if _, err := Generate(fixtureOptions(t, root)); err != nil && reasonOf(t, err) == ReasonReservedID {
		t.Fatalf("processkit is still reserved: %v", err)
	}
	for _, id := range []string{"migration", "latex", "sidebar"} {
		rewriteManifest(t, root, func(m *Manifest) { m.Guides[0].ID = id })
		if _, err := Generate(fixtureOptions(t, root)); reasonOf(t, err) != ReasonReservedID {
			t.Fatalf("%s must stay reserved: %v", id, err)
		}
	}
}

// The committed store serves the recipe under the topic processkit.
func TestCommittedStoreHoldsTheProcesskitGuide(t *testing.T) {
	raw, err := os.ReadFile("store.source.json")
	if err != nil {
		t.Fatal(err)
	}
	m, err := ParseManifest(raw)
	if err != nil {
		t.Fatal(err)
	}
	var found *GuideSource
	for i := range m.Guides {
		if m.Guides[i].ID == "processkit" {
			found = &m.Guides[i]
		}
	}
	if found == nil {
		t.Fatal("no guide processkit in the store source")
	}
	if found.Source != "docs-site/content/docs/guides/processkit.md" {
		t.Fatalf("source %s", found.Source)
	}
	want := "snippet pin forks owner-and-merge first-run detach-first status trust"
	if strings.Join(found.Sections, " ") != want {
		t.Fatalf("sections %v", found.Sections)
	}
	if _, err := os.Stat("generated/guide-processkit.md"); err != nil {
		t.Fatal(err)
	}
}

// The own sections list is validated: not empty, each name an id, once each, and not for a shipped guide.
func TestGuideSectionsListIsValidated(t *testing.T) {
	root, _ := copyFixture(t)
	for name, list := range map[string][]string{
		"duplicate":  {"snippet", "snippet"},
		"pattern":    {"Snippet", "pin"},
		"blank":      {"snippet", ""},
		"underscore": {"owner_and_merge"},
	} {
		list := list
		rewriteManifest(t, root, func(m *Manifest) { m.Guides[0].Sections = list })
		if _, err := Generate(fixtureOptions(t, root)); reasonOf(t, err) != ReasonMissingSection {
			t.Fatalf("%s: got %v", name, err)
		}
	}
	rewriteManifest(t, root, func(m *Manifest) {
		m.Guides[0].ID = "start"
		m.Guides[0].Sections = GuideSections
		m.Guides[1].Related = nil
	})
	if _, err := Generate(fixtureOptions(t, root)); reasonOf(t, err) != ReasonMissingSection {
		t.Fatalf("a shipped guide with a sections list: got %v", err)
	}
}
