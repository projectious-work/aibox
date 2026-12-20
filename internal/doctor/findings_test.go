package doctor

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"testing"
	"time"
)

// memProject is a project of files held in memory; a directory is a prefix of a file name.
type memProject map[string]string

func (m memProject) Read(rel string) ([]byte, error) {
	if s, ok := m[rel]; ok {
		return []byte(s), nil
	}
	if k, _ := m.Stat(rel); k == KindDir {
		return nil, ErrNotRegular
	}
	return nil, ErrNotExist
}
func (m memProject) Stat(rel string) (Kind, error) {
	if _, ok := m[rel]; ok {
		return KindFile, nil
	}
	for name := range m {
		if strings.HasPrefix(name, rel+"/") {
			return KindDir, nil
		}
	}
	return KindNone, ErrNotExist
}
func (m memProject) Lexists(rel string) bool { k, _ := m.Stat(rel); return k != KindNone }

// plainFacts are the facts of a host shell that has nothing to say.
type plainFacts struct{ caseFacts }

func (plainFacts) Now() time.Time           { return time.Date(2026, 12, 13, 12, 0, 0, 0, time.UTC) }
func (plainFacts) OwnContainer([]byte) bool { return true }

func findings(t *testing.T, req Request, p Project) map[string][]Finding {
	t.Helper()
	got := map[string][]Finding{}
	for _, f := range Run(req, p, plainFacts{}).Data.Findings {
		got[f.Code] = append(got[f.Code], f)
	}
	return got
}

func definition(features ...string) string {
	var parts []string
	for _, f := range features {
		parts = append(parts, fmt.Sprintf("%q: {}", f))
	}
	return "{\"features\": {" + strings.Join(parts, ",") + "}}"
}

const dc = ".devcontainer/"

// F1: a ladder of Features that each depend on the next two has fib(n) paths; the search visits each Feature once.
func TestDependencySearchIsLinear(t *testing.T) {
	const n = 60
	p := memProject{}
	var refs []string
	for i := 0; i < n; i++ {
		refs = append(refs, fmt.Sprintf("./f%02d", i))
		deps := ""
		if i+2 < n {
			deps = fmt.Sprintf(`"./f%02d": {}, "./f%02d": {}`, i+1, i+2)
		} else if i+1 < n {
			deps = fmt.Sprintf(`"./f%02d": {}`, i+1)
		}
		p[fmt.Sprintf("%sf%02d/devcontainer-feature.json", dc, i)] = fmt.Sprintf(`{"id":"f%02d","version":"1","dependsOn":{%s}}`, i, deps)
	}
	p[dc+"devcontainer.json"] = definition(refs...)
	done := make(chan map[string][]Finding, 1)
	go func() { done <- findings(t, Request{Context: ContextLocal, Offline: true}, p) }()
	select {
	case got := <-done:
		if f := got["feature.dependencies"]; len(f) != 1 || f[0].Status != Passed {
			t.Fatalf("%+v", f)
		}
	case <-time.After(5 * time.Second):
		t.Fatal("the dependency search is not linear")
	}
}

func TestCyclesAreReportedWhereTheyAreReached(t *testing.T) {
	p := memProject{
		dc + "devcontainer.json":              definition("./a", "./b", "./c", "./d", "./self"),
		dc + "a/devcontainer-feature.json":    `{"id":"a","version":"1","dependsOn":{"./b":{}}}`,
		dc + "b/devcontainer-feature.json":    `{"id":"b","version":"1","dependsOn":{"./a":{}}}`,
		dc + "c/devcontainer-feature.json":    `{"id":"c","version":"1","dependsOn":{"./a":{}}}`,
		dc + "d/devcontainer-feature.json":    `{"id":"d","version":"1"}`,
		dc + "self/devcontainer-feature.json": `{"id":"self","version":"1","dependsOn":{"./self":{}}}`,
	}
	var refs []string
	for _, f := range findings(t, Request{Context: ContextLocal, Offline: true}, p)["feature.dependencies"] {
		refs = append(refs, f.Message)
	}
	sort.Strings(refs)
	want := []string{"./a", "./b", "./c", "./self"}
	if len(refs) != len(want) {
		t.Fatalf("%v", refs)
	}
	for i, w := range want {
		if !strings.Contains(refs[i], "[cycle]") || !strings.Contains(refs[i], w+" ") {
			t.Fatalf("%v", refs)
		}
	}
}

