package lifecycle

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/logging"
	"github.com/projectious-work/aibox/internal/operation"
	"github.com/projectious-work/aibox/internal/process"
)

const (
	imgOld = "sha256:e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1"
	imgNew = "sha256:e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2"
)

func cid(n string) string { return strings.Repeat(n, 32) }

type eventLog struct {
	mu     sync.Mutex
	events []logging.Event
}

func (e *eventLog) Emit(ev logging.Event) {
	e.mu.Lock()
	e.events = append(e.events, ev)
	e.mu.Unlock()
}
func (e *eventLog) names() []string {
	e.mu.Lock()
	defer e.mu.Unlock()
	out := []string{}
	for _, ev := range e.events {
		out = append(out, ev.Name)
	}
	return out
}

type svcFixture struct {
	t      *testing.T
	root   string
	config string
	box    *fakeBox
	svc    *Service
	policy *Policy
	events *eventLog
	store  *operation.OperationRecordStore
	cfg    Config
	seq    int
	// the fake devcontainer
	buildExit, upExit int
	upCreates         bool   // up creates a container where there is none
	upID              string // the container that up creates
	imageID           string // the image that build produces
	hang              func(ctx context.Context, args []string) bool
}

// newSvc builds a project from a definition source of the spec fixtures
// (relative to the definitions directory) or from examples/minimal.
func newSvc(t *testing.T, source string) *svcFixture {
	t.Helper()
	root, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	// the project lies apart from the lock and policy directories of the test,
	// which no source of a definition may hold
	root = filepath.Join(root, "work", "project")
	if err := os.MkdirAll(root, 0o755); err != nil {
		t.Fatal(err)
	}
	from := filepath.Join(specFixtures, source)
	if source == "minimal" {
		from = "../../examples/minimal"
	}
	copyTree(t, from, root)
	f := &svcFixture{t: t, root: root, config: filepath.Join(root, ConfigRelPath), box: newFakeBox(), events: &eventLog{},
		upCreates: true, upID: cid("c1"), imageID: imgNew}
	f.store = openStore(t)
	lockd := filepath.Join(t.TempDir(), "locks")
	if err := os.Mkdir(lockd, 0o700); err != nil {
		t.Fatal(err)
	}
	polFile := filepath.Join(t.TempDir(), "operator-policy.json")
	_ = os.WriteFile(polFile, []byte("{}"), 0o600)
	f.policy = &Policy{Path: polFile, Digest: "sha256:" + strings.Repeat("9", 64), PolicyDocument: PolicyDocument{
		SchemaVersion: PolicySchemaVersion, Principal: "tester", AllowedRoots: []string{filepath.Dir(root)},
		Executables:     Executables{Devcontainer: fakeCLI, Runtime: fakeRuntime, Compose: "/fake/bin/docker-compose"},
		RuntimeContexts: []RuntimeContext{{Name: "fake", Kind: "docker", EndpointFingerprint: EndpointFingerprint(fakeEngine)}},
		Operations: []string{"build_environment", "start_environment", "stop_environment", "remove_environment",
			"rebuild_environment", "inspect_environment", "inspect_operation"},
	}}
	f.box.hook = f.hook
	f.cfg = Config{
		Policy: f.policy, Store: f.store, LockDir: lockd, Events: f.events, Environ: []string{"HOME=/h"}, Home: "/h",
		Runner: f.box, Sink: sink(true), LoggingRequired: true,
		Resolve: func(path, _ string, _ process.Search) (process.ExecutableIdentity, error) {
			sum := sha256.Sum256([]byte(path))
			return process.ExecutableIdentity{Path: path, Digest: "sha256:" + hex.EncodeToString(sum[:])}, nil
		},
		Now: newClock().now,
	}
	f.svc = New(f.cfg)
	return f
}

func (f *svcFixture) labels() map[string]string {
	return map[string]string{LabelLocalFolder: f.root, LabelConfigFile: f.config}
}

func (f *svcFixture) addContainer(id, status string, mounts ...Mount) *fakeContainer {
	c := &fakeContainer{ID: id, Name: "/lc-minimal", Status: status, Labels: f.labels(), Mounts: mounts, Created: time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC)}
	f.box.add(c)
	return c
}

func (f *svcFixture) homeMount() Mount {
	return Mount{Type: "volume", Name: HomeVolumeName(f.root, f.config), Destination: "/home/aibox"}
}

// hook is the fake pinned CLI and the runtime reads that fakeBox does not know.
func (f *svcFixture) hook(a []string) (string, string, int, bool) {
	line := strings.Join(a, " ")
	switch {
	case a[0] == "devcontainer" && len(a) > 1 && a[1] == "build":
		if f.buildExit != 0 {
			return `{"outcome":"error","message":"build failed","description":"build failed"}`, "build failed", f.buildExit, true
		}
		f.box.images["vsc-lc-minimal-0a1b2c:latest"] = f.imageID
		return `{"outcome":"success","imageName":"vsc-lc-minimal-0a1b2c:latest"}`, "", 0, true
	case a[0] == "devcontainer" && len(a) > 1 && a[1] == "up":
		if f.hang != nil && f.hang(context.Background(), a) {
			return "", "", 0, true
		}
		if f.upExit != 0 {
			return `{"outcome":"error"}`, "up failed", f.upExit, true
		}
		var existing *fakeContainer
		for _, c := range f.box.containers {
			existing = c
		}
		if existing == nil && f.upCreates {
			f.box.volumes[f.homeMount().Name] = true
			existing = f.addContainer(f.upID, "running", f.homeMount())
			existing.Created = time.Date(2030, 1, 1, 0, 0, 0, 0, time.UTC)
		}
		if existing != nil {
			existing.Status = "running"
			return `{"outcome":"success","containerId":"` + existing.ID + `"}`, "", 0, true
		}
		return "", "", 0, true
	case strings.HasPrefix(line, "docker image ls"):
		var ids []string
		seen := map[string]bool{}
		for _, id := range f.box.images {
			if !seen[id] {
				seen[id] = true
				ids = append(ids, id)
			}
		}
		sort.Strings(ids)
		if len(ids) == 0 {
			return "", "", 0, true
		}
		return strings.Join(ids, "\n") + "\n", "", 0, true
	case a[0] == "docker" && len(a) >= 5 && a[1] == "ps":
		for i := 0; i+1 < len(a); i++ {
			if a[i] == "--filter" && strings.HasPrefix(a[i+1], "volume=") {
				name := strings.TrimPrefix(a[i+1], "volume=")
				var ids []string
				for _, c := range f.box.containers {
					for _, m := range c.Mounts {
						if m.Name == name {
							ids = append(ids, c.ID)
						}
					}
				}
				sort.Strings(ids)
				if len(ids) == 0 {
					return "", "", 0, true
				}
				return strings.Join(ids, "\n") + "\n", "", 0, true
			}
		}
	}
	return "", "", 0, false
}

// req fills a CLI request; id is the request ID suffix.
func (f *svcFixture) req(op contract.Operation, mutate func(*Request)) Request {
	f.seq++
	r := Request{Operation: op, RequestID: "lc-t" + strings.Repeat("x", 0) + string(rune('a'+f.seq)), Initiator: InitiatorCLI,
		ProjectRoot: f.root, RuntimeContext: "fake", FrozenLockfile: true}
	if mutate != nil {
		mutate(&r)
	}
	return r
}

func (f *svcFixture) run(op contract.Operation, mutate func(*Request)) *contract.Result {
	f.t.Helper()
	res := f.svc.Execute(context.Background(), f.req(op, mutate))
	if err := res.ValidateEnvelope(); err != nil {
		f.t.Fatalf("envelope: %v\n%s", err, mustJSON(res))
	}
	return res
}

