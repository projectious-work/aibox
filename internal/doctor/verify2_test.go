package doctor

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"testing"
	"time"
)

// within fails the test where the checks of a hostile project take longer than a linear search needs.
func within(t *testing.T, limit time.Duration, req Request, p Project) map[string][]Finding {
	t.Helper()
	done := make(chan map[string][]Finding, 1)
	go func() { done <- findings(t, req, p) }()
	select {
	case got := <-done:
		return got
	case <-time.After(limit):
		t.Fatalf("the checks took more than %s", limit)
		return nil
	}
}

func one(t *testing.T, got map[string][]Finding, code, status, reason string) {
	t.Helper()
	if f := got[code]; len(f) != 1 || f[0].Status != status || f[0].Reason() != reason {
		t.Errorf("%s: %+v, want one finding %s %s", code, f, status, reason)
	}
}

var local = Request{Context: ContextLocal, Offline: true}

// linear is the limit of the size tests: a linear check takes well under a second, also under -race; comparing every pair takes minutes.
const linear = 20 * time.Second

// DR-053: an array with uniqueItems is project input of up to 1 MiB; comparing every pair took half an hour.
func TestUniqueItemsIsLinear(t *testing.T) {
	var names []string
	for i := 0; i < 80000; i++ {
		names = append(names, fmt.Sprintf(`"%x"`, i))
	}
	text := `{"customizations":{"aibox":{"schemaVersion":"1","harnesses":{"order":[%s]}}}}`
	p := memProject{dc + "devcontainer.json": fmt.Sprintf(text, strings.Join(names, ","))}
	one(t, within(t, linear, local, p), "customization.schema", Passed, "ok")
	p[dc+"devcontainer.json"] = fmt.Sprintf(text, strings.Join(append(names, names[0]), ","))
	one(t, within(t, linear, local, p), "customization.schema", Failed, "invalid")
}

// DR-053: the versions of lib/catalog.sh times its targets.
func TestAdaptationIsLinear(t *testing.T) {
	var versions, quoted, targets []string
	for i := 100; i < 60000; i++ {
		versions = append(versions, fmt.Sprint(i))
		quoted = append(quoted, fmt.Sprintf("%q", fmt.Sprint(i)))
	}
	for i := 0; i < 30000; i++ {
		targets = append(targets, fmt.Sprintf(":::a%d:", i))
	}
	p := memProject{
		dc + "devcontainer.json":           definition("./a"),
		dc + "a/devcontainer-feature.json": `{"id":"a","version":"1","options":{"version":{"type":"string","enum":[` + strings.Join(quoted, ",") + `]}}}`,
		dc + "a/lib/catalog.sh":            "AIBOX_FEATURE_VERSIONS='" + strings.Join(versions, " ") + "'\nAIBOX_FEATURE_DEFAULT_VERSION='100'\nAIBOX_FEATURE_TARGETS='" + strings.Join(targets, " ") + "'\n",
	}
	one(t, within(t, linear, local, p), "feature.adaptation", Failed, "digest_missing")
}

// DR-053: a long value against a long enum.
func TestEnumSearchIsLinear(t *testing.T) {
	p := memProject{
		dc + "devcontainer.json":           `{"features":{"./a":{"o":"` + strings.Repeat("x", 700000) + `"}}}`,
		dc + "a/devcontainer-feature.json": `{"id":"a","version":"1","options":{"o":{"type":"string","enum":[` + strings.Repeat(`"a",`, 100000) + `"b"]}}}`,
	}
	one(t, within(t, linear, local, p), "feature.options", Failed, "value_outside_enum")
}

// slowProject answers each Stat after a millisecond (a long chain of links) and counts them.
type slowProject struct {
	memProject
	stats *int
}

func (s slowProject) Stat(rel string) (Kind, error) {
	*s.stats++
	time.Sleep(time.Millisecond)
	return s.memProject.Stat(rel)
}

// DR-044: a run does no work after its answer, inside a check too, and gives no finding that it did not look for.
func TestNoWorkAfterTheLimit(t *testing.T) {
	mounts := strings.Repeat(`"source=${localWorkspaceFolder}/data,target=/a",`, 20000)
	stats := 0
	p := slowProject{memProject{dc + "devcontainer.json": `{"mounts":[` + strings.TrimSuffix(mounts, ",") + `]}`, "data/x": ""}, &stats}
	for _, where := range []string{ContextLocal, ContextOperator} {
		stats = 0
		ctx, cancel := context.WithTimeout(context.Background(), 50*time.Millisecond)
		started := time.Now()
		result := Run(Request{Ctx: ctx, Context: where, Offline: true}, p, plainFacts{})
		cancel()
		if took := time.Since(started); took > 2*time.Second || stats > 200 || len(result.Data.Findings) != 0 {
			t.Errorf("%s: %s, %d reads, %d findings", where, took, stats, len(result.Data.Findings))
		}
	}
}

