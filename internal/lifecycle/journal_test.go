package lifecycle

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/operation"
)

var (
	digestA = "sha256:" + strings.Repeat("a", 64)
	digestB = "sha256:" + strings.Repeat("b", 64)
)

func openStore(t *testing.T) *operation.OperationRecordStore {
	t.Helper()
	dir := filepath.Join(t.TempDir(), "operations")
	if err := os.Mkdir(dir, 0o700); err != nil {
		t.Fatal(err)
	}
	store, err := operation.OpenOperationRecordStore(dir)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = store.Close() })
	return store
}

type clock struct{ t time.Time }

func (c *clock) now() time.Time { c.t = c.t.Add(time.Second); return c.t }

func newClock() *clock { return &clock{t: time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC)} }

func header(id string, op contract.Operation) Header {
	return Header{OperationID: id, RequestFingerprint: digestB, Operation: op, ProjectRoot: testRoot, ConfigPath: testConfig,
		InputDigest: digestA, PolicyDigest: digestA, GrantID: "cli-" + id}
}

func resultFor(id string, op contract.Operation, outcome contract.Outcome) *contract.Result {
	r := &contract.Result{
		SchemaVersion: contract.ResultSchemaVersion, Operation: op, RequestID: id,
		Actors: contract.Actors{Initiator: "cli", Executor: Executor}, Outcome: outcome,
		ChangedResources: []string{}, Warnings: []string{}, Evidence: []string{},
	}
	switch outcome {
	case contract.Succeeded, contract.NoChange, contract.RebuildRequired:
		r.Target = &contract.Target{Scope: "operator", WorkspaceRoot: testRoot}
		r.InputDigest = digestA
		r.Data = map[string]any{}
	default:
		r.Error = newError(CodeInternal, outcome, "x")
		if outcome == contract.Partial {
			r.CompletedEffects, r.UnknownEffects = &[]contract.Effect{}, &[]contract.Effect{}
		}
	}
	return r
}

func TestRequestFingerprint(t *testing.T) {
	a, err := RequestFingerprint(map[string]any{"requestId": "one", "operation": "stop_environment", "resourceId": "<x>&", "noCache": false})
	if err != nil {
		t.Fatal(err)
	}
	b, _ := RequestFingerprint(map[string]any{"noCache": false, "resourceId": "<x>&", "operation": "stop_environment", "requestId": "two"})
	c, _ := RequestFingerprint(map[string]any{"noCache": true, "resourceId": "<x>&", "operation": "stop_environment"})
	if a != b || a == c || !strings.HasPrefix(a, "sha256:") || len(a) != 71 {
		t.Fatalf("%s %s %s", a, b, c)
	}
}

func TestJournalSequenceRemove(t *testing.T) {
	store := openStore(t)
	clk := newClock()
	id := "lc-1"
	j, err := OpenJournal(store, header(id, contract.RemoveEnvironment), clk.now)
	if err != nil {
		t.Fatal(err)
	}
	read := func() operation.OperationRecord {
		r, err := store.Read(id)
		if err != nil {
			t.Fatal(err)
		}
		return r
	}
	if r := read(); r.State != "validated" || r.LastConfirmedStep != StepValidated || r.Executor != "aibox" {
		t.Fatalf("%+v", r)
	}
	must := func(err error) {
		t.Helper()
		if err != nil {
			t.Fatal(err)
		}
	}
	must(j.Authorize())
	must(j.Revalidated())
	if r := read(); r.State != "authorized" || r.LastConfirmedStep != StepRevalidated {
		t.Fatalf("%+v", r)
	}
	cid := hexID("1")
	j.SetResources([]operation.Resource{{Kind: "container", ID: cid, Role: "primary", State: "running", Owned: true}})
	must(j.WriteAhead("container:"+cid, "stop"))
	if r := read(); r.State != "executing" || len(r.UnknownEffects) != 1 || r.UnknownEffects[0].Status != "unknown" || len(r.CompletedEffects) != 0 {
		t.Fatalf("write-ahead %+v", r)
	}
	must(j.Confirm("container:"+cid, "", "stop", StepStop))
	must(j.WriteAhead("container:"+cid, "remove"))
	must(j.Confirm("container:"+cid, "", "remove", StepRemove))
	must(j.Inspected())
	res := resultFor(id, contract.RemoveEnvironment, contract.Succeeded)
	must(j.Finish(res))
	r := read()
	if r.State != "succeeded" || len(r.UnknownEffects) != 0 || len(r.CompletedEffects) != 2 || r.Result == nil || r.LastConfirmedStep != StepInspected {
		t.Fatalf("%+v", r)
	}
	// a terminal record is immutable
	if err := j.Authorize(); err == nil {
		t.Fatal("a terminal record was changed")
	} else {
		var save *SaveError
		if !errors.As(err, &save) {
			t.Fatalf("not a SaveError: %v", err)
		}
	}
}

