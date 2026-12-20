package knowledge

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"reflect"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"testing"

	"github.com/projectious-work/aibox/internal/doctor"
)

const repoRoot = "../.."

func repoFile(t *testing.T, rel string) string {
	t.Helper()
	raw, err := os.ReadFile(filepath.Join(repoRoot, filepath.FromSlash(rel)))
	if err != nil {
		t.Fatal(err)
	}
	return string(raw)
}

type guidanceSpec struct {
	Catalog struct {
		Guides    []GuideSource    `json:"guides"`
		Templates []TemplateSource `json:"templates"`
	} `json:"catalog"`
	TaskFacts map[string]struct {
		Files       []string `json:"files"`
		Actor       string   `json:"actor"`
		Activation  string   `json:"activation"`
		Validate    []string `json:"validate"`
		DoctorCodes []string `json:"doctorCodes"`
	} `json:"taskFacts"`
	Docs struct {
		RequiredStatements []string `json:"requiredStatements"`
	} `json:"docs"`
	Adaptation struct {
		Recipe []struct {
			ID     string `json:"id"`
			Marker string `json:"marker"`
		} `json:"recipe"`
	} `json:"adaptation"`
}

func loadGuidanceSpec(t *testing.T) guidanceSpec {
	t.Helper()
	var spec guidanceSpec
	readJSON(t, filepath.Join(repoRoot, "docs/specs/guidance/v1/interfaces.json"), &spec)
	return spec
}

func loadManifest(t *testing.T) Manifest {
	t.Helper()
	m, err := ParseManifest([]byte(repoFile(t, "internal/knowledge/store.source.json")))
	if err != nil {
		t.Fatal(err)
	}
	return m
}

func guideBody(t *testing.T, g GuideSource) string {
	t.Helper()
	body, err := Body([]byte(repoFile(t, g.Source)))
	if err != nil {
		t.Fatal(err)
	}
	return string(body)
}

// GD-002: the store source holds exactly the catalog of guidance@v1.
func TestStoreSourceIsTheCatalog(t *testing.T) {
	spec := loadGuidanceSpec(t)
	m := loadManifest(t)
	var golden struct {
		Guides    []GuideSource    `json:"guides"`
		Templates []TemplateSource `json:"templates"`
	}
	readJSON(t, filepath.Join(guidanceFixtures, "catalog.golden.json"), &golden)
	own := func(in []GuideSource) []GuideSource {
		out := append([]GuideSource(nil), in...)
		for i := range out {
			out[i].Sections = nil
		}
		return out
	}
	if !reflect.DeepEqual(own(m.Guides), golden.Guides) || !reflect.DeepEqual(own(spec.Catalog.Guides), golden.Guides) {
		t.Error("the guides of the store source differ from the catalog")
	}
	if !reflect.DeepEqual(m.Templates, golden.Templates) || !reflect.DeepEqual(spec.Catalog.Templates, golden.Templates) {
		t.Error("the templates of the store source differ from the catalog")
	}
	var shipped map[string]string
	for _, g := range m.Guides {
		if shipped == nil {
			shipped = map[string]string{}
		}
		shipped[g.ID] = g.Source
	}
	if len(shipped) != 14 || len(m.Templates) != 4 || len(m.Schemas) != 7 {
		t.Errorf("%d guides, %d templates, %d schemas", len(shipped), len(m.Templates), len(m.Schemas))
	}
}