// DR-053: the references after the 64th were not looked at; no check that needs them is passed.
func TestReferencesOverTheBoundAreNotPassed(t *testing.T) {
	p := memProject{}
	var refs []string
	for i := 0; i < 64; i++ {
		refs = append(refs, fmt.Sprintf("./a%02d", i))
		p[fmt.Sprintf("%sa%02d/devcontainer-feature.json", dc, i)] = fmt.Sprintf(`{"id":"a%02d","version":"1"}`, i)
	}
	p[dc+"zz/devcontainer-feature.json"] = "broken"
	p[dc+"devcontainer.json"] = definition(refs...)
	one(t, findings(t, local, p), "feature.manifest", Passed, "ok")
	p[dc+"devcontainer.json"] = definition(append(refs, "./zz")...)
	got := findings(t, local, p)
	for _, code := range []string{"feature.reference", "feature.manifest", "feature.options", "feature.dependencies", "feature.adaptation", "feature.ownership", "feature.lock"} {
		one(t, got, code, Unavailable, "probe_failed")
	}
}

// unseenProject cannot examine one path.
type unseenProject struct {
	memProject
	path string
	err  error
}

func (u unseenProject) Stat(rel string) (Kind, error) {
	if rel == u.path {
		return KindNone, u.err
	}
	return u.memProject.Stat(rel)
}

// DR-022: a path that could not be examined is neither healthy nor missing.
func TestPathThatWasNotSeen(t *testing.T) {
	denied := errors.New("permission denied")
	for _, err := range []error{denied, ErrEscape} {
		p := unseenProject{memProject{dc + "devcontainer.json": `{"mounts":["source=${localWorkspaceFolder}/m,target=/a"]}`}, "m", err}
		one(t, findings(t, local, p), "assets.mount-sources", Unavailable, "probe_failed")
		for member, reason := range map[string]string{"build\":{\"dockerfile\":\"x\"},\"a": "missing_dockerfile", "dockerComposeFile\":\"x\",\"a": "missing_compose"} {
			p = unseenProject{memProject{dc + "devcontainer.json": `{"` + member + `":1}`}, dc + "x", err}
			one(t, findings(t, local, p), "project.build-inputs", Unavailable, "probe_failed")
			one(t, findings(t, local, p.memProject), "project.build-inputs", Failed, reason)
		}
	}
	p := unseenProject{memProject{dc + "devcontainer.json": definition("./f"), dc + "f/devcontainer-feature.json": `{"id":"f","version":"1"}`}, dc + "f", denied}
	got := findings(t, local, p)
	for _, code := range []string{"feature.reference", "feature.manifest", "feature.options", "feature.dependencies"} {
		one(t, got, code, Unavailable, "probe_failed")
	}
}

// A local Feature that only dependsOn names is installed too; two spellings of a path are one Feature.
func TestDependenciesOfUnselectedFeatures(t *testing.T) {
	a := `{"id":"a","version":"1","dependsOn":{"./b":{}}}`
	p := memProject{dc + "devcontainer.json": definition("./a"), dc + "a/devcontainer-feature.json": a,
		dc + "b/devcontainer-feature.json": `{"id":"b","version":"1","dependsOn":{"./a":{}}}`}
	if f := findings(t, local, p)["feature.dependencies"]; len(f) != 2 || f[0].Reason() != "cycle" {
		t.Errorf("a cycle over a Feature that is not selected: %+v", f)
	}
	p[dc+"devcontainer.json"] = definition("./a", "./b/")
	if f := findings(t, local, p)["feature.dependencies"]; len(f) != 2 || f[0].Reason() != "cycle" {
		t.Errorf("a cycle over another spelling: %+v", f)
	}
	p[dc+"devcontainer.json"], p[dc+"b/devcontainer-feature.json"] = definition("./a"), "broken"
	one(t, findings(t, local, p), "feature.dependencies", Skipped, "prerequisite_failed")
}

// DR-074: resolved is <reference>@sha256:<digest>; the entry of another repository is not usable.
func TestLockEntryOfAnotherRepository(t *testing.T) {
	digest := "@sha256:" + strings.Repeat("a", 64)
	for resolved, want := range map[string]string{"ghcr.io/o/r": "ok", "ghcr.io/o/r:1": "ok", "evil.example/o/r": "lock_malformed", "": "lock_malformed"} {
		p := memProject{dc + "devcontainer.json": definition("ghcr.io/o/r:1"),
			dc + "devcontainer-lock.json": fmt.Sprintf(`{"features":{"ghcr.io/o/r:1":{"resolved":%q}}}`, resolved+digest)}
		if f := findings(t, local, p)["feature.lock"]; len(f) != 1 || f[0].Reason() != want {
			t.Errorf("%q: %+v, want %s", resolved, f, want)
		}
	}
}