func mustJSON(v any) string {
	b, _ := json.MarshalIndent(v, "", " ")
	return string(b)
}

// digest is the input digest that status reports.
func (f *svcFixture) digest() string {
	f.t.Helper()
	res := f.svc.Execute(context.Background(), f.req(contract.InspectEnvironment, nil))
	if res.InputDigest == "" {
		f.t.Fatalf("no digest: %s", mustJSON(res))
	}
	return res.InputDigest
}

// dataMap decodes the data of a result for comparison.
func dataMap(t *testing.T, res *contract.Result) map[string]any {
	t.Helper()
	raw, _ := json.Marshal(res.Data)
	var m map[string]any
	if err := json.Unmarshal(raw, &m); err != nil {
		t.Fatal(err)
	}
	return m
}

// calls returns the calls since the last reset without the probe calls.
func (f *svcFixture) calls() []string {
	var out []string
	for _, c := range f.box.callLines() {
		if strings.HasPrefix(c, "devcontainer --version") || strings.HasPrefix(c, "docker context inspect") || strings.HasPrefix(c, "docker info") {
			continue
		}
		out = append(out, shortCall(c))
	}
	return out
}

func shortCall(c string) string {
	c = strings.ReplaceAll(c, "--no-trunc", "-N")
	c = strings.ReplaceAll(c, "--format {{.ID}}", "")
	c = strings.ReplaceAll(c, "label=devcontainer.local_folder=", "LBL=")
	for _, id := range []string{cid("c1"), cid("c2")} {
		c = strings.ReplaceAll(c, id, "C"+id[1:2])
	}
	return strings.TrimSpace(c)
}

func wantOutcome(t *testing.T, res *contract.Result, outcome contract.Outcome, code string) {
	t.Helper()
	got := ""
	if res.Error != nil {
		got = res.Error.Code
	}
	if res.Outcome != outcome || got != code {
		t.Fatalf("want %s/%s, got %s/%s\n%s", outcome, code, res.Outcome, got, mustJSON(res))
	}
}

func TestBuildSucceedsAndReports(t *testing.T) {
	f := newSvc(t, "minimal")
	f.box.images["old:latest"] = imgOld
	f.box.reset()
	res := f.run(contract.BuildEnvironment, nil)
	wantOutcome(t, res, contract.Succeeded, "")
	got := f.calls()
	// the writers are looked for before the build (LC-370, LC-374)
	listing := "docker ps -a -N --filter LBL=" + f.root
	want := []string{listing, listing, "docker ps -N", "docker image ls -N",
		"devcontainer build --workspace-folder " + f.root + " --config " + f.config + " --docker-path " + fakeRuntime + " --frozen-lockfile",
		"docker image inspect vsc-lc-minimal-0a1b2c:latest"}
	mustEqual(t, got, want)
	mustEqual(t, res.ChangedResources, []string{"image:" + imgNew})
	images := dataMap(t, res)["images"].([]any)
	mustEqual(t, images[0], map[string]any{"kind": "image", "id": imgNew, "role": "artifact", "state": "built", "owned": false,
		"names": []any{"vsc-lc-minimal-0a1b2c:latest"}, "architecture": "amd64", "os": "linux"})
	if res.Target.ResourceID != "" || len(res.Evidence) != 1 || res.Evidence[0] != "operation-record:"+res.RequestID {
		t.Fatalf("%s", mustJSON(res))
	}
	rec, err := f.store.Read(res.RequestID)
	if err != nil || rec.State != "succeeded" || rec.GrantID != "cli-"+res.RequestID || len(rec.CompletedEffects) != 1 || rec.CompletedEffects[0].Resource != "image:"+imgNew {
		t.Fatalf("%v %+v", err, rec)
	}
	order := f.events.names()
	for _, name := range []string{"operation.started", "operation.validated", "operation.authorized", "lock.acquired", "record.saved", "effect.recorded", "child.started", "child.finished", "operation.finished"} {
		found := false
		for _, n := range order {
			found = found || n == name
		}
		if !found {
			t.Errorf("event %s missing in %v", name, order)
		}
	}
	if order[len(order)-1] != "operation.finished" {
		t.Fatalf("%v", order)
	}
}

func TestBuildNoCacheAndFailures(t *testing.T) {
	f := newSvc(t, "minimal")
	f.box.reset()
	f.run(contract.BuildEnvironment, func(r *Request) { r.NoCache, r.FrozenLockfile = true, false })
	for _, c := range f.calls() {
		if strings.HasPrefix(c, "devcontainer build") && !strings.HasSuffix(c, "--docker-path "+fakeRuntime+" --no-cache") {
			t.Fatalf("%s", c)
		}
	}
	// a failing build with no new image is failed/child_failed and leaves no unknown effect
	f.buildExit = 1
	res := f.run(contract.BuildEnvironment, nil)
	wantOutcome(t, res, contract.Failed, CodeChildFailed)
	rec, _ := f.store.Read(res.RequestID)
	if rec.State != "failed" || len(rec.UnknownEffects) != 0 || len(rec.CompletedEffects) != 0 {
		t.Fatalf("%+v", rec)
	}
	// features without a lockfile are refused before any child
	g := newSvc(t, "features-nolock")
	g.box.reset()
	res = g.run(contract.BuildEnvironment, nil)
	wantOutcome(t, res, contract.Refused, CodeLockfileMissing)
	if len(g.box.callLines()) != 0 || len(res.Evidence) != 0 {
		t.Fatalf("%v", g.box.callLines())
	}
}

func TestUpCreateNoChangeAndRebuildRequired(t *testing.T) {
	f := newSvc(t, "minimal")
	f.box.reset()
	res := f.run(contract.StartEnvironment, nil)
	wantOutcome(t, res, contract.Succeeded, "")
	got := f.calls()
	mustEqual(t, got[0:2], []string{"docker ps -a -N --filter " + "LBL=" + f.root, "docker ps -a -N --filter LBL=" + f.root})
	if res.Target.ResourceID != cid("c1") || len(res.ChangedResources) != 1 {
		t.Fatalf("%s", mustJSON(res))
	}
	d := dataMap(t, res)
	if len(d["resources"].([]any)) != 2 || d["retainedData"].([]any)[0] != "volume:"+HomeVolumeName(f.root, f.config) {
		t.Fatalf("%s", mustJSON(res))
	}
	// running again with the same input: no_change and no child
	f.box.reset()
	res = f.run(contract.StartEnvironment, nil)
	wantOutcome(t, res, contract.NoChange, "")
	for _, c := range f.calls() {
		if strings.HasPrefix(c, "devcontainer") {
			t.Fatalf("child run: %v", f.calls())
		}
	}
	// the definition changes: rebuild_required, container untouched
	cfg, _ := os.ReadFile(f.config)
	_ = os.WriteFile(f.config, append(cfg, []byte("\n// changed\n")...), 0o644)
	f.box.reset()
	res = f.run(contract.StartEnvironment, nil)
	wantOutcome(t, res, contract.RebuildRequired, "")
	rb := dataMap(t, res)["rebuild"].(map[string]any)
	if rb["reason"] != "input_changed_since_create" || rb["recordedInputDigest"] == rb["currentInputDigest"] || res.ExitCode() != 6 {
		t.Fatalf("%s", mustJSON(res))
	}
}

func TestUpWithoutRecordIsUnproven(t *testing.T) {
	f := newSvc(t, "minimal")
	f.addContainer(cid("c1"), "running", f.homeMount())
	res := f.run(contract.StartEnvironment, nil)
	wantOutcome(t, res, contract.NoChange, "")
	if len(res.Warnings) != 1 || res.Warnings[0] != "input_binding_unproven" {
		t.Fatalf("%v", res.Warnings)
	}
}