// GD-010 to GD-013, GD-062: the pages hold the task facts, state the activation and list the doctor codes.
func TestGuidePagesHoldTheTaskFacts(t *testing.T) {
	spec := loadGuidanceSpec(t)
	m := loadManifest(t)
	registry := doctor.Registry()
	codes := map[string]bool{}
	for _, row := range registry {
		codes[row.Code] = true
	}
	for _, g := range m.Guides {
		body := guideBody(t, g)
		if g.ID == "processkit" {
			continue
		}
		facts, ok := spec.TaskFacts[g.ID]
		if !ok {
			// the retained guides of earlier phases carry no task facts (they keep their own text)
			continue
		}
		for _, file := range append(append([]string{}, facts.Files...), facts.Validate...) {
			if !strings.Contains(body, file) {
				t.Errorf("%s: the page lacks %q", g.ID, file)
			}
		}
		if facts.Activation != "none" && !strings.Contains(strings.ToLower(body), facts.Activation) {
			t.Errorf("%s: the page does not state the activation %q", g.ID, facts.Activation)
		}
		for _, code := range facts.DoctorCodes {
			if !codes[code] {
				t.Errorf("%s: %q is not a doctor code", g.ID, code)
			}
			if !strings.Contains(body, code) {
				t.Errorf("%s: the page does not list the doctor code %q", g.ID, code)
			}
		}
	}
	guides := map[string]string{}
	for _, g := range m.Guides {
		guides[g.ID] = guideBody(t, g)
	}
	for _, row := range registry {
		body, ok := guides[row.Guide]
		if !ok {
			t.Errorf("%s: the guide %q is not in the catalog", row.Code, row.Guide)
			continue
		}
		if !strings.Contains(body, row.Code) {
			t.Errorf("%s: the guide %s does not list it", row.Code, row.Guide)
		}
	}
	// themes separates the project default from the personal override and says why the override wins.
	themes := strings.ToLower(guides["themes"])
	for _, want := range []string{"project default", "personal override", "wins over the project default because"} {
		if !strings.Contains(themes, want) {
			t.Errorf("themes: the page lacks %q", want)
		}
	}
}

// GD-057: required statements and the links between features and adapt-feature.
func TestGuideRequiredStatements(t *testing.T) {
	spec := loadGuidanceSpec(t)
	adapt := guideBody(t, GuideSource{Source: "docs-site/content/docs/guides/adapt-feature.md"})
	for _, s := range spec.Docs.RequiredStatements[:3] {
		if !strings.Contains(adapt, s) {
			t.Errorf("adapt-feature lacks the statement %q", s)
		}
	}
	resources := repoFile(t, "docs-site/content/docs/interfaces/resources.md")
	for _, s := range spec.Docs.RequiredStatements[3:] {
		if !strings.Contains(resources, s) {
			t.Errorf("resources.md lacks the statement %q", s)
		}
	}
	features := guideBody(t, GuideSource{Source: "docs-site/content/docs/guides/features.md"})
	if !strings.Contains(features, "aibox://templates/v1/feature") || !strings.Contains(features, "adapt-feature") {
		t.Error("features does not name the template feature and the guide adapt-feature")
	}
}

var stopWords = map[string]bool{}

func init() {
	for _, w := range strings.Fields("a an and the of to in on for with how do i my is are it that this as at by be or from use using what which when") {
		stopWords[w] = true
	}
}

func words(text string) map[string]bool {
	out := map[string]bool{}
	for _, w := range regexp.MustCompile(`[a-z0-9]+`).FindAllString(strings.ToLower(text), -1) {
		if !stopWords[w] {
			out[w] = true
		}
	}
	return out
}

// rank is retrieval.ranker: lexical overlap of the words of the query with title and summary, ties by identifier.
func rank(query string, guides []GuideSource) []string {
	q := words(query)
	type scored struct {
		n  int
		id string
	}
	var all []scored
	for _, g := range guides {
		n := 0
		for w := range words(g.Title + " " + g.Summary) {
			if q[w] {
				n++
			}
		}
		all = append(all, scored{-n, g.ID})
	}
	sort.Slice(all, func(i, j int) bool {
		if all[i].n != all[j].n {
			return all[i].n < all[j].n
		}
		return all[i].id < all[j].id
	})
	ids := make([]string, len(all))
	for i, s := range all {
		ids[i] = s.id
	}
	return ids
}