// F5: a reference that was not compared is skipped with the true reason, never passed.
func TestLockCurrentNeverPassesWithoutAComparison(t *testing.T) {
	const ref = "ghcr.io/example/feat/tool:1"
	req := Request{Context: ContextOperator, Offline: false}
	cases := map[string]struct {
		files map[string]string
		want  string
	}{
		"no registry reference": {map[string]string{dc + "devcontainer.json": `{}`}, "[not_applicable]"},
		"no lock file":          {map[string]string{dc + "devcontainer.json": definition(ref)}, "[prerequisite_failed]"},
		"entry without resolved": {map[string]string{dc + "devcontainer.json": definition(ref),
			dc + "devcontainer-lock.json": `{"features":{"` + ref + `":{"version":"1"}}}`}, "[prerequisite_failed]"},
		"no tag or digest": {map[string]string{dc + "devcontainer.json": definition("ghcr.io/example/feat/tool"),
			dc + "devcontainer-lock.json": `{"features":{}}`}, "[not_applicable]"},
	}
	for name, c := range cases {
		got := findings(t, req, memProject(c.files))["feature.lock-current"]
		if len(got) == 0 || got[0].Status == Passed || !strings.HasPrefix(got[0].Message, c.want) {
			t.Errorf("%s: %+v", name, got)
		}
	}
}

func TestLockEntryWithoutResolvedIsMalformed(t *testing.T) {
	const ref = "ghcr.io/example/feat/tool:1"
	p := memProject{dc + "devcontainer.json": definition(ref), dc + "devcontainer-lock.json": `{"features":{"` + ref + `":{"version":"1"}}}`}
	got := findings(t, Request{Context: ContextLocal, Offline: true}, p)["feature.lock"]
	if len(got) != 1 || !strings.HasPrefix(got[0].Message, "[lock_malformed]") {
		t.Fatalf("%+v", got)
	}
}

// F18: a reference with a . or .. path segment is not valid.
func TestDottedReferencesAreInvalid(t *testing.T) {
	var refs []string
	for _, ref := range []string{"ghcr.io/a/../b:1", "ghcr.io/./a/b:1", "ghcr.io/a/b/..:1"} {
		refs = append(refs, ref)
	}
	p := memProject{dc + "devcontainer.json": definition(refs...)}
	got := findings(t, Request{Context: ContextLocal, Offline: true}, p)["feature.reference"]
	if len(got) != len(refs) {
		t.Fatalf("%+v", got)
	}
	for _, f := range got {
		if !strings.HasPrefix(f.Message, "[invalid_reference]") {
			t.Fatalf("%+v", f)
		}
	}
}

// F18: the manifest of a local Feature is read as JSON with comments.
func TestManifestWithCommentsIsValid(t *testing.T) {
	p := memProject{dc + "devcontainer.json": definition("./a"),
		dc + "a/devcontainer-feature.json": "{\n // the id\n \"id\": \"a\", /* c */ \"version\": \"1\",\n}"}
	got := findings(t, Request{Context: ContextLocal, Offline: true}, p)["feature.manifest"]
	if len(got) != 1 || got[0].Status != Passed {
		t.Fatalf("%+v", got)
	}
}

// F12/F11: a manifest that cannot be examined leaves the checks that need it skipped, not passed.
func TestUnexaminedManifestIsNotPassed(t *testing.T) {
	p := memProject{dc + "devcontainer.json": definition("./a"),
		dc + "a/devcontainer-feature.json": `{"id": `, dc + "a/lib/catalog.sh": "AIBOX_FEATURE_VERSIONS='1'\n"}
	got := findings(t, Request{Context: ContextLocal, Offline: true}, p)
	for _, code := range []string{"feature.dependencies", "feature.adaptation", "feature.ownership"} {
		if f := got[code]; len(f) != 1 || f[0].Status != Skipped || !strings.HasPrefix(f[0].Message, "[prerequisite_failed]") {
			t.Errorf("%s: %+v", code, f)
		}
	}
}

// F12: an unreadable catalog is a probe that failed, not a Feature without a catalog.
type failingProject struct {
	memProject
	fail map[string]error
}

func (f failingProject) Read(rel string) ([]byte, error) {
	if err := f.fail[rel]; err != nil {
		return nil, err
	}
	return f.memProject.Read(rel)
}