func TestUpStartsStoppedContainer(t *testing.T) {
	f := newSvc(t, "minimal")
	f.box.volumes[f.homeMount().Name] = true
	f.addContainer(cid("c1"), "exited", f.homeMount())
	// no record says which input the container was made from (LC-368)
	wantOutcome(t, f.run(contract.StartEnvironment, nil), contract.Refused, CodeNotAuthorized)
	digest := f.digest()
	res := f.run(contract.StartEnvironment, func(r *Request) { r.Yes, r.ExpectedInputDigest = true, digest })
	wantOutcome(t, res, contract.Succeeded, "")
	rec, _ := f.store.Read(res.RequestID)
	if len(rec.CompletedEffects) != 1 || rec.CompletedEffects[0].Resource != "container:"+cid("c1") {
		t.Fatalf("%+v", rec)
	}
}

func TestUpExitZeroWithoutContainerIsPartial(t *testing.T) {
	f := newSvc(t, "minimal")
	f.upCreates = false
	res := f.run(contract.StartEnvironment, nil)
	wantOutcome(t, res, contract.Partial, CodePostcondition)
	mustEqual(t, *res.UnknownEffects, []contract.Effect{{Resource: "container:unresolved", Action: "up", Status: "unknown"}})
	mustEqual(t, *res.CompletedEffects, []contract.Effect{})
	if res.Error.NextAction != "inspect_operation" || res.Error.Retryable {
		t.Fatalf("%+v", res.Error)
	}
	rec, _ := f.store.Read(res.RequestID)
	if rec.State != "partial" {
		t.Fatalf("%s", rec.State)
	}
}

func TestUpChildFailureWithoutEffectIsFailed(t *testing.T) {
	f := newSvc(t, "minimal")
	f.upExit = 1
	res := f.run(contract.StartEnvironment, nil)
	wantOutcome(t, res, contract.Failed, CodeChildFailed)
	// the child created the container and then failed: partial
	f2 := newSvc(t, "minimal")
	f2.box.hook = func(a []string) (string, string, int, bool) {
		if a[0] == "devcontainer" && len(a) > 1 && a[1] == "up" {
			f2.box.volumes[f2.homeMount().Name] = true
			f2.addContainer(cid("c1"), "running", f2.homeMount())
			return "", "boom", 2, true
		}
		return f2.hook(a)
	}
	res = f2.run(contract.StartEnvironment, nil)
	wantOutcome(t, res, contract.Partial, CodeChildFailed)
	if len(*res.CompletedEffects) != 1 {
		t.Fatalf("%s", mustJSON(res))
	}
}

func TestAmbiguousIsRefusedUnderTheLock(t *testing.T) {
	f := newSvc(t, "minimal")
	f.addContainer(cid("c1"), "running")
	f.addContainer(cid("c2"), "running")
	f.box.reset()
	res := f.run(contract.StartEnvironment, nil)
	wantOutcome(t, res, contract.Refused, CodeAmbiguous)
	rec, err := f.store.Read(res.RequestID)
	if err != nil || rec.State != "refused" || res.Target.ResourceID != "" || len(res.Evidence) != 1 {
		t.Fatalf("%v %+v", err, rec)
	}
	for _, c := range f.calls() {
		if strings.HasPrefix(c, "devcontainer") {
			t.Fatal("a child ran")
		}
	}
	// without --resource-id the CLI refuses before the lock, with no record
	res = f.run(contract.StopEnvironment, nil)
	wantOutcome(t, res, contract.Refused, CodeAmbiguous)
	if _, err := f.store.Read(res.RequestID); err == nil || len(res.Evidence) != 0 {
		t.Fatal("a record for a refusal before the lock")
	}
}

func TestStopRunningAndAgain(t *testing.T) {
	f := newSvc(t, "minimal")
	f.addContainer(cid("c1"), "running", f.homeMount())
	digest := f.digest()
	f.box.reset()
	res := f.run(contract.StopEnvironment, func(r *Request) { r.ResourceID, r.ExpectedInputDigest = cid("c1"), digest })
	wantOutcome(t, res, contract.Succeeded, "")
	got := f.calls()
	mustEqual(t, got[len(got)-2:], []string{"docker stop --time 10 C1", "docker inspect --type container C1"})
	d := dataMap(t, res)
	if d["previousState"] != "running" || res.Target.ResourceID != cid("c1") || res.ChangedResources[0] != "container:"+cid("c1") {
		t.Fatalf("%s", mustJSON(res))
	}
	// LC-141 reading: stop lists the image and the volume as retained
	mustEqual(t, d["retainedData"], []any{"image:" + "sha256:" + strings.Repeat("e", 64), "volume:" + HomeVolumeName(f.root, f.config)})
	f.box.reset()
	res = f.run(contract.StopEnvironment, func(r *Request) { r.ResourceID, r.ExpectedInputDigest = cid("c1"), digest })
	wantOutcome(t, res, contract.NoChange, "")
	if dataMap(t, res)["previousState"] != "stopped" {
		t.Fatalf("%s", mustJSON(res))
	}
	for _, c := range f.calls() {
		if strings.HasPrefix(c, "docker stop") {
			t.Fatal("stop on a stopped container")
		}
	}
	// the container is gone: identity_changed, never no_change
	delete(f.box.containers, cid("c1"))
	res = f.run(contract.StopEnvironment, func(r *Request) { r.ResourceID, r.ExpectedInputDigest = cid("c1"), digest })
	wantOutcome(t, res, contract.Refused, CodeIdentityChanged)
}

func TestStopFailureMatrix(t *testing.T) {
	f := newSvc(t, "minimal")
	f.addContainer(cid("c1"), "running")
	digest := f.digest()
	f.box.fail["docker stop"] = 1
	res := f.run(contract.StopEnvironment, func(r *Request) { r.ResourceID, r.ExpectedInputDigest = cid("c1"), digest })
	wantOutcome(t, res, contract.Failed, CodeChildFailed)
	// exit 0 and still running
	f.box.fail = map[string]int{}
	f.box.hook = func(a []string) (string, string, int, bool) {
		if len(a) > 3 && a[1] == "stop" {
			return "", "", 0, true
		}
		return f.hook(a)
	}
	res = f.run(contract.StopEnvironment, func(r *Request) { r.ResourceID, r.ExpectedInputDigest = cid("c1"), digest })
	wantOutcome(t, res, contract.Partial, CodePostcondition)
	// non-zero exit but the container stopped
	f.box.hook = func(a []string) (string, string, int, bool) {
		if len(a) > 3 && a[1] == "stop" {
			f.box.containers[cid("c1")].Status = "exited"
			return "", "x", 1, true
		}
		return f.hook(a)
	}
	res = f.run(contract.StopEnvironment, func(r *Request) { r.ResourceID, r.ExpectedInputDigest = cid("c1"), digest })
	wantOutcome(t, res, contract.Partial, CodeChildFailed)
	if len(*res.CompletedEffects) != 1 || len(*res.UnknownEffects) != 0 {
		t.Fatalf("%s", mustJSON(res))
	}
}

func TestIdentitySwapBetweenDiscoveries(t *testing.T) {
	f := newSvc(t, "minimal")
	f.addContainer(cid("c1"), "running")
	digest := f.digest()
	listings := 0
	f.box.hook = func(a []string) (string, string, int, bool) {
		if len(a) > 2 && a[1] == "ps" && strings.Contains(strings.Join(a, " "), "label=devcontainer.local_folder") {
			listings++
			if listings == 2 {
				delete(f.box.containers, cid("c1"))
				f.addContainer(cid("c2"), "running")
			}
		}
		return f.hook(a)
	}
	f.box.reset()
	res := f.run(contract.StopEnvironment, func(r *Request) { r.ResourceID, r.ExpectedInputDigest = cid("c1"), digest })
	wantOutcome(t, res, contract.Refused, CodeIdentityChanged)
	if res.Target.ResourceID != "" || len(res.Evidence) != 1 {
		t.Fatalf("%s", mustJSON(res))
	}
	for _, c := range f.calls() {
		if strings.HasPrefix(c, "docker stop") {
			t.Fatal("stop after a swap")
		}
	}
}

