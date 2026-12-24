package knowledge

import (
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"sort"
	"strings"
	"testing"
	"testing/fstest"
)

func fixtureStoreInMemory(t *testing.T) *Store {
	t.Helper()
	files, err := Generate(fixtureOptions(t, fixtureStore))
	if err != nil {
		t.Fatal(err)
	}
	fsys := fstest.MapFS{}
	for p, data := range files {
		fsys[p] = &fstest.MapFile{Data: data}
	}
	s, err := Load(fsys, "1.0.0-fixture")
	if err != nil {
		t.Fatal(err)
	}
	return s
}

func TestEmbeddedStoreIsCurrent(t *testing.T) {
	raw, err := os.ReadFile("store.source.json")
	if err != nil {
		t.Fatal(err)
	}
	m, err := ParseManifest(raw)
	if err != nil {
		t.Fatal(err)
	}
	if err := Verify(Options{Root: "../..", Manifest: m, Version: SourceVersion}, "generated"); err != nil {
		t.Fatalf("the embedded store is stale; run go run ./internal/knowledge/cmd/storegen: %v", err)
	}
}

func TestEmbeddedStoreServesTheShippedSet(t *testing.T) {
	s, err := Embedded("v1.0.0-dev")
	if err != nil {
		t.Fatal(err)
	}
	var uris []string
	for _, r := range s.Resources() {
		uris = append(uris, r.URI)
	}
	want := []string{
		"aibox://guides/v1/adapt-feature", "aibox://guides/v1/audio", "aibox://guides/v1/authority", "aibox://guides/v1/doctor", "aibox://guides/v1/features",
		"aibox://guides/v1/harnesses", "aibox://guides/v1/index", "aibox://guides/v1/lifecycle", "aibox://guides/v1/migration", "aibox://guides/v1/operations", "aibox://guides/v1/processkit",
		"aibox://guides/v1/start", "aibox://guides/v1/terminal-title", "aibox://guides/v1/themes", "aibox://guides/v1/tmux-header", "aibox://guides/v1/tools",
		"aibox://product/v1",
		"aibox://schemas/v1/check-result", "aibox://schemas/v1/guide-index", "aibox://schemas/v1/knowledge-result", "aibox://schemas/v1/operator-policy", "aibox://schemas/v1/product-resource",
		"aibox://schemas/v1/read-logs-result", "aibox://schemas/v1/template-index",
		"aibox://templates/v1/curated", "aibox://templates/v1/feature", "aibox://templates/v1/index", "aibox://templates/v1/local-feature", "aibox://templates/v1/minimal",
	}
	if !reflect.DeepEqual(uris, want) {
		t.Fatalf("resources:\n got %v\nwant %v", uris, want)
	}
	if !sort.StringsAreSorted(uris) {
		t.Fatal("resources are not sorted")
	}
	if len(s.guideIndex) > MaxGuideIndexBytes {
		t.Fatal("guide index too large")
	}
}

func TestReadErrors(t *testing.T) {
	s := fixtureStoreInMemory(t)
	p := ProductInfo{Context: "knowledge", Tools: []string{"get_template", "get_guide"}}
	for _, c := range []struct {
		uri  string
		code int
		data string
	}{
		{"aibox://guides/v1/zeta", CodeNotFound, DataUnknownTopic},
		{"aibox://templates/v1/zeta", CodeNotFound, DataUnknownTemplate},
		{"aibox://templates/v1/gamma/nope.txt", CodeNotFound, DataUnknownTemplate},
		{"aibox://schemas/v1/nope", CodeNotFound, DataUnknownSchema},
		{"aibox://guides/v2/start", CodeNotFound, DataUnknownVersion},
		{"aibox://schemas/v2/sample", CodeNotFound, DataUnknownVersion},
		{"aibox://product/v2", CodeNotFound, DataUnknownVersion},
		{"aibox://other/v1/x", CodeNotFound, DataInvalidInput},
		{"aibox://guides/v1/../v1/start", CodeInvalidParams, DataInvalidInput},
		{"aibox://guides/v1/%2e%2e", CodeInvalidParams, DataInvalidInput},
		{"aibox://guides/v1/START", CodeInvalidParams, DataInvalidInput},
		{"aibox://guides/v1/start?x=1", CodeInvalidParams, DataInvalidInput},
		{"aibox://guides/v1/start#a", CodeInvalidParams, DataInvalidInput},
		{"aibox://guides/v1/start/extra", CodeInvalidParams, DataInvalidInput},
		{"aibox://guides/v1/index/x", CodeInvalidParams, DataInvalidInput},
		{"aibox://guides/v1/", CodeInvalidParams, DataInvalidInput},
		{"aibox://guides/v1", CodeInvalidParams, DataInvalidInput},
		{"aibox://schemas/v1/index", CodeInvalidParams, DataInvalidInput},
		{"aibox://templates/v1/gamma/../x", CodeInvalidParams, DataInvalidInput},
		{"aibox://user@guides/v1/alpha", CodeInvalidParams, DataInvalidInput},
		{"aibox://guides:80/v1/alpha", CodeInvalidParams, DataInvalidInput},
		{"AIBOX://guides/v1/alpha", CodeInvalidParams, DataInvalidInput},
		{"file:///etc/passwd", CodeInvalidParams, DataInvalidInput},
		{"aibox://guides/v1/" + strings.Repeat("a", 65), CodeInvalidParams, DataInvalidInput},
		{"", CodeInvalidParams, DataInvalidInput},
	} {
		_, err := s.Read(c.uri, p)
		if err == nil {
			t.Errorf("%q: no error", c.uri)
			continue
		}
		if err.Code != c.code || err.DataCode != c.data {
			t.Errorf("%q: got %d/%s, want %d/%s", c.uri, err.Code, err.DataCode, c.code, c.data)
		}
	}
}