func TestUnreadableCatalogAndBudgetAreUnavailable(t *testing.T) {
	for _, bound := range []error{ErrTooLarge, ErrBudget, ErrNotRegular} {
		p := failingProject{memProject{dc + "devcontainer.json": definition("./a"),
			dc + "a/devcontainer-feature.json": `{"id":"a","version":"1"}`,
			dc + "a/lib/catalog.sh":            "AIBOX_FEATURE_VERSIONS='1'\n"},
			map[string]error{dc + "a/lib/catalog.sh": bound}}
		got := findings(t, Request{Context: ContextLocal, Offline: true}, p)
		for _, code := range []string{"feature.adaptation", "feature.ownership"} {
			if f := got[code]; len(f) != 1 || f[0].Status != Unavailable || !strings.HasPrefix(f[0].Message, "[probe_failed]") {
				t.Errorf("%v %s: %+v", bound, code, f)
			}
		}
	}
	// the install script above the bound: the digests were not looked at
	p := failingProject{memProject{dc + "devcontainer.json": definition("./a"),
		dc + "a/devcontainer-feature.json": `{"id":"a","version":"1","options":{"version":{"type":"string","enum":["1"],"default":"1"}}}`,
		dc + "a/lib/catalog.sh":            "AIBOX_FEATURE_VERSIONS='1'\nAIBOX_FEATURE_DEFAULT_VERSION='1'\nAIBOX_FEATURE_TARGETS='x:y:z:amd64:w'\n",
		dc + "a/install.sh":                ""}, map[string]error{dc + "a/install.sh": ErrTooLarge}}
	if f := findings(t, Request{Context: ContextLocal, Offline: true}, p)["feature.adaptation"]; len(f) != 1 || f[0].Status != Unavailable {
		t.Fatalf("%+v", f)
	}
}

// F14: the legacy members of the top level and a context that leaves the project.
func TestBuildInputsEdges(t *testing.T) {
	p := memProject{dc + "devcontainer.json": `{"dockerFile":"Nope","context":"..","build":{"context":"../.."}}`}
	got := findings(t, Request{Context: ContextLocal, Offline: true}, outsideProject{p})["project.build-inputs"]
	var reasons []string
	for _, f := range got {
		reasons = append(reasons, strings.SplitN(f.Message, "]", 2)[0]+" "+f.Path)
	}
	want := []string{"[missing_context " + dc + "devcontainer.json#build.context", "[missing_context " + dc + "devcontainer.json#context", "[missing_dockerfile " + dc + "devcontainer.json#dockerFile"}
	if strings.Join(reasons, "|") != strings.Join(want, "|") {
		t.Fatalf("%q", reasons)
	}
}

// outsideProject answers ErrEscape for a path above the project.
type outsideProject struct{ memProject }

func (o outsideProject) Stat(rel string) (Kind, error) {
	if rel == "." || rel == ".." || strings.HasPrefix(rel, "../") {
		return KindNone, ErrEscape
	}
	return o.memProject.Stat(rel)
}

// F13: the alias src of a mount, and a dangling link, are examined.
type danglingProject struct{ memProject }

func (d danglingProject) Stat(rel string) (Kind, error) {
	if rel == "link" {
		return KindNone, ErrDangling
	}
	return d.memProject.Stat(rel)
}

func TestMountSourcesAliasAndDanglingLink(t *testing.T) {
	p := danglingProject{memProject{dc + "devcontainer.json": `{"mounts":["type=bind,src=${localWorkspaceFolder}/gone,target=/a",
		"type=bind,source=${localWorkspaceFolder}/link,target=/b", {"type":"bind","src":"${localWorkspaceFolder}/gone2","target":"/c"},
		"type=bind,source=${localWorkspaceFolder}/there,target=/d"]}`, "there/x": "x"}}
	got := findings(t, Request{Context: ContextLocal, Offline: true}, p)["assets.mount-sources"]
	var names []string
	for _, f := range got {
		names = append(names, f.Message)
	}
	if len(got) != 3 {
		t.Fatalf("%q", names)
	}
	for i, w := range []string{"gone ", "gone2 ", "link "} {
		if !strings.Contains(got[i].Message, w) {
			t.Fatalf("%q", names)
		}
	}
}