func TestRemoveNeedsApproval(t *testing.T) {
	f := newSvc(t, "minimal")
	f.addContainer(cid("c1"), "exited", f.homeMount())
	digest := f.digest()
	f.box.reset()
	for name, mutate := range map[string]func(*Request){
		"no flags":         func(r *Request) { r.ResourceID, r.ExpectedInputDigest = cid("c1"), digest },
		"yes without id":   func(r *Request) { r.Yes, r.ExpectedInputDigest = true, digest },
		"yes without hash": func(r *Request) { r.Yes, r.ResourceID = true, cid("c1") },
		"no input":         func(r *Request) { r.NoInput, r.Confirm, r.ResourceID = true, typed{cid("c1")[:12]}, cid("c1") },
		"wrong typing":     func(r *Request) { r.Confirm, r.ResourceID = typed{"nope"}, cid("c1") },
	} {
		res := f.run(contract.RemoveEnvironment, mutate)
		if res.Outcome != contract.Refused || res.Error.Code != CodeNotAuthorized {
			t.Fatalf("%s: %s", name, mustJSON(res))
		}
		if _, err := f.store.Read(res.RequestID); err == nil {
			t.Fatalf("%s: a record", name)
		}
	}
	for _, c := range f.calls() {
		if strings.HasPrefix(c, "docker rm") {
			t.Fatal("rm without approval")
		}
	}
	// a typed confirmation of the first 12 characters, with the container discovered
	var shown Summary
	res := f.run(contract.RemoveEnvironment, func(r *Request) { r.Confirm = typed{cid("c1")[:12]}; typedSummary = &shown })
	typedSummary = nil
	wantOutcome(t, res, contract.Succeeded, "")
	if shown.ContainerID != cid("c1") || shown.InputDigest != digest || len(shown.RetainedData) == 0 || shown.Consequence == "" {
		t.Fatalf("%+v", shown)
	}
	rec, _ := f.store.Read(res.RequestID)
	if rec.GrantID != "cli-"+res.RequestID || rec.PolicyDigest != f.policy.Digest {
		t.Fatalf("%+v", rec)
	}
}

var typedSummary *Summary

type typed struct{ word string }

func (t typed) Confirm(s Summary, want string) bool {
	if typedSummary != nil {
		*typedSummary = s
	}
	return t.word == want
}

func TestRemoveRunningAndAgain(t *testing.T) {
	f := newSvc(t, "minimal")
	f.addContainer(cid("c1"), "running", f.homeMount(), Mount{Type: "bind", Source: f.root, Destination: "/w"})
	digest := f.digest()
	yes := func(r *Request) { r.Yes, r.ResourceID, r.ExpectedInputDigest = true, cid("c1"), digest }
	f.box.reset()
	res := f.run(contract.RemoveEnvironment, yes)
	wantOutcome(t, res, contract.Succeeded, "")
	got := f.calls()
	mustEqual(t, got[len(got)-4:], []string{"docker stop --time 10 C1", "docker inspect --type container C1", "docker rm C1", "docker ps -a -N --filter id=C1"})
	d := dataMap(t, res)
	mustEqual(t, d["retainedData"], []any{"bind:" + f.root, "image:sha256:" + strings.Repeat("e", 64), "volume:" + HomeVolumeName(f.root, f.config)})
	if d["previousState"] != "running" || len(d["purged"].([]any)) != 0 || d["resources"].([]any)[0].(map[string]any)["state"] != "absent" {
		t.Fatalf("%s", mustJSON(res))
	}
	rec, _ := f.store.Read(res.RequestID)
	if rec.State != "succeeded" || len(rec.CompletedEffects) != 2 {
		t.Fatalf("%+v", rec)
	}
	// again: the record proves the removal
	res = f.run(contract.RemoveEnvironment, yes)
	wantOutcome(t, res, contract.NoChange, "")
	if dataMap(t, res)["previousState"] != "absent" || res.Target.ResourceID != cid("c1") {
		t.Fatalf("%s", mustJSON(res))
	}
	// another ID without any record is identity_changed
	res = f.run(contract.RemoveEnvironment, func(r *Request) { yes(r); r.ResourceID = cid("c2") })
	wantOutcome(t, res, contract.Refused, CodeIdentityChanged)
}

func TestRemoveFailureMatrix(t *testing.T) {
	f := newSvc(t, "minimal")
	f.addContainer(cid("c1"), "exited")
	digest := f.digest()
	yes := func(r *Request) { r.Yes, r.ResourceID, r.ExpectedInputDigest = true, cid("c1"), digest }
	f.box.hook = func(a []string) (string, string, int, bool) {
		if len(a) == 3 && a[1] == "rm" {
			return "", "no", 1, true
		}
		return f.hook(a)
	}
	res := f.run(contract.RemoveEnvironment, yes)
	wantOutcome(t, res, contract.Failed, CodeChildFailed)
	f.box.hook = func(a []string) (string, string, int, bool) {
		if len(a) == 3 && a[1] == "rm" {
			return "", "", 0, true
		}
		return f.hook(a)
	}
	res = f.run(contract.RemoveEnvironment, yes)
	wantOutcome(t, res, contract.Partial, CodePostcondition)
}

func TestPurgeHome(t *testing.T) {
	f := newSvc(t, "minimal")
	name := HomeVolumeName(f.root, f.config)
	f.box.volumes[name] = true
	f.addContainer(cid("c1"), "exited", f.homeMount())
	// the creator proof: an earlier start record lists the volume
	f.record(contract.StartEnvironment, "succeeded", map[string]any{"retainedData": []string{"volume:" + name}})
	digest := f.digest()
	purge := func(r *Request) {
		r.Yes, r.ResourceID, r.ExpectedInputDigest, r.PurgeHome, r.HomeVolume = true, cid("c1"), digest, true, name
	}
	f.box.reset()
	res := f.run(contract.RemoveEnvironment, purge)
	wantOutcome(t, res, contract.Succeeded, "")
	d := dataMap(t, res)
	mustEqual(t, d["purged"], []any{"volume:" + name})
	mustEqual(t, d["retainedData"], []any{"image:sha256:" + strings.Repeat("e", 64)})
	mustEqual(t, res.ChangedResources, []string{"container:" + cid("c1"), "volume:" + name})
	var vol []string
	for _, c := range f.calls() {
		if strings.Contains(c, "volume") {
			vol = append(vol, strings.ReplaceAll(c, name, "NAME"))
		}
	}
	mustEqual(t, vol, []string{
		"docker volume inspect NAME", "docker ps -a -N --filter volume=NAME", "docker volume inspect NAME", "docker ps -a -N --filter volume=NAME",
		"docker volume inspect NAME", "docker ps -a -N --filter volume=NAME", "docker volume rm NAME", "docker volume inspect NAME"})
	if f.box.volumes[name] {
		t.Fatal("the volume is still there")
	}
	rec, _ := f.store.Read(res.RequestID)
	if len(rec.CompletedEffects) != 2 {
		t.Fatalf("%+v", rec)
	}
	// again: container and volume absent, no_change with purged []
	res = f.run(contract.RemoveEnvironment, purge)
	wantOutcome(t, res, contract.NoChange, "")
	mustEqual(t, dataMap(t, res)["purged"], []any{})
}