func TestReadSuccesses(t *testing.T) {
	s := fixtureStoreInMemory(t)
	p := ProductInfo{Context: "knowledge", Tools: []string{"get_template", "get_guide"}}
	read := func(uri string) []Content {
		t.Helper()
		c, err := s.Read(uri, p)
		if err != nil {
			t.Fatalf("%s: %v", uri, err)
		}
		return c
	}
	golden, _ := os.ReadFile(filepath.Join(fixtureStore, "golden/guide-alpha.md"))
	g := read("aibox://guides/v1/alpha")
	if len(g) != 1 || g[0].Text != string(golden) || g[0].MIMEType != MarkdownMIME || g[0].Meta["productVersion"] != "1.0.0-fixture" || g[0].Meta["storeVersion"] != "v1" {
		t.Fatalf("guide: %+v", g)
	}
	tpl := read("aibox://templates/v1/gamma")
	if len(tpl) != 2 || tpl[0].URI != "aibox://templates/v1/gamma/.devcontainer/devcontainer.json" || tpl[1].URI != "aibox://templates/v1/gamma/README.md" {
		t.Fatalf("template: %+v", tpl)
	}
	file := read("aibox://templates/v1/gamma/README.md")
	if file[0].Text != "# Gamma template\n" || file[0].MIMEType != MarkdownMIME || file[0].Meta["sha256"] != "sha256:deda08d5ca7086ad6f37d4144b6c8d9753d818b5a01198aa2ae6ddd76d7aeed3" {
		t.Fatalf("template file: %+v", file)
	}
	sch := read("aibox://schemas/v1/sample")
	rawMeta, _ := os.ReadFile(filepath.Join(fixtureStore, "golden/schema-sample.meta.json"))
	var meta SchemaMeta
	_ = json.Unmarshal(rawMeta, &meta)
	if sch[0].MIMEType != SchemaMIME || sch[0].Meta["sourceDigest"] != meta.SourceDigest {
		t.Fatalf("schema: %+v", sch)
	}
	// the product resource equals the fixture
	product := read(ProductURI)
	want, _ := os.ReadFile("../../docs/specs/operator-interface/v6/fixtures/knowledge/product.knowledge.json")
	var a, b map[string]any
	_ = json.Unmarshal(want, &a)
	_ = json.Unmarshal([]byte(product[0].Text), &b)
	if !reflect.DeepEqual(a, b) {
		t.Fatalf("product:\n got %v\nwant %v", b, a)
	}
	// indexes equal the goldens
	gi := read(GuideIndexURI)
	wantIndex, _ := os.ReadFile(filepath.Join(fixtureStore, "golden/guide-index.json"))
	if gi[0].Text != string(wantIndex) {
		t.Fatal("guide index differs from the golden")
	}
}

func TestToolResultsEqualTheKnowledgeFixtures(t *testing.T) {
	s := fixtureStoreInMemory(t)
	dir := "../../docs/specs/operator-interface/v6/fixtures/knowledge"
	cases := map[string]Result{
		"get-guide-ok.json":              s.GetGuide("alpha", ""),
		"get-guide-unknown-topic.json":   s.GetGuide("zeta", "v1"),
		"get-guide-unknown-version.json": s.GetGuide("alpha", "v2"),
		"get-template-ok.json":           s.GetTemplate("gamma", "v1"),
		"get-template-unknown.json":      s.GetTemplate("zeta", ""),
	}
	for name, got := range cases {
		raw, err := os.ReadFile(filepath.Join(dir, name))
		if err != nil {
			t.Fatal(err)
		}
		var want any
		_ = json.Unmarshal(raw, &want)
		gotJSON, _ := json.Marshal(got)
		var gotAny any
		_ = json.Unmarshal(gotJSON, &gotAny)
		if !reflect.DeepEqual(want, gotAny) {
			t.Errorf("%s:\n got %s\nwant %s", name, gotJSON, raw)
		}
	}
	// the tool text equals the resource text
	c, _ := s.Read("aibox://guides/v1/alpha", ProductInfo{})
	if s.GetGuide("alpha", "v1").Data.(GuideData).Text != c[0].Text {
		t.Fatal("get_guide text differs from the resource")
	}
}

func TestReadsTouchNoFile(t *testing.T) {
	// A store loaded from memory still answers after its sources are gone.
	s := fixtureStoreInMemory(t)
	if _, err := s.Read("aibox://guides/v1/alpha", ProductInfo{}); err != nil {
		t.Fatal(err)
	}
	if got := ResourceTemplates(); len(got) != 3 || got[0].URITemplate != "aibox://guides/v1/{topic}" || got[2].MIMEType != SchemaMIME {
		t.Fatalf("templates: %+v", got)
	}
}