// F7: a control character never reaches a path; the path is replaced as a whole.
func TestControlCharacterInAPath(t *testing.T) {
	for _, bad := range []string{"a\x1b[31mb", "a\u202eb", "a\u200bb", "a\x7fb"} {
		if got := safePath(bad); got != "<invalid>" {
			t.Errorf("%q -> %q", bad, got)
		}
	}
	if safePath(".devcontainer/devcontainer.json#features") != ".devcontainer/devcontainer.json#features" || safePath("ü/ä") != "ü/ä" {
		t.Fatal("a path was replaced")
	}
}

// F6/F15 (core): a metric that cannot be read is unavailable, never 0.
type pressureFacts struct {
	plainFacts
	cg Cgroup
}

func (p pressureFacts) InContainer() bool      { return true }
func (p pressureFacts) Cgroup() (Cgroup, bool) { return p.cg, true }

func TestUnreadMetricIsUnavailable(t *testing.T) {
	def := `{"customizations":{"aibox":{"diagnostics":{"oom_kill_warn":1}}}}`
	for _, cg := range []Cgroup{{MemoryMiB: 10, OOMKills: Unread, Processes: 1}} {
		res := Run(Request{Context: ContextLocal, Offline: true, Checks: []string{"diagnostics.resource-pressure"}}, memProject{dc + "devcontainer.json": def}, pressureFacts{cg: cg})
		f := res.Data.Findings
		if len(f) != 1 || f[0].Status != Unavailable || res.Data.Complete {
			t.Fatalf("%+v", f)
		}
	}
	// an unread metric of a threshold that is not configured does not matter
	res := Run(Request{Context: ContextLocal, Offline: true, Checks: []string{"diagnostics.resource-pressure"}}, memProject{dc + "devcontainer.json": def},
		pressureFacts{cg: Cgroup{MemoryMiB: Unread, OOMKills: 0, Processes: Unread}})
	if f := res.Data.Findings; len(f) != 1 || f[0].Status != Passed {
		t.Fatalf("%+v", f)
	}
}

// m04/m09: the threshold is reached at its value, and a threshold of 0 is off.
func TestThresholdEdges(t *testing.T) {
	run := func(th, use int64) Finding {
		def := fmt.Sprintf(`{"customizations":{"aibox":{"diagnostics":{"process_count_warn":%d}}}}`, th)
		res := Run(Request{Context: ContextLocal, Offline: true, Checks: []string{"diagnostics.resource-pressure"}}, memProject{dc + "devcontainer.json": def},
			pressureFacts{cg: Cgroup{MemoryMiB: 1, OOMKills: 0, Processes: use}})
		return res.Data.Findings[0]
	}
	if f := run(5, 5); f.Status != Failed {
		t.Errorf("at the threshold: %+v", f)
	}
	if f := run(5, 4); f.Status != Passed {
		t.Errorf("below: %+v", f)
	}
	if f := run(0, 100); f.Status != Skipped {
		t.Errorf("threshold 0: %+v", f)
	}
}

// F8: feature.installed is judged only in the container of the project and only where a record is defined.
type installedFacts struct {
	pressureFacts
	own bool
}

func (i installedFacts) OwnContainer([]byte) bool   { return i.own }
func (installedFacts) InstalledFeature(string) bool { return false }

func TestInstalledOnlyWhereTheRecordIsDefined(t *testing.T) {
	p := memProject{
		dc + "devcontainer.json":                 definition("./with", "./without", "ghcr.io/projectious-work/aibox-features/zig/zig:1"),
		dc + "with/devcontainer-feature.json":    `{"id":"with","version":"1"}`,
		dc + "with/lib/aibox-feature.sh":         "",
		dc + "without/devcontainer-feature.json": `{"id":"without","version":"1"}`,
	}
	run := func(own bool) []Finding {
		res := Run(Request{Context: ContextLocal, Offline: true, Checks: []string{"feature.installed"}}, p, installedFacts{own: own})
		return res.Data.Findings
	}
	got := run(true)
	var subjects []string
	for _, f := range got {
		if f.Status != Failed {
			t.Fatalf("%+v", got)
		}
		subjects = append(subjects, f.Message)
	}
	if len(got) != 2 || !strings.Contains(subjects[0], "local/with ") || !strings.Contains(subjects[1], "zig/zig ") {
		t.Fatalf("%q", subjects)
	}
	if f := run(false); len(f) != 1 || f[0].Status != Skipped || !strings.HasPrefix(f[0].Message, "[not_applicable]") {
		t.Fatalf("%+v", f)
	}
}