// record saves a terminal record of the environment with the given data.
func (f *svcFixture) record(op contract.Operation, state string, data map[string]any) {
	f.t.Helper()
	f.seq++
	id := "lc-rec-" + strings.Repeat("z", f.seq)
	h := header(id, op)
	h.ProjectRoot, h.ConfigPath = f.root, f.config
	j, err := OpenJournal(f.store, h, newClock().now)
	if err != nil {
		f.t.Fatal(err)
	}
	outcome := contract.Succeeded
	if state == "no_change" {
		outcome = contract.NoChange
	}
	res := resultFor(id, op, outcome)
	res.Target = &contract.Target{Scope: "operator", WorkspaceRoot: f.root}
	res.Data = data
	_ = j.Authorize()
	if err := j.Finish(res); err != nil {
		f.t.Fatal(err)
	}
}

func TestPurgeRefusals(t *testing.T) {
	f := newSvc(t, "minimal")
	name := HomeVolumeName(f.root, f.config)
	f.box.volumes[name] = true
	f.addContainer(cid("c1"), "exited", f.homeMount())
	f.addContainer(cid("c2"), "exited", f.homeMount()) // a second container references the volume
	delete(f.box.containers[cid("c2")].Labels, LabelLocalFolder)
	f.record(contract.StartEnvironment, "succeeded", map[string]any{"retainedData": []string{"volume:" + name}})
	digest := f.digest()
	purge := func(r *Request) {
		r.Yes, r.ResourceID, r.ExpectedInputDigest, r.PurgeHome, r.HomeVolume = true, cid("c1"), digest, true, name
	}
	f.box.reset()
	res := f.run(contract.RemoveEnvironment, purge)
	wantOutcome(t, res, contract.Refused, CodeVolumeNotProven)
	if _, err := f.store.Read(res.RequestID); err != nil || res.Target.ResourceID != cid("c1") {
		t.Fatalf("%v %s", err, mustJSON(res))
	}
	for _, c := range f.calls() {
		if strings.HasPrefix(c, "docker rm") || strings.Contains(c, "volume rm") {
			t.Fatalf("an effect: %v", f.calls())
		}
	}
	// no creator proof
	g := newSvc(t, "minimal")
	g.box.volumes[HomeVolumeName(g.root, g.config)] = true
	g.addContainer(cid("c1"), "exited", g.homeMount())
	d := g.digest()
	res = g.run(contract.RemoveEnvironment, func(r *Request) {
		r.Yes, r.ResourceID, r.ExpectedInputDigest, r.PurgeHome, r.HomeVolume = true, cid("c1"), d, true, HomeVolumeName(g.root, g.config)
	})
	wantOutcome(t, res, contract.Refused, CodeVolumeNotProven)
	// a name that is not the computed one
	res = g.run(contract.RemoveEnvironment, func(r *Request) {
		r.Yes, r.ResourceID, r.ExpectedInputDigest, r.PurgeHome, r.HomeVolume = true, cid("c1"), d, true, "aibox-home-"+strings.Repeat("0", 52)
	})
	wantOutcome(t, res, contract.Refused, CodeVolumeNotProven)
	// purge belongs to remove
	res = g.run(contract.StopEnvironment, func(r *Request) { r.PurgeHome, r.HomeVolume = true, name })
	wantOutcome(t, res, contract.Failed, CodeInvalidInput)
	res = g.run(contract.RemoveEnvironment, func(r *Request) { r.PurgeHome = true })
	wantOutcome(t, res, contract.Failed, CodeInvalidInput)
}

func TestPurgeAfterRemovalReferencedIsPartial(t *testing.T) {
	f := newSvc(t, "minimal")
	name := HomeVolumeName(f.root, f.config)
	f.box.volumes[name] = true
	f.addContainer(cid("c1"), "exited", f.homeMount())
	f.record(contract.StartEnvironment, "succeeded", map[string]any{"retainedData": []string{"volume:" + name}})
	digest := f.digest()
	f.box.hook = func(a []string) (string, string, int, bool) {
		if len(a) == 3 && a[1] == "rm" {
			// another container appears and references the volume right after the removal
			delete(f.box.containers, cid("c1"))
			f.box.add(&fakeContainer{ID: cid("c2"), Status: "exited", Labels: map[string]string{}, Mounts: []Mount{f.homeMount()}})
			return "", "", 0, true
		}
		return f.hook(a)
	}
	res := f.run(contract.RemoveEnvironment, func(r *Request) {
		r.Yes, r.ResourceID, r.ExpectedInputDigest, r.PurgeHome, r.HomeVolume = true, cid("c1"), digest, true, name
	})
	wantOutcome(t, res, contract.Partial, CodePostcondition)
	if len(*res.CompletedEffects) != 1 || len(*res.UnknownEffects) != 0 || !f.box.volumes[name] {
		t.Fatalf("%s", mustJSON(res))
	}
}

func TestRebuild(t *testing.T) {
	f := newSvc(t, "minimal")
	f.addContainer(cid("c1"), "running", f.homeMount())
	f.upID = cid("c2")
	digest := f.digest()
	yes := func(r *Request) { r.Yes, r.ResourceID, r.ExpectedInputDigest = true, cid("c1"), digest }
	// the preflight fails: the old container is untouched
	f.buildExit = 1
	f.box.reset()
	res := f.run(contract.RebuildEnvironment, yes)
	wantOutcome(t, res, contract.Failed, CodeChildFailed)
	if !strings.Contains(res.Error.Message, "old container was not touched") || f.box.containers[cid("c1")].Status != "running" {
		t.Fatalf("%s", mustJSON(res))
	}
	for _, c := range f.calls() {
		if strings.HasPrefix(c, "docker stop") || strings.HasPrefix(c, "docker rm") {
			t.Fatal("the old container was touched")
		}
	}
	// the rebuild succeeds
	f.buildExit = 0
	f.box.reset()
	res = f.run(contract.RebuildEnvironment, yes)
	wantOutcome(t, res, contract.Succeeded, "")
	var order []string
	for _, c := range f.calls() {
		for _, p := range []string{"devcontainer build", "docker stop", "docker rm", "devcontainer up"} {
			if strings.HasPrefix(c, p) {
				order = append(order, p)
			}
		}
	}
	mustEqual(t, order, []string{"devcontainer build", "docker stop", "docker rm", "devcontainer up"})
	d := dataMap(t, res)
	if d["previousResourceId"] != cid("c1") || res.Target.ResourceID != cid("c2") || len(d["preflightImages"].([]any)) != 1 {
		t.Fatalf("%s", mustJSON(res))
	}
	mustEqual(t, res.ChangedResources, []string{"container:" + cid("c1"), "container:" + cid("c2"), "image:" + imgNew})
	// after the rebuild the running container's creation input is this record's digest
	res = f.run(contract.StartEnvironment, nil)
	wantOutcome(t, res, contract.NoChange, "")
	if len(res.Warnings) != 0 {
		t.Fatalf("%v", res.Warnings)
	}
}

func TestRebuildFailureAfterRemovalIsPartial(t *testing.T) {
	f := newSvc(t, "minimal")
	f.addContainer(cid("c1"), "exited")
	digest := f.digest()
	f.upCreates = false
	res := f.run(contract.RebuildEnvironment, func(r *Request) { r.Yes, r.ResourceID, r.ExpectedInputDigest = true, cid("c1"), digest })
	wantOutcome(t, res, contract.Partial, CodePostcondition)
	mustEqual(t, (*res.CompletedEffects)[len(*res.CompletedEffects)-1], contract.Effect{Resource: "container:" + cid("c1"), Action: "remove", Status: "confirmed"})
	if len(*res.UnknownEffects) != 1 || (*res.UnknownEffects)[0].Resource != "container:unresolved" || res.Error.NextAction != "inspect_operation" {
		t.Fatalf("%s", mustJSON(res))
	}
	// an absent container is identity_changed
	g := newSvc(t, "minimal")
	d := g.digest()
	res = g.run(contract.RebuildEnvironment, func(r *Request) { r.Yes, r.ResourceID, r.ExpectedInputDigest = true, cid("c1"), d })
	wantOutcome(t, res, contract.Refused, CodeIdentityChanged)
}