// GD-014: the 22 queries rank the expected guide first, over the generated index.
func TestTaskQueriesRetrieveTheRecipe(t *testing.T) {
	var queries struct {
		Cases []struct {
			ID, Query, Expect string
			HeldOut           bool `json:"heldOut"`
		} `json:"cases"`
	}
	readJSON(t, filepath.Join(guidanceFixtures, "queries.json"), &queries)
	var golden map[string][]string
	readJSON(t, filepath.Join(guidanceFixtures, "queries.golden.json"), &golden)
	var index guideIndexDoc
	readJSON(t, "generated/guide-index.json", &index)
	var guides []GuideSource
	for _, topic := range index.Topics {
		guides = append(guides, GuideSource{ID: topic.ID, Title: topic.Title, Summary: topic.Summary})
	}
	if len(queries.Cases) != 22 {
		t.Fatalf("%d queries", len(queries.Cases))
	}
	held := 0
	for _, c := range queries.Cases {
		ranked := rank(c.Query, guides)
		if ranked[0] != c.Expect {
			t.Errorf("%s: %q ranks %s first, want %s", c.ID, c.Query, ranked[0], c.Expect)
		}
		if !reflect.DeepEqual(ranked[:3], golden[c.ID]) {
			t.Errorf("%s: the first three are %v, the golden has %v", c.ID, ranked[:3], golden[c.ID])
		}
		if c.HeldOut {
			held++
		}
	}
	if held != 8 {
		t.Errorf("%d held-out queries", held)
	}
}

// GD-011: the index describes at most 64 topics in at most 16384 bytes.
func TestGuideIndexIsTaskSized(t *testing.T) {
	raw, err := os.ReadFile("generated/guide-index.json")
	if err != nil {
		t.Fatal(err)
	}
	var shape struct {
		Topics int      `json:"topics"`
		IDs    []string `json:"ids"`
	}
	readJSON(t, filepath.Join(guidanceFixtures, "index-shape.golden.json"), &shape)
	var index guideIndexDoc
	if err := json.Unmarshal(raw, &index); err != nil {
		t.Fatal(err)
	}
	var ids []string
	for _, topic := range index.Topics {
		ids = append(ids, topic.ID)
		if topic.Bytes > GuideBodyMax {
			t.Errorf("%s has %d bytes", topic.ID, topic.Bytes)
		}
	}
	if len(raw) > IndexMax || len(ids) > 64 || len(ids) != shape.Topics || !reflect.DeepEqual(ids, shape.IDs) {
		t.Errorf("index %d bytes, topics %v", len(raw), ids)
	}
}

func sha(data []byte) string {
	sum := sha256.Sum256(data)
	return "sha256:" + hex.EncodeToString(sum[:])
}