func TestJournalWriteAheadRejectsMalformedEffect(t *testing.T) {
	store := openStore(t)
	j, _ := OpenJournal(store, header("lc-2", contract.StopEnvironment), nil)
	_ = j.Authorize()
	if err := j.WriteAhead("container:short", "stop"); err == nil {
		t.Fatal("accepted a short ID")
	}
	if err := j.WriteAhead("container:unresolved", "kill"); err == nil {
		t.Fatal("accepted an unknown action")
	}
	if err := j.WriteAhead("volume:aibox-home-"+strings.Repeat("0", 52), "purge"); err != nil {
		t.Fatal(err)
	}
}

func TestFinishEarlyTerminalRoutes(t *testing.T) {
	cases := []struct {
		name    string
		prepare func(j *Journal)
		outcome contract.Outcome
		state   string
	}{
		{"no_change from authorized", func(j *Journal) { _ = j.Authorize(); _ = j.Revalidated() }, contract.NoChange, "no_change"},
		{"refused from validated", func(j *Journal) {}, contract.Refused, "refused"},
		{"refused from authorized", func(j *Journal) { _ = j.Authorize() }, contract.Refused, "refused"},
		{"failed from authorized", func(j *Journal) { _ = j.Authorize() }, contract.Failed, "failed"},
		{"succeeded from executing", func(j *Journal) { _ = j.Authorize(); _ = j.WriteAhead("image:unresolved", "build") }, contract.Succeeded, "succeeded"},
		{"cancelled from authorized", func(j *Journal) { _ = j.Authorize() }, contract.Cancelled, "cancelled"},
		{"cancelled from validated", func(j *Journal) {}, contract.Cancelled, "cancelled"},
		{"rebuild_required from authorized", func(j *Journal) { _ = j.Authorize() }, contract.RebuildRequired, "rebuild_required"},
		{"partial from executing", func(j *Journal) { _ = j.Authorize(); _ = j.WriteAhead("image:unresolved", "build") }, contract.Partial, "partial"},
		{"timed_out from executing", func(j *Journal) { _ = j.Authorize(); _ = j.WriteAhead("image:unresolved", "build") }, contract.TimedOut, "timed_out"},
	}
	for i, c := range cases {
		store := openStore(t)
		id := "lc-" + string(rune('a'+i))
		j, err := OpenJournal(store, header(id, contract.BuildEnvironment), nil)
		if err != nil {
			t.Fatal(err)
		}
		c.prepare(j)
		if err := j.Finish(resultFor(id, contract.BuildEnvironment, c.outcome)); err != nil {
			t.Errorf("%s: %v", c.name, err)
			continue
		}
		if got, _ := store.Read(id); got.State != c.state {
			t.Errorf("%s: state %s", c.name, got.State)
		}
	}
}

func fakeObserver(f *fakeBox, spec EnvSpec) RuntimeObserver {
	return RuntimeObserver{Runtime: newTestRuntime(f, testRoot, testConfig), Spec: spec}
}

// staleRecord writes a non-terminal record with the given unknown effects.
func staleRecord(t *testing.T, store *operation.OperationRecordStore, id string, op contract.Operation, state string, resources []operation.Resource, completed, unknown []contract.Effect) {
	t.Helper()
	staleRecordAt(t, store, testRoot, testConfig, id, op, state, resources, completed, unknown)
}

func staleRecordAt(t *testing.T, store *operation.OperationRecordStore, root, config, id string, op contract.Operation, state string, resources []operation.Resource, completed, unknown []contract.Effect) {
	t.Helper()
	h := header(id, op)
	h.ProjectRoot, h.ConfigPath = root, config
	if completed == nil {
		completed = []contract.Effect{}
	}
	if unknown == nil {
		unknown = []contract.Effect{}
	}
	if resources == nil {
		resources = []operation.Resource{}
	}
	j, err := OpenJournal(store, h, newClock().now)
	if err != nil {
		t.Fatal(err)
	}
	if state != "validated" {
		_ = j.Authorize()
	}
	j.SetResources(resources)
	if state == "executing" || state == "inspected" {
		_ = j.WriteAhead("image:unresolved", "build")
		j.rec.CompletedEffects, j.rec.UnknownEffects = completed, unknown
		_ = j.save()
		if state == "inspected" {
			_ = j.Inspected()
		}
	}
}