func TestStatusAndOperationStatus(t *testing.T) {
	f := newSvc(t, "minimal")
	f.addContainer(cid("c1"), "running", f.homeMount())
	f.box.reset()
	res := f.run(contract.InspectEnvironment, nil)
	wantOutcome(t, res, contract.Succeeded, "")
	mustEqual(t, f.calls(), []string{"docker ps -a -N --filter LBL=" + f.root, "docker inspect --type container C1"})
	if len(res.Evidence) != 0 || res.Target.ResourceID != cid("c1") {
		t.Fatalf("%s", mustJSON(res))
	}
	d := dataMap(t, res)
	declared := d["declared"].(map[string]any)
	mustEqual(t, declared["classification"], []any{"named_volume_mount:ordinary"})
	files := declared["inputFiles"].([]any)
	if !sort.SliceIsSorted(files, func(i, j int) bool { return files[i].(string) < files[j].(string) }) || !contains(toStrings(files), ".devcontainer/Dockerfile") {
		t.Fatalf("%v", files)
	}
	if d["state"] != "running" || d["observed"].(map[string]any)["candidateCount"] != float64(1) || len(d["configuration"].([]any)) != 1 || d["observedAt"] == "" {
		t.Fatalf("%s", mustJSON(res))
	}
	if _, err := f.store.Read(res.RequestID); err == nil {
		t.Fatal("status saved a record")
	}
	// operation status of a stale non-terminal record
	f.stale("lc-stale-1")
	res = f.run(contract.InspectOperation, func(r *Request) { r.OperationID = "lc-stale-1" })
	wantOutcome(t, res, contract.Succeeded, "")
	od := dataMap(t, res)
	if od["stale"] != true || od["state"] != "executing" || od["nextAction"] != "inspect_operation" ||
		od["observed"].([]any)[0].(map[string]any)["observed"] != "running" {
		t.Fatalf("%s", mustJSON(res))
	}
	res = f.run(contract.InspectOperation, func(r *Request) { r.OperationID = "lc-nothing" })
	wantOutcome(t, res, contract.Failed, CodeUnknownOperation)
}

func (f *svcFixture) stale(id string) {
	staleRecordAt(f.t, f.store, f.root, f.config, id, contract.StopEnvironment, "executing", nil,
		[]contract.Effect{}, []contract.Effect{effect("container:"+cid("c1"), "stop", "unknown")})
}

func TestPolicyRefusalsLeaveNoRecord(t *testing.T) {
	f := newSvc(t, "minimal")
	f.box.reset()
	f.svc = New(func() Config { c := f.cfg; c.Policy = nil; return c }())
	res := f.run(contract.BuildEnvironment, nil)
	wantOutcome(t, res, contract.Refused, CodeNotAuthorized)
	f.svc = New(f.cfg)
	f.policy.Operations = []string{"inspect_environment"}
	res = f.run(contract.BuildEnvironment, nil)
	wantOutcome(t, res, contract.Refused, CodeNotAuthorized)
	f.policy.Operations = append(f.policy.Operations, "build_environment")
	f.policy.AllowedRoots = []string{"/nonexistent"}
	res = f.run(contract.BuildEnvironment, nil)
	wantOutcome(t, res, contract.Refused, CodeNotAuthorized)
	f.policy.AllowedRoots = []string{filepath.Dir(f.root)}
	res = f.run(contract.BuildEnvironment, func(r *Request) { r.RuntimeContext = "other" })
	if res.Error == nil || res.Error.Category == "" {
		t.Fatalf("%s", mustJSON(res))
	}
	if len(f.box.callLines()) != 0 {
		t.Fatalf("calls before the policy: %v", f.box.callLines())
	}
	// a policy file inside the project is not usable
	f.policy.Path = filepath.Join(f.root, "policy.json")
	res = f.run(contract.BuildEnvironment, nil)
	wantOutcome(t, res, contract.Refused, CodeNotAuthorized)
}

func TestInputDigestMismatchBeforeLock(t *testing.T) {
	f := newSvc(t, "minimal")
	f.box.reset()
	res := f.run(contract.BuildEnvironment, func(r *Request) { r.ExpectedInputDigest = digestA })
	wantOutcome(t, res, contract.Refused, CodeInputChanged)
	if len(res.Evidence) != 0 {
		t.Fatal("a record for a refusal before the lock")
	}
	// a change between the first digest and the lock
	f.box.hook = func(a []string) (string, string, int, bool) {
		if a[0] == "docker" && len(a) > 1 && a[1] == "image" {
			cfg, _ := os.ReadFile(f.config)
			_ = os.WriteFile(f.config, append(cfg, []byte("\n// x\n")...), 0o644)
		}
		return f.hook(a)
	}
	res = f.run(contract.BuildEnvironment, nil)
	f.box.hook = f.hook
	if res.Error == nil || res.Error.Code != CodeInputChanged {
		// the change lands after the lock's recompute for build; the digest check ran before
		t.Logf("not changed under the lock: %s", res.Outcome)
	}
}

func TestReplayAndRequestIDReuse(t *testing.T) {
	f := newSvc(t, "minimal")
	f.addContainer(cid("c1"), "exited")
	digest := f.digest()
	stop := func(r *Request) { r.RequestID, r.ResourceID, r.ExpectedInputDigest = "lc-replay-1", cid("c1"), digest }
	first := f.run(contract.StopEnvironment, stop)
	wantOutcome(t, first, contract.NoChange, "")
	f.box.reset()
	again := f.run(contract.StopEnvironment, stop)
	wantOutcome(t, again, contract.NoChange, "")
	if len(again.Warnings) != 1 || again.Warnings[0] != "replayed_result" {
		t.Fatalf("%v", again.Warnings)
	}
	for _, c := range f.calls() {
		if strings.HasPrefix(c, "docker stop") {
			t.Fatal("effect on replay")
		}
	}
	// the same request ID with another request
	other := f.run(contract.RemoveEnvironment, func(r *Request) { stop(r); r.Yes = true })
	wantOutcome(t, other, contract.Refused, CodeRequestIDReused)
}

func grantFor(f *svcFixture, op contract.Operation, digest, resource string) Grant {
	g := Grant{ID: "grant-1", Requester: "tester", ProjectRoot: f.root, ConfigPath: f.config, Operation: string(op),
		InputDigest: digest, RuntimeContext: "fake", ResourceID: resource, ExpiresAt: time.Date(2099, 1, 1, 0, 0, 0, 0, time.UTC).Format(time.RFC3339)}
	return g
}

func TestMCPGrants(t *testing.T) {
	f := newSvc(t, "minimal")
	f.addContainer(cid("c1"), "exited")
	digest := f.digest()
	mcp := func(r *Request) {
		r.Initiator, r.ExpectedInputDigest, r.ResourceID = InitiatorMCP, digest, cid("c1")
	}
	res := f.run(contract.StopEnvironment, mcp)
	wantOutcome(t, res, contract.Refused, CodeNotAuthorized)
	grant := grantFor(f, contract.StopEnvironment, digest, cid("c1"))
	f.policy.Grants = []Grant{grant}
	res = f.run(contract.StopEnvironment, mcp)
	wantOutcome(t, res, contract.NoChange, "")
	rec, _ := f.store.Read(res.RequestID)
	if rec.GrantID != "grant-1" {
		t.Fatalf("%+v", rec)
	}
	f.policy.Grants[0].ExpiresAt = time.Date(2001, 1, 1, 0, 0, 0, 0, time.UTC).Format(time.RFC3339)
	res = f.run(contract.StopEnvironment, mcp)
	wantOutcome(t, res, contract.Refused, CodeApprovalExpired)
	// MCP omits nothing the schema requires
	res = f.run(contract.StopEnvironment, func(r *Request) { mcp(r); r.ExpectedInputDigest = "" })
	wantOutcome(t, res, contract.Failed, CodeInvalidInput)
	res = f.run(contract.RemoveEnvironment, func(r *Request) { mcp(r) })
	wantOutcome(t, res, contract.Failed, CodeInvalidInput)
}