// m11: a reference pinned by digest whose lock entry names another digest is digest_mismatch.
func TestPinnedDigestThatTheLockDoesNotHold(t *testing.T) {
	pinned := "ghcr.io/example/feat/tool@sha256:" + strings.Repeat("a", 64)
	resolved := func(digest string) string {
		return `{"features":{"` + pinned + `":{"version":"1","resolved":"ghcr.io/example/feat/tool@sha256:` + digest + `","integrity":"sha256:` + digest + `"}}}`
	}
	for name, c := range map[string]struct {
		lock string
		want string
	}{"same": {resolved(strings.Repeat("a", 64)), "passed"}, "other": {resolved(strings.Repeat("b", 64)), "digest_mismatch"}} {
		p := memProject{dc + "devcontainer.json": definition(pinned), dc + "devcontainer-lock.json": c.lock}
		got := findings(t, Request{Context: ContextLocal, Offline: true}, p)["feature.lock"]
		switch {
		case len(got) != 1:
			t.Errorf("%s: %+v", name, got)
		case c.want == "passed" && got[0].Status != Passed:
			t.Errorf("%s: %+v", name, got)
		case c.want != "passed" && (got[0].Status != Failed || !strings.HasPrefix(got[0].Message, "["+c.want+"]")):
			t.Errorf("%s: want %s: %+v", name, c.want, got)
		}
	}
}

// m06: a Feature directory that is a link out of the project is local_escape, a missing one is local_missing.
func TestLocalFeatureLinkOutOfTheProject(t *testing.T) {
	parent := canonical(t)
	root := filepath.Join(parent, "p")
	outside := filepath.Join(parent, "outside")
	for _, d := range []string{filepath.Join(root, ".devcontainer", "features"), outside} {
		if err := os.MkdirAll(d, 0o755); err != nil {
			t.Fatal(err)
		}
	}
	if err := os.Symlink(outside, filepath.Join(root, ".devcontainer", "features", "escape")); err != nil {
		t.Fatal(err)
	}
	def := `{"features":{"./features/escape":{},"./features/absent":{},"../outside":{}}}`
	if err := os.WriteFile(filepath.Join(root, ".devcontainer", "devcontainer.json"), []byte(def), 0o644); err != nil {
		t.Fatal(err)
	}
	want := map[string]string{"./features/escape": "[local_escape", "./features/absent": "[local_missing", "../outside": "[local_escape"}
	for ref, reason := range want {
		found := false
		for _, f := range Run(Request{Context: ContextLocal, Offline: true, Checks: []string{"feature.reference"}}, NewOSProject(root), plainFacts{}).Data.Findings {
			if strings.Contains(f.Message, ref+" ") && strings.HasPrefix(f.Message, reason+"]") {
				found = true
			}
		}
		if !found {
			t.Errorf("%s: want %s", ref, reason)
		}
	}
}

// m15, m16: the customization schema is enforced to the letter: a duplicate in harnesses.order and a negative
// minimum are the first errors, at the member that holds them.
func TestCustomizationSchemaUniqueItemsAndMinimum(t *testing.T) {
	const title = `{"schemaVersion":"1","workspace":{"tmux":{"title":`
	for name, c := range map[string]struct{ value, want string }{
		"duplicate":    {`{"schemaVersion":"1","harnesses":{"order":["a","a"]}}`, "customizations.aibox.harnesses.order"},
		"distinct":     {`{"schemaVersion":"1","harnesses":{"order":["a","b"]}}`, ""},
		"negative":     {title + `{"max-length":-1}}}}`, "customizations.aibox.workspace.tmux.title.max-length"},
		"zero":         {title + `{"max-length":0}}}}`, ""},
		"negative ttl": {title + `{"done-ttl-seconds":-1}}}}`, "customizations.aibox.workspace.tmux.title.done-ttl-seconds"},
	} {
		var v any
		if err := json.Unmarshal([]byte(c.value), &v); err != nil {
			t.Fatal(err)
		}
		if got := firstCustomizationError(v); got != c.want {
			t.Errorf("%s: %q, want %q", name, got, c.want)
		}
	}
}