// GD-041, GD-042: the template files are the fixtures, and lib/aibox-feature.sh is the source file.
func TestTemplatesAreTheFixtures(t *testing.T) {
	var manifest map[string]json.RawMessage
	readJSON(t, filepath.Join(guidanceFixtures, "templates/manifest.golden.json"), &manifest)
	for _, id := range []string{"feature", "local-feature"} {
		var want []struct {
			Path   string `json:"path"`
			Bytes  int    `json:"bytes"`
			SHA256 string `json:"sha256"`
		}
		if err := json.Unmarshal(manifest[id], &want); err != nil {
			t.Fatal(err)
		}
		dir := filepath.Join(repoRoot, "templates/knowledge", id)
		for _, w := range want {
			have, err := os.ReadFile(filepath.Join(dir, filepath.FromSlash(w.Path)))
			if err != nil || len(have) != w.Bytes || sha(have) != w.SHA256 {
				t.Errorf("%s/%s differs from the manifest golden", id, w.Path)
			}
			fixture, _ := os.ReadFile(filepath.Join(guidanceFixtures, "templates", id, filepath.FromSlash(w.Path)))
			if !bytes.Equal(have, fixture) {
				t.Errorf("%s/%s differs from the fixture", id, w.Path)
			}
		}
		var files []string
		_ = filepath.WalkDir(dir, func(path string, d os.DirEntry, err error) error {
			if err == nil && !d.IsDir() {
				rel, _ := filepath.Rel(dir, path)
				files = append(files, filepath.ToSlash(rel))
			}
			return nil
		})
		sort.Strings(files)
		var expected []string
		for _, w := range want {
			expected = append(expected, w.Path)
		}
		if id == "feature" {
			expected = append(expected, "lib/aibox-feature.sh")
		}
		sort.Strings(expected)
		if !reflect.DeepEqual(files, expected) {
			t.Errorf("%s holds %v, want %v", id, files, expected)
		}
	}
	copied, err := os.ReadFile(filepath.Join(repoRoot, "templates/knowledge/feature/lib/aibox-feature.sh"))
	if err != nil || !bytes.Equal(copied, []byte(repoFile(t, "features/lib/aibox-feature.sh"))) {
		t.Error("lib/aibox-feature.sh of the template differs from features/lib/aibox-feature.sh")
	}
	install := repoFile(t, "templates/knowledge/feature/install.sh")
	if !strings.Contains(install, strings.Repeat("0", 64)) || !strings.Contains(install, "lib/catalog.sh") || !strings.Contains(install, "lib/aibox-feature.sh") {
		t.Error("the feature template does not keep the placeholder digest and the two libraries")
	}
	var forbidden struct{}
	_ = forbidden
	for _, name := range []string{"customizations", "capAdd", "privileged", "securityOpt", "mounts", "containerEnv", "entrypoint", "init"} {
		if strings.Contains(repoFile(t, "templates/knowledge/feature/devcontainer-feature.json"), `"`+name+`"`) {
			t.Errorf("the template manifest holds the forbidden member %s", name)
		}
	}
}

// ---- the recipe of adapt-feature, followed literally

type tree map[string]string

func readTree(t *testing.T, root string) tree {
	t.Helper()
	out := tree{}
	err := filepath.WalkDir(root, func(path string, d os.DirEntry, err error) error {
		if err != nil || d.IsDir() {
			return err
		}
		rel, _ := filepath.Rel(root, path)
		raw, err := os.ReadFile(path)
		out[filepath.ToSlash(rel)] = string(raw)
		return err
	})
	if err != nil {
		t.Fatal(err)
	}
	return out
}

func versionKey(v string) [3]int {
	var k [3]int
	for i, part := range strings.SplitN(v, ".", 3) {
		k[i], _ = strconv.Atoi(regexp.MustCompile(`^\d+`).FindString(part))
	}
	return k
}

func sortVersions(vs []string) {
	sort.SliceStable(vs, func(i, j int) bool {
		a, b := versionKey(vs[i]), versionKey(vs[j])
		for n := range a {
			if a[n] != b[n] {
				return a[n] < b[n]
			}
		}
		return false
	})
}

func stepMarkers(t *testing.T, guide string) []string {
	t.Helper()
	section, ok := procedureSection(guide)
	if !ok {
		t.Fatal("the guide has no procedure")
	}
	var markers []string
	for _, line := range strings.Split(section, "\n") {
		if m := regexp.MustCompile(`^\d+\. \((R\d)\) `).FindStringSubmatch(line); m != nil {
			markers = append(markers, m[1])
		}
	}
	return markers
}