// The short form of a Feature ("<reference>": "<version>") names the option version.
func TestShortFormOfTheVersion(t *testing.T) {
	p := memProject{dc + "devcontainer.json": `{"features":{"./a":"9"}}`,
		dc + "a/devcontainer-feature.json": `{"id":"a","version":"1","options":{"version":{"type":"string","enum":["1"]}}}`}
	one(t, findings(t, local, p), "feature.options", Failed, "value_outside_enum")
}

type markedFacts struct{ plainFacts }

func (markedFacts) InContainer() bool            { return true }
func (markedFacts) InstalledFeature(string) bool { return true }

// feature.installed is not passed where the identifier of a Feature could not be read.
func TestInstalledWithAnUnexaminedManifest(t *testing.T) {
	for _, manifest := range []string{"broken", `{"id":"","version":"1"}`} {
		p := memProject{dc + "devcontainer.json": definition("./a", "./b"),
			dc + "a/devcontainer-feature.json": `{"id":"a","version":"1"}`, dc + "a/lib/aibox-feature.sh": "#",
			dc + "b/devcontainer-feature.json": manifest, dc + "b/lib/aibox-feature.sh": "#"}
		got := map[string][]Finding{}
		for _, f := range Run(local, p, markedFacts{}).Data.Findings {
			got[f.Code] = append(got[f.Code], f)
		}
		one(t, got, "feature.installed", Skipped, "prerequisite_failed")
	}
}

// probeCounter counts the calls of the probes of the operator context.
type probeCounter struct {
	plainFacts
	operator, registry *int
}

func (c probeCounter) Operator(d []byte) OperatorFacts {
	*c.operator++
	return OperatorFacts{DevcontainerCLI: "pinned", Engine: "up", Endpoint: "same"}
}

func (c probeCounter) RegistryStates(refs []string, _ map[string]string) map[string]string {
	*c.registry++
	return nil
}

// DR-026: exactly the selected checks run; a probe of another check is not made.
func TestSelectionMakesNoOtherProbe(t *testing.T) {
	p := memProject{dc + "devcontainer.json": `{"image":"x"}`}
	for _, c := range []struct {
		checks             []string
		operator, registry int
	}{{nil, 1, 1}, {[]string{"project.definition"}, 0, 0}, {[]string{"feature.lock-current"}, 0, 1}, {[]string{"runtime.engine"}, 1, 0}, {[]string{"credential.source"}, 1, 0}} {
		operator, registry := 0, 0
		Run(Request{Context: ContextOperator, Checks: c.checks}, p, probeCounter{operator: &operator, registry: &registry})
		if operator != c.operator || registry != c.registry {
			t.Errorf("%v: %d operator and %d registry probes, want %d and %d", c.checks, operator, registry, c.operator, c.registry)
		}
	}
}

// DR-073: the all-zero placeholder is not a pinned digest.
func TestZeroDigestIsMalformed(t *testing.T) {
	for digest, want := range map[string]string{strings.Repeat("0", 64): "digest_malformed", strings.Repeat("a", 64): "ok"} {
		p := memProject{
			dc + "devcontainer.json":           definition("./a"),
			dc + "a/devcontainer-feature.json": `{"id":"a","version":"1","options":{"version":{"type":"string","enum":["1.0"],"default":"1.0"}}}`,
			dc + "a/lib/catalog.sh":            "AIBOX_FEATURE_VERSIONS='1.0'\nAIBOX_FEATURE_DEFAULT_VERSION='1.0'\nAIBOX_FEATURE_TARGETS='a:b:c:amd64:e'\n",
			dc + "a/install.sh":                "  1.0/amd64) sha256=" + digest + " ;;\n",
		}
		if f := findings(t, local, p)["feature.adaptation"]; len(f) != 1 || f[0].Reason() != want {
			t.Errorf("%s: %+v, want %s", digest[:4], f, want)
		}
	}
}

// DR-053: objects count for the nesting depth as arrays do; a deep object must not crash the process.
func TestDeepObjectIsMalformed(t *testing.T) {
	for _, open := range []string{`{"a":`, `[`, `[{"a":`} {
		p := memProject{dc + "devcontainer.json": strings.Repeat(open, (1<<20-64)/len(open))}
		one(t, findings(t, local, p), "project.definition", Failed, "malformed")
	}
}