func effect(resource, action, status string) contract.Effect {
	return contract.Effect{Resource: resource, Action: action, Status: status}
}

func TestReconcileRemoveStale(t *testing.T) {
	store := openStore(t)
	f := newFakeBox()
	cid := hexID("1")
	res := []operation.Resource{{Kind: "container", ID: cid, Role: "primary", State: "stopped", Owned: true}}
	// record.executing-stale: stop confirmed, remove unknown
	staleRecord(t, store, "lc-s06-1", contract.RemoveEnvironment, "executing", res,
		[]contract.Effect{effect("container:"+cid, "stop", "confirmed")}, []contract.Effect{effect("container:"+cid, "remove", "unknown")})

	// the container still exists: the remove did not happen and is dropped
	f.add(&fakeContainer{ID: cid, Status: "exited", Labels: labelsFor(nil)})
	done, err := Reconcile(context.Background(), ReconcileParams{Store: store, Self: "new", Root: testRoot, ConfigPath: testConfig, RuntimeCtx: "fake", Observer: fakeObserver(f, nativeSpec())})
	if err != nil || len(done) != 1 || done[0].State != "partial" {
		t.Fatalf("%v %+v", err, done)
	}
	rec, _ := store.Read("lc-s06-1")
	if rec.State != "partial" || rec.LastConfirmedStep != StepReconciled || len(rec.UnknownEffects) != 0 || len(rec.CompletedEffects) != 1 || rec.Result == nil {
		t.Fatalf("not promoted: %+v", rec)
	}
	if rec.Result.Outcome != contract.Partial || rec.Result.Warnings[0] != "interrupted_operation_reconciled" || rec.Result.Actors.Initiator != "cli" || rec.Result.RequestID != "lc-s06-1" {
		t.Fatalf("result %+v", rec.Result)
	}
	// terminal now: a second reconciliation does nothing
	if done, err := Reconcile(context.Background(), ReconcileParams{Store: store, Self: "new", Root: testRoot, ConfigPath: testConfig, Observer: fakeObserver(f, nativeSpec())}); err != nil || len(done) != 0 {
		t.Fatalf("%v %+v", err, done)
	}

	// the container is absent: the remove is promoted
	store2 := openStore(t)
	staleRecord(t, store2, "lc-s06-2", contract.RemoveEnvironment, "executing", res,
		[]contract.Effect{effect("container:"+cid, "stop", "confirmed")}, []contract.Effect{effect("container:"+cid, "remove", "unknown")})
	delete(f.containers, cid)
	if _, err := Reconcile(context.Background(), ReconcileParams{Store: store2, Self: "new", Root: testRoot, ConfigPath: testConfig, Observer: fakeObserver(f, nativeSpec())}); err != nil {
		t.Fatal(err)
	}
	rec, _ = store2.Read("lc-s06-2")
	if len(rec.UnknownEffects) != 0 || len(rec.CompletedEffects) != 2 || rec.CompletedEffects[1].Action != "remove" || rec.CompletedEffects[1].Status != "confirmed" || rec.Resources[0].State != "absent" {
		t.Fatalf("%+v", rec)
	}
	if !RemovedByRecord([]operation.OperationRecord{rec}, cid) {
		t.Fatal("LC-139 evidence missing after promotion")
	}
	mustEqual(t, f.callLines()[len(f.callLines())-1:], []string{"docker ps -a --no-trunc --filter id=" + cid + " --format {{.ID}}"})
}

func TestReconcileStopObservation(t *testing.T) {
	cid := hexID("1")
	for _, tc := range []struct {
		status    string
		present   bool
		completed int
	}{{"exited", true, 1}, {"running", true, 0}, {"", false, 1}} {
		store := openStore(t)
		f := newFakeBox()
		if tc.present {
			f.add(&fakeContainer{ID: cid, Status: tc.status, Labels: labelsFor(nil)})
		}
		staleRecord(t, store, "lc-st", contract.StopEnvironment, "executing", []operation.Resource{{Kind: "container", ID: cid, Role: "primary", State: "running", Owned: true}},
			nil, []contract.Effect{effect("container:"+cid, "stop", "unknown")})
		if _, err := Reconcile(context.Background(), ReconcileParams{Store: store, Root: testRoot, ConfigPath: testConfig, Observer: fakeObserver(f, nativeSpec())}); err != nil {
			t.Fatal(err)
		}
		rec, _ := store.Read("lc-st")
		if len(rec.CompletedEffects) != tc.completed || len(rec.UnknownEffects) != 0 {
			t.Errorf("%s/%v: %+v", tc.status, tc.present, rec)
		}
	}
}