// applyRecipe follows the steps R1 to R5 of the guide, each only if the guide holds its marker.
func applyRecipe(source tree, id, version string, digests map[string]string, markers []string) tree {
	has := map[string]bool{}
	for _, m := range markers {
		has[m] = true
	}
	if !has["R1"] {
		return tree{}
	}
	out := tree{}
	for k, v := range source {
		out[k] = v
	}
	if has["R2"] {
		text := source["devcontainer-feature.json"]
		text = regexp.MustCompile(`"id": "[^"]*"`).ReplaceAllString(text, `"id": "`+id+`"`)
		text = regexp.MustCompile(`"name": "[^"]*"`).ReplaceAllString(text, `"name": "`+id+`"`)
		text = regexp.MustCompile(`(?s)("enum": \[)(.*?)(\n\s*\])`).ReplaceAllStringFunc(text, func(block string) string {
			m := regexp.MustCompile(`(?s)("enum": \[)(.*?)(\n\s*\])`).FindStringSubmatch(block)
			enum := regexp.MustCompile(`"([^"]*)"`).FindAllStringSubmatch(m[2], -1)
			var versions []string
			for _, e := range enum {
				versions = append(versions, e[1])
			}
			if !contains(versions, version) {
				versions = append(versions, version)
				sortVersions(versions)
			}
			var lines []string
			for _, v := range versions {
				lines = append(lines, `        "`+v+`"`)
			}
			return m[1] + "\n" + strings.Join(lines, ",\n") + "\n      ]"
		})
		out["devcontainer-feature.json"] = text
	}
	if has["R3"] {
		lines := strings.Split(source["lib/catalog.sh"], "\n")
		lines[0] = "# Owned by this project: a copy of an aibox Feature that the project maintains."
		for i, line := range lines {
			switch {
			case strings.HasPrefix(line, "AIBOX_FEATURE_ID="):
				lines[i] = "AIBOX_FEATURE_ID='local/" + id + "'"
			case strings.HasPrefix(line, "AIBOX_FEATURE_VERSIONS="):
				vs := strings.Fields(strings.Trim(strings.TrimPrefix(line, "AIBOX_FEATURE_VERSIONS="), "'"))
				if !contains(vs, version) {
					vs = append(vs, version)
					sortVersions(vs)
				}
				lines[i] = "AIBOX_FEATURE_VERSIONS='" + strings.Join(vs, " ") + "'"
			}
		}
		out["lib/catalog.sh"] = strings.Join(lines, "\n")
	}
	if has["R4"] {
		pin := regexp.MustCompile(`^\s*[0-9][^ ]*/(amd64|arm64)\) sha256=`)
		lines := strings.Split(source["install.sh"], "\n")
		first, last := -1, -1
		var block []string
		for i, line := range lines {
			if pin.MatchString(line) {
				if first < 0 {
					first = i
				}
				last = i
				block = append(block, line)
			}
		}
		for _, arch := range []string{"amd64", "arm64"} {
			block = append(block, fmt.Sprintf("  %s/%s) sha256=%s ;;", version, arch, digests[arch]))
		}
		sort.SliceStable(block, func(i, j int) bool {
			vi := versionKey(strings.SplitN(strings.TrimSpace(block[i]), "/", 2)[0])
			vj := versionKey(strings.SplitN(strings.TrimSpace(block[j]), "/", 2)[0])
			if vi != vj {
				for n := range vi {
					if vi[n] != vj[n] {
						return vi[n] < vj[n]
					}
				}
			}
			return strings.Contains(block[i], "/amd64)") && !strings.Contains(block[j], "/amd64)")
		})
		lines = append(append(append([]string{}, lines[:first]...), block...), lines[last+1:]...)
		out["install.sh"] = strings.Join(lines, "\n")
	}
	return out
}

func contains(list []string, s string) bool {
	for _, x := range list {
		if x == s {
			return true
		}
	}
	return false
}