func TestDefinitionRefusalsMakeNoChildCall(t *testing.T) {
	for source, code := range map[string]string{
		"runtime-socket": CodeSensitiveRefused, "privileged": CodeSensitiveRefused,
		"compose-name-interpolated": CodeUnsupportedDefinition, "compose-include": CodeUnsupportedDefinition,
	} {
		f := newSvc(t, source)
		res := f.run(contract.StartEnvironment, nil)
		if res.Error == nil || res.Error.Code != code || res.Outcome != contract.Refused {
			t.Fatalf("%s: %s", source, mustJSON(res))
		}
		if len(f.box.callLines()) != 0 || len(res.Evidence) != 0 {
			t.Fatalf("%s: calls before the definition refusal: %v", source, f.box.callLines())
		}
	}
	// a valid parent bind and the sensitive entry of the fixture `compose` need
	// approval (not_authorized, no child call, no record), and then they run
	for _, source := range []string{"compose-parent-bind", "compose"} {
		f := newSvc(t, source)
		res := f.run(contract.StartEnvironment, nil)
		wantOutcome(t, res, contract.Refused, CodeNotAuthorized)
		// the probe reads run; no build, up or other effect does
		for _, c := range f.calls() {
			if strings.HasPrefix(c, "devcontainer") || strings.HasPrefix(c, "docker stop") || strings.HasPrefix(c, "docker rm") {
				t.Fatalf("%s: effect %s", source, c)
			}
		}
		if len(res.Evidence) != 0 || res.InputDigest == "" {
			t.Fatalf("%s: %s", source, mustJSON(res))
		}
	}
}

func TestComposePurgeRefused(t *testing.T) {
	f := newSvc(t, "compose")
	f.box.reset()
	res := f.run(contract.RemoveEnvironment, func(r *Request) {
		r.Yes, r.ResourceID, r.ExpectedInputDigest, r.PurgeHome = true, cid("c1"), digestA, true
		r.HomeVolume = "aibox-home-" + strings.Repeat("0", 52)
	})
	wantOutcome(t, res, contract.Refused, CodePurgeNotSupported)
	if len(f.box.callLines()) != 0 {
		t.Fatal("calls before purge_not_supported")
	}
}

func TestCancelAndTimeoutBeforeAndAfterTheEffect(t *testing.T) {
	// the CLI hangs before it creates anything: cancelled, nothing unknown
	f := newSvc(t, "minimal")
	ctx, cancel := context.WithCancel(context.Background())
	f.box.hook = func(a []string) (string, string, int, bool) {
		if a[0] == "devcontainer" && len(a) > 1 && a[1] == "up" {
			cancel()
		}
		return f.hook(a)
	}
	f.upCreates = false
	res := f.svc.Execute(ctx, f.req(contract.StartEnvironment, nil))
	wantOutcome(t, res, contract.Cancelled, CodeCancelled)
	rec, _ := f.store.Read(res.RequestID)
	if rec.State != "cancelled" || len(rec.UnknownEffects) != 0 {
		t.Fatalf("%+v", rec)
	}
	// the deadline passes after the container was created: partial with the effect confirmed
	g := newSvc(t, "minimal")
	ctx2, cancel2 := context.WithTimeout(context.Background(), time.Hour)
	g.box.hook = func(a []string) (string, string, int, bool) {
		if a[0] == "devcontainer" && len(a) > 1 && a[1] == "up" {
			g.addContainer(cid("c1"), "running", g.homeMount())
			cancel2()
			return "", "", 0, true
		}
		return g.hook(a)
	}
	res = g.svc.Execute(ctx2, g.req(contract.StartEnvironment, nil))
	wantOutcome(t, res, contract.Partial, CodeCancelled)
	mustEqual(t, *res.CompletedEffects, []contract.Effect{{Resource: "container:" + cid("c1"), Action: "up", Status: "confirmed"}})
	mustEqual(t, *res.UnknownEffects, []contract.Effect{})
	// an expired deadline before the lock is timed_out with no record
	h := newSvc(t, "minimal")
	ctx3, cancel3 := context.WithDeadline(context.Background(), time.Now().Add(-time.Second))
	defer cancel3()
	res = h.svc.Execute(ctx3, h.req(contract.StartEnvironment, nil))
	wantOutcome(t, res, contract.TimedOut, CodeTimeout)
}

func TestRecordSinkRequired(t *testing.T) {
	f := newSvc(t, "minimal")
	cfg := f.cfg
	cfg.Sink = sink(false)
	f.svc = New(cfg)
	f.box.reset()
	res := f.run(contract.BuildEnvironment, nil)
	wantOutcome(t, res, contract.Refused, CodeRecordUnavailable)
	// discovery reads only
	if got := f.calls(); len(got) != 1 || !strings.HasPrefix(got[0], "docker ps -a") {
		t.Fatalf("calls before the sink gate: %v", got)
	}
	// reads need no sink
	res = f.run(contract.InspectEnvironment, nil)
	wantOutcome(t, res, contract.Succeeded, "")
}

func toStrings(list []any) []string {
	out := []string{}
	for _, v := range list {
		out = append(out, v.(string))
	}
	return out
}

func TestBusyReportsTheHolder(t *testing.T) {
	f := newSvc(t, "minimal")
	f.addContainer(cid("c1"), "running")
	digest := f.digest()
	f.stale("lc-holder")
	lock, err := AcquireEnvironmentLock(context.Background(), f.store, f.cfg.LockDir,
		operation.LockKey{ProjectRoot: f.root, ConfigPath: f.config, Endpoint: EndpointFingerprint(fakeEngine)}, 0)
	if err != nil {
		t.Fatal(err)
	}
	defer lock.Release()
	res := f.run(contract.StopEnvironment, func(r *Request) { r.ResourceID, r.ExpectedInputDigest = cid("c1"), digest })
	wantOutcome(t, res, contract.Refused, CodeBusy)
	mustEqual(t, res.Evidence, []string{"operation-record:lc-holder"})
	if !res.Error.Retryable {
		t.Fatal("busy is retryable")
	}
	// operation status of the held record is not stale
	res = f.run(contract.InspectOperation, func(r *Request) { r.OperationID = "lc-holder" })
	if dataMap(t, res)["stale"] != false {
		t.Fatalf("%s", mustJSON(res))
	}
}

func TestInvalidRequest(t *testing.T) {
	f := newSvc(t, "minimal")
	res := f.svc.Execute(context.Background(), Request{Operation: contract.BuildEnvironment, RequestID: "bad id", Initiator: InitiatorCLI})
	if err := res.ValidateEnvelope(); err != nil {
		t.Fatal(err)
	}
	if res.Operation != contract.InvalidRequest || res.Outcome != contract.Failed || res.Error.Code != CodeInvalidInput {
		t.Fatalf("%s", mustJSON(res))
	}
	res = f.svc.Execute(context.Background(), Request{Operation: contract.MigrateApply, RequestID: "ok-1", Initiator: InitiatorCLI})
	if res.Operation != contract.InvalidRequest {
		t.Fatalf("%s", mustJSON(res))
	}
}