func TestReconcileUpCreation(t *testing.T) {
	cid := hexID("c")
	run := func(containers ...*fakeContainer) (operation.OperationRecord, error) {
		store := openStore(t)
		f := newFakeBox()
		for _, c := range containers {
			f.add(c)
		}
		staleRecord(t, store, "lc-up", contract.StartEnvironment, "executing", []operation.Resource{},
			nil, []contract.Effect{effect("container:unresolved", "up", "unknown")})
		_, err := Reconcile(context.Background(), ReconcileParams{Store: store, Root: testRoot, ConfigPath: testConfig, Observer: fakeObserver(f, nativeSpec())})
		rec, _ := store.Read("lc-up")
		return rec, err
	}
	created := time.Date(2030, 1, 1, 0, 0, 0, 0, time.UTC)
	rec, err := run(&fakeContainer{ID: cid, Status: "running", Labels: labelsFor(nil), Created: created})
	if err != nil || len(rec.CompletedEffects) != 1 || rec.CompletedEffects[0].Resource != "container:"+cid || rec.State != "partial" {
		t.Fatalf("one candidate: %v %+v", err, rec)
	}
	if got, ok := CreationInput([]operation.OperationRecord{rec}, cid); !ok || got != digestA {
		t.Fatalf("creation input %s %v", got, ok)
	}
	// no candidate: the effect is not listed anywhere
	rec, err = run()
	if err != nil || len(rec.CompletedEffects) != 0 || len(rec.UnknownEffects) != 0 {
		t.Fatalf("no candidate: %v %+v", err, rec)
	}
	// a candidate older than the record is not the created container
	rec, err = run(&fakeContainer{ID: cid, Status: "running", Labels: labelsFor(nil), Created: time.Date(2000, 1, 1, 0, 0, 0, 0, time.UTC)})
	if err != nil || len(rec.CompletedEffects) != 0 {
		t.Fatalf("old candidate: %v %+v", err, rec)
	}
	// two candidates: recovery_required, and the record stays non-terminal
	store := openStore(t)
	f := newFakeBox()
	f.add(&fakeContainer{ID: hexID("1"), Status: "running", Labels: labelsFor(nil), Created: created})
	f.add(&fakeContainer{ID: hexID("2"), Status: "running", Labels: labelsFor(nil), Created: created})
	staleRecord(t, store, "lc-up", contract.StartEnvironment, "executing", []operation.Resource{}, nil, []contract.Effect{effect("container:unresolved", "up", "unknown")})
	_, err = Reconcile(context.Background(), ReconcileParams{Store: store, Root: testRoot, ConfigPath: testConfig, Observer: fakeObserver(f, nativeSpec())})
	code, _, _, evidence, _ := RefusalFor(err)
	if code != CodeRecoveryRequired || len(evidence) != 1 || evidence[0] != "operation-record:lc-up" {
		t.Fatalf("two candidates: %v", err)
	}
	if rec, _ := store.Read("lc-up"); IsTerminal(rec.State) {
		t.Fatal("the unresolved record was made terminal")
	}
}

func TestReconcilePurgeAndBuildAndFailedFromAuthorized(t *testing.T) {
	name := "aibox-home-" + strings.Repeat("0", 52)
	store := openStore(t)
	f := newFakeBox()
	f.volumes[name] = true
	staleRecord(t, store, "lc-p", contract.RemoveEnvironment, "executing", []operation.Resource{}, nil,
		[]contract.Effect{effect("volume:"+name, "purge", "unknown"), effect("image:unresolved", "build", "unknown")})
	if _, err := Reconcile(context.Background(), ReconcileParams{Store: store, Root: testRoot, ConfigPath: testConfig, Observer: fakeObserver(f, nativeSpec())}); err != nil {
		t.Fatal(err)
	}
	rec, _ := store.Read("lc-p")
	// the volume is present: the purge did not happen; the build stays unknown and does not block
	if len(rec.CompletedEffects) != 0 || len(rec.UnknownEffects) != 1 || rec.UnknownEffects[0].Action != "build" {
		t.Fatalf("%+v", rec)
	}
	for _, line := range f.callLines() {
		if strings.Contains(line, "volume rm") {
			t.Fatal("reconciliation ran volume rm")
		}
	}
	// a record that never reached executing becomes failed
	store2 := openStore(t)
	staleRecord(t, store2, "lc-v", contract.StopEnvironment, "validated", nil, nil, nil)
	staleRecord(t, store2, "lc-w", contract.StopEnvironment, "authorized", nil, nil, nil)
	if _, err := Reconcile(context.Background(), ReconcileParams{Store: store2, Root: testRoot, ConfigPath: testConfig, Observer: fakeObserver(f, nativeSpec())}); err != nil {
		t.Fatal(err)
	}
	for _, id := range []string{"lc-v", "lc-w"} {
		rec, _ := store2.Read(id)
		if rec.State != "failed" || rec.Result == nil || rec.Result.Outcome != contract.Failed {
			t.Errorf("%s: %+v", id, rec)
		}
	}
}