// normalForm is adaptation.normalForm: the violations of the adapted tree against the source tree.
func normalForm(source, adapted tree, id, version string, digests map[string]string) []string {
	var bad []string
	if len(source) != len(adapted) {
		return []string{"file set differs"}
	}
	for p := range source {
		if _, ok := adapted[p]; !ok {
			return []string{"file set differs"}
		}
	}
	for p, text := range source {
		if p != "devcontainer-feature.json" && p != "lib/catalog.sh" && p != "install.sh" && adapted[p] != text {
			bad = append(bad, p+" changed")
		}
	}
	var ms, ma map[string]any
	_ = json.Unmarshal([]byte(source["devcontainer-feature.json"]), &ms)
	_ = json.Unmarshal([]byte(adapted["devcontainer-feature.json"]), &ma)
	enum := []string{}
	for _, e := range ms["options"].(map[string]any)["version"].(map[string]any)["enum"].([]any) {
		enum = append(enum, e.(string))
	}
	if !contains(enum, version) {
		enum = append(enum, version)
		sortVersions(enum)
	}
	ms["id"], ms["name"] = id, id
	list := make([]any, len(enum))
	for i, e := range enum {
		list[i] = e
	}
	ms["options"].(map[string]any)["version"].(map[string]any)["enum"] = list
	if !reflect.DeepEqual(ms, ma) {
		bad = append(bad, "manifest")
	}
	cs, ca := strings.Split(source["lib/catalog.sh"], "\n"), strings.Split(adapted["lib/catalog.sh"], "\n")
	if len(cs) != len(ca) {
		bad = append(bad, "catalog.sh line count")
	} else {
		if ca[0] == cs[0] || !strings.HasPrefix(ca[0], "# Owned by this project") {
			bad = append(bad, "catalog.sh header")
		}
		idSet, versionListed := false, false
		for i := 1; i < len(cs); i++ {
			switch {
			case cs[i] == ca[i]:
			case strings.HasPrefix(cs[i], "AIBOX_FEATURE_ID=") && ca[i] == "AIBOX_FEATURE_ID='local/"+id+"'":
				idSet = true
			case strings.HasPrefix(cs[i], "AIBOX_FEATURE_VERSIONS="):
				old := strings.Fields(strings.Trim(strings.TrimPrefix(cs[i], "AIBOX_FEATURE_VERSIONS="), "'"))
				if !contains(old, version) {
					old = append(old, version)
					sortVersions(old)
				}
				if ca[i] != "AIBOX_FEATURE_VERSIONS='"+strings.Join(old, " ")+"'" {
					bad = append(bad, "catalog.sh versions")
				}
				versionListed = true
			default:
				bad = append(bad, fmt.Sprintf("catalog.sh line %d", i+1))
			}
		}
		if !idSet {
			bad = append(bad, "catalog.sh id not set")
		}
		if !versionListed {
			bad = append(bad, "catalog.sh does not list the version")
		}
	}
	ls, la := strings.Split(source["install.sh"], "\n"), strings.Split(adapted["install.sh"], "\n")
	var added []string
	for _, line := range la {
		if !contains(ls, line) {
			added = append(added, line)
		}
	}
	want := []string{fmt.Sprintf("  %s/amd64) sha256=%s ;;", version, digests["amd64"]), fmt.Sprintf("  %s/arm64) sha256=%s ;;", version, digests["arm64"])}
	sort.Strings(added)
	sort.Strings(want)
	if !reflect.DeepEqual(added, want) {
		bad = append(bad, "install.sh differs by more than the two pin lines")
	}
	for _, line := range ls {
		if !contains(la, line) {
			bad = append(bad, "install.sh lost a line")
			break
		}
	}
	return bad
}