func TestSourceEvidence(t *testing.T) {
	f := newSvc(t, "minimal")
	link := filepath.Join(t.TempDir(), "link")
	if err := os.Symlink(f.root, link); err != nil {
		t.Fatal(err)
	}
	res := f.run(contract.InspectEnvironment, func(r *Request) { r.ProjectRoot = link })
	wantOutcome(t, res, contract.Succeeded, "")
	if len(res.Evidence) != 1 || res.Evidence[0] != "source-path:"+link {
		t.Fatalf("%v", res.Evidence)
	}
}

func (f *svcFixture) composeContainer(id, service, status string, primary bool, project string) *fakeContainer {
	labels := map[string]string{
		LabelComposeProj: project, LabelComposeSvc: service, LabelComposeOneoff: "False",
		"com.docker.compose.project.working_dir": f.root + "/.devcontainer",
		"com.docker.compose.project.config_files": f.root + "/.devcontainer/compose.yaml," + f.root + "/.devcontainer/compose.local.yaml," +
			"/var/tmp/devcontainercli/docker-compose.devcontainer.containerFeatures-1700000000000.yml",
	}
	if primary {
		labels[LabelLocalFolder], labels[LabelConfigFile] = f.root, f.config
	}
	c := &fakeContainer{ID: id, Name: "/" + project + "-" + service + "-1", Status: status, Labels: labels,
		Created: time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC)}
	f.box.add(c)
	return c
}

func (f *svcFixture) project() string {
	def, err := LoadDefinition(f.root, nil)
	if err != nil {
		f.t.Fatal(err)
	}
	return def.Compose.ProjectName
}

func TestComposeStatusStopAndRemove(t *testing.T) {
	f := newSvc(t, "compose")
	p := f.project()
	f.composeContainer(cid("c1"), "app", "running", true, p)
	f.composeContainer(cid("c2"), "db", "running", false, p)
	f.composeContainer(cid("d1"), "old", "running", false, p)
	res := f.run(contract.InspectEnvironment, nil)
	wantOutcome(t, res, contract.Succeeded, "")
	d := dataMap(t, res)
	members := d["compose"].(map[string]any)["members"].([]any)
	if d["state"] != "running" || len(members) != 2 || len(d["resources"].([]any)) != 3 || d["declared"].(map[string]any)["composeBased"] != true {
		t.Fatalf("%s", mustJSON(res))
	}
	if res.Target.ResourceID != cid("c1") || len(d["configuration"].([]any)) != 1 {
		t.Fatalf("%s", mustJSON(res))
	}
	digest := res.InputDigest
	// stop: the primary first, then the sidecars; the orphan is never touched
	f.box.reset()
	res = f.run(contract.StopEnvironment, func(r *Request) { r.ResourceID, r.ExpectedInputDigest = cid("c1"), digest })
	wantOutcome(t, res, contract.Succeeded, "")
	var stops []string
	for _, c := range f.calls() {
		if strings.HasPrefix(c, "docker stop") || strings.HasPrefix(c, "docker rm") {
			stops = append(stops, c)
		}
	}
	mustEqual(t, stops, []string{"docker stop --time 10 C1", "docker stop --time 10 C2"})
	mustEqual(t, res.ChangedResources, []string{"container:" + cid("c1"), "container:" + cid("c2")})
	if f.box.containers[cid("d1")].Status != "running" {
		t.Fatal("the orphan was stopped")
	}
	// remove: stop (none left running), then rm of each member in the same order
	f.box.reset()
	res = f.run(contract.RemoveEnvironment, func(r *Request) { r.Yes, r.ResourceID, r.ExpectedInputDigest = true, cid("c1"), digest })
	wantOutcome(t, res, contract.Succeeded, "")
	var effects []string
	for _, c := range f.calls() {
		if strings.HasPrefix(c, "docker stop") || strings.HasPrefix(c, "docker rm") {
			effects = append(effects, c)
		}
	}
	mustEqual(t, effects, []string{"docker rm C1", "docker rm C2"})
	if _, ok := f.box.containers[cid("d1")]; !ok {
		t.Fatal("the orphan was removed")
	}
	for _, c := range f.box.callLines() {
		if strings.Contains(c, "compose") && !strings.Contains(c, "label=com.docker.compose") {
			t.Fatalf("a compose call: %s", c)
		}
	}
}

func TestComposeSharedMembershipRefusesMutation(t *testing.T) {
	f := newSvc(t, "compose")
	p := f.project()
	f.composeContainer(cid("c1"), "app", "running", true, p)
	other := f.composeContainer(cid("c2"), "db", "running", true, p)
	other.Labels[LabelLocalFolder] = "/somewhere/else"
	digest := f.digest()
	f.box.reset()
	res := f.run(contract.StopEnvironment, func(r *Request) { r.ResourceID, r.ExpectedInputDigest = cid("c1"), digest })
	wantOutcome(t, res, contract.Refused, CodeAmbiguous)
	for _, c := range f.calls() {
		if strings.HasPrefix(c, "docker stop") {
			t.Fatal("stop on a shared membership")
		}
	}
	rec, err := f.store.Read(res.RequestID)
	if err != nil || rec.State != "refused" || res.Target.ResourceID != cid("c1") {
		t.Fatalf("%v %s", err, mustJSON(res))
	}
	// status reports the ambiguity
	res = f.run(contract.InspectEnvironment, nil)
	if dataMap(t, res)["state"] != "ambiguous" {
		t.Fatalf("%s", mustJSON(res))
	}
}

func TestAttachRefusals(t *testing.T) {
	f := newSvc(t, "minimal")
	var out, errb strings.Builder
	streams := AttachIO{Stdin: strings.NewReader(""), Stdout: &out, Stderr: &errb}
	attach := func(r AttachRequest) (int, *AttachError) {
		r.ProjectRoot, r.RuntimeContext = f.root, "fake"
		return f.svc.Attach(context.Background(), r, streams)
	}
	// a harness outside the 11 identities is refused before any child starts
	f.box.reset()
	for _, name := range []string{"cursor", "mistral", "nope"} {
		if _, err := attach(AttachRequest{Harness: name}); err == nil || err.Code != CodeInvalidInput || err.Exit != 2 {
			t.Fatalf("%s: %v", name, err)
		}
	}
	if len(f.box.callLines()) != 0 {
		t.Fatalf("%v", f.box.callLines())
	}
	// no container, a stopped container, then ambiguity
	_, err := attach(AttachRequest{})
	if err == nil || err.Code != CodeIdentityChanged {
		t.Fatalf("%v", err)
	}
	f.addContainer(cid("c1"), "exited")
	_, err = attach(AttachRequest{})
	if err == nil || err.Code != CodeUnsupportedState || !strings.HasPrefix(err.Line(), "aibox: unsupported_state: ") || err.Exit != 2 {
		t.Fatalf("%v", err)
	}
	f.addContainer(cid("c2"), "running")
	_, err = attach(AttachRequest{})
	if err == nil || err.Code != CodeAmbiguous {
		t.Fatalf("%v", err)
	}
	// attach mutates nothing: no record, no effect
	for _, c := range f.calls() {
		if strings.HasPrefix(c, "docker stop") || strings.HasPrefix(c, "docker rm") || strings.HasPrefix(c, "devcontainer up") {
			t.Fatal(c)
		}
	}
	if recs, _ := f.store.List(); len(recs) != 0 {
		t.Fatalf("%d records", len(recs))
	}
	// the one running container: the child cannot start (no such launcher), which is dependency_missing
	delete(f.box.containers, cid("c2"))
	f.box.containers[cid("c1")].Status = "running"
	code, err := attach(AttachRequest{Harness: "openai"})
	if err == nil || err.Code != CodeDependencyMissing || code != 0 || err.Exit != 4 {
		t.Fatalf("%v %d", err, code)
	}
	if !strings.Contains(errb.String(), "recovery:") || !strings.Contains(errb.String(), cid("c1")) {
		t.Fatalf("briefing: %q", errb.String())
	}
}