func TestReconcileSkipsOtherEnvironments(t *testing.T) {
	store := openStore(t)
	h := header("lc-other", contract.StopEnvironment)
	h.ProjectRoot = "/somewhere/else"
	h.ConfigPath = "/somewhere/else/.devcontainer/devcontainer.json"
	j, _ := OpenJournal(store, h, nil)
	_ = j.Authorize()
	done, err := Reconcile(context.Background(), ReconcileParams{Store: store, Root: testRoot, ConfigPath: testConfig, Observer: fakeObserver(newFakeBox(), nativeSpec())})
	if err != nil || len(done) != 0 {
		t.Fatalf("%v %+v", err, done)
	}
}

func TestLookupRequestReplay(t *testing.T) {
	store := openStore(t)
	cid := hexID("1")
	j, _ := OpenJournal(store, header("lc-r", contract.StopEnvironment), nil)
	_ = j.Authorize()
	j.SetResources([]operation.Resource{{Kind: "container", ID: cid, Role: "primary", State: "stopped", Owned: true}})
	check := ReplayCheck{RequestID: "lc-r", RequestFingerprint: digestB, InputDigest: digestA, ResourceID: cid,
		ObservedState: func() (string, error) { return StateStopped, nil }}

	// non-terminal: not resumed
	if r, err := LookupRequest(store, check); err != nil || r.Kind != ReplayNonTerminal {
		t.Fatalf("%v %+v", err, r)
	}
	if r, err := LookupRequest(store, ReplayCheck{RequestID: "never", RequestFingerprint: digestB}); err != nil || r.Kind != ReplayNone {
		t.Fatalf("%v %+v", err, r)
	}
	res := resultFor("lc-r", contract.StopEnvironment, contract.Succeeded)
	res.Warnings = []string{"w"}
	if err := j.Finish(res); err != nil {
		t.Fatal(err)
	}
	r, err := LookupRequest(store, check)
	if err != nil || r.Kind != ReplaySaved || strings.Join(r.Result.Warnings, ",") != "w,replayed_result" {
		t.Fatalf("%v %+v", err, r)
	}
	reused := func(c ReplayCheck) {
		t.Helper()
		_, err := LookupRequest(store, c)
		if code, _, _, _, _ := RefusalFor(err); code != CodeRequestIDReused {
			t.Fatalf("want request_id_reused, got %v", err)
		}
	}
	other := check
	other.RequestFingerprint = digestA
	reused(other)
	other = check
	other.InputDigest = digestB
	reused(other)
	other = check
	other.ObservedState = func() (string, error) { return StateRunning, nil }
	reused(other)
	other = check
	other.ResourceID = hexID("2")
	reused(other)
}

func TestRecordQueries(t *testing.T) {
	a, b, c := hexID("a"), hexID("b"), hexID("c")
	recs := []operation.OperationRecord{
		{OperationID: "r1", Operation: contract.StartEnvironment, State: "succeeded", InputDigest: digestA,
			Resources:        []operation.Resource{{Kind: "container", ID: a, Role: "primary"}, {Kind: "container", ID: b, Role: "sidecar"}, {Kind: "image", ID: "sha256:" + strings.Repeat("e", 64)}},
			CompletedEffects: []contract.Effect{effect("container:"+a, "up", "confirmed")}},
		{OperationID: "r2", Operation: contract.StopEnvironment, State: "executing", UnknownEffects: []contract.Effect{effect("container:"+c, "stop", "unknown")}},
	}
	if rec, ok := NewestNonTerminal(recs); !ok || rec.OperationID != "r2" {
		t.Fatal("newest non-terminal")
	}
	ids := RecordedContainerIDs(recs)
	if !ids[a] || !ids[b] || !ids[c] || len(ids) != 3 {
		t.Fatalf("%v", ids)
	}
	if members := LatestMembers(recs); len(members) != 2 {
		t.Fatalf("%v", members)
	}
	if in, ok := CreationInput(recs, a); !ok || in != digestA {
		t.Fatal("creation input")
	}
	if _, ok := CreationInput(recs, b); ok {
		t.Fatal("creation input of a container that no record created")
	}
	if RemovedByRecord(recs, a) {
		t.Fatal("removed without evidence")
	}
}