// GD-050 to GD-053: the guide holds R1 to R8 in order; applying its steps gives the golden on the snapshot and the
// normal form on the live exemplar; the omission of a step is detected.
func TestAdaptFeatureRecipeFollowedLiterally(t *testing.T) {
	spec := loadGuidanceSpec(t)
	guide := guideBody(t, GuideSource{Source: "docs-site/content/docs/guides/adapt-feature.md"})
	markers := stepMarkers(t, guide)
	var want []string
	for _, step := range spec.Adaptation.Recipe {
		want = append(want, step.ID)
	}
	if !reflect.DeepEqual(markers, want) {
		t.Fatalf("the guide steps are %v, want %v", markers, want)
	}
	var params struct{ NewID, Version string }
	var recipe struct {
		NewID   string            `json:"newId"`
		Version string            `json:"version"`
		Digests map[string]string `json:"digests"`
	}
	readJSON(t, filepath.Join(guidanceFixtures, "adapt/recipe.golden.json"), &recipe)
	params.NewID, params.Version = recipe.NewID, recipe.Version
	snapshot := readTree(t, filepath.Join(guidanceFixtures, "adapt/source"))
	adapted := readTree(t, filepath.Join(guidanceFixtures, "adapt/adapted"))
	got := applyRecipe(snapshot, params.NewID, params.Version, recipe.Digests, markers)
	if !reflect.DeepEqual(got, adapted) {
		for p := range adapted {
			if got[p] != adapted[p] {
				t.Errorf("%s differs from fixtures/adapt/adapted", p)
			}
		}
	}
	if bad := normalForm(snapshot, got, params.NewID, params.Version, recipe.Digests); len(bad) != 0 {
		t.Errorf("the snapshot is not in normal form: %v", bad)
	}
	// the live exemplar with a version that it does not list
	live := readTree(t, filepath.Join(repoRoot, "features/src/kubernetes/k9s"))
	if _, ok := live["lib/aibox-feature.sh"]; !ok {
		t.Fatal("the exemplar has no lib/aibox-feature.sh")
	}
	digests := map[string]string{"amd64": sha([]byte("amd64 99.0.0"))[7:], "arm64": sha([]byte("arm64 99.0.0"))[7:]}
	snapshotCopy := tree{}
	for k, v := range live {
		snapshotCopy[k] = v
	}
	result := applyRecipe(live, params.NewID, "99.0.0", digests, markers)
	if bad := normalForm(live, result, params.NewID, "99.0.0", digests); len(bad) != 0 {
		t.Errorf("the live exemplar adaptation is not in normal form: %v", bad)
	}
	if !reflect.DeepEqual(live, snapshotCopy) {
		t.Error("the recipe changed the exemplar tree")
	}
	// every omission of R1 to R4 is detected, so that removing a step from the guide fails the test
	for _, omitted := range []string{"R1", "R2", "R3", "R4"} {
		var rest []string
		for _, m := range markers {
			if m != omitted {
				rest = append(rest, m)
			}
		}
		variant := applyRecipe(snapshot, params.NewID, params.Version, recipe.Digests, rest)
		if len(normalForm(snapshot, variant, params.NewID, params.Version, recipe.Digests)) == 0 {
			t.Errorf("the omission of %s is not detected", omitted)
		}
	}
}

// DR-030: the generated registry table and the table of reasons of the finding reference are the registry.
func TestFindingReferenceTablesAreTheRegistry(t *testing.T) {
	page := repoFile(t, "docs-site/content/docs/doctor/findings.md")
	between := func(name string) string {
		a := strings.Index(page, "<!-- "+name+":begin -->\n")
		b := strings.Index(page, "<!-- "+name+":end -->")
		if a < 0 || b < a {
			t.Fatalf("no %s markers", name)
		}
		return page[a+len("<!-- "+name+":begin -->\n") : b]
	}
	golden := repoFile(t, "docs/specs/doctor/v1/fixtures/reference-table.golden.md")
	if between("registry-table") != golden {
		t.Error("the registry table differs from fixtures/reference-table.golden.md")
	}
	var computed strings.Builder
	computed.WriteString("| Code | Severity | Context | Exit when failed | Guide |\n|---|---|---|---|---|\n")
	var reasons strings.Builder
	reasons.WriteString("| Code | Reason | Status | Sentence |\n|---|---|---|---|\n")
	for _, row := range doctor.Registry() {
		exit := "none"
		if row.Exit != 0 {
			exit = strconv.Itoa(row.Exit)
		}
		fmt.Fprintf(&computed, "| `%s` | %s | %s | %s | `%s` |\n", row.Code, row.Severity, strings.Join(row.Scopes, ", "), exit, row.Guide)
		for _, r := range row.Reasons {
			sentence := r.Message[strings.Index(r.Message, "] ")+2:]
			fmt.Fprintf(&reasons, "| `%s` | `%s` | %s | %s |\n", row.Code, r.Name, r.Status, sentence)
		}
	}
	if computed.String() != golden {
		t.Error("the registry of the product differs from the reference table")
	}
	if between("reasons-table") != reasons.String() {
		t.Error("the table of reasons differs from the registry")
	}
}
