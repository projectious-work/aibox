package migrate

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/operation"
)

// TestTheRecordOfAKilledRunIsClosed: the next apply or rollback of the plan closes the record that a killed run left in
// executing with the interruption classification of operation-core@v1, under the lock.
func TestTheRecordOfAKilledRunIsClosed(t *testing.T) {
	probe := newEnv(t, "c01-minimal")
	effects := countEffects(t, probe, filepath.Join(probe.dir, "probe"), false)
	outcomes := map[string]int{}
	for k := 0; k < effects; k++ {
		e := newEnv(t, "c01-minimal")
		store, err := openStore(t, e.dir)
		if err != nil {
			t.Fatal(err)
		}
		before := treeHash(t, e.root)
		killed := e.service(e.state)
		killed.Store = store
		killed.Seams.HasFaults, killed.Seams.Faults = true, Faults{CrashAfter: k, IOErrorAt: -1}
		if !crashed(func() { e.apply(killed, e.digest) }) {
			t.Fatalf("no crash at %d", k)
		}
		first, err := store.Read("req-1")
		if err != nil || first.State != "executing" {
			store.Close()
			continue // killed before the record said executing: it holds no effect
		}
		after := treeHash(t, e.root)
		touched := after != before
		next := e.service(e.state)
		next.Store = store
		if r := e.apply(next, e.digest); r.Outcome != contract.Succeeded && r.Outcome != contract.NoChange {
			t.Fatalf("resume after %d: %s %+v", k, r.Outcome, r.Error)
		}
		closed, err := store.Read("req-1")
		if err != nil {
			t.Fatal(err)
		}
		outcomes[closed.State]++
		if closed.State != "partial" && closed.State != "cancelled" || closed.Result == nil || string(closed.Result.Outcome) != closed.State || closed.LastConfirmedStep != "reconciled" {
			t.Fatalf("after %d: %+v", k, closed)
		}
		if touched && closed.State != "partial" {
			t.Errorf("after %d the tree changed, the record says %s\n%s\n---\n%s", k, closed.State, before, after)
		}
		store.Close()
	}
	if outcomes["partial"] == 0 || outcomes["cancelled"] == 0 {
		t.Errorf("classifications: %v", outcomes)
	}
}

// TestARecordOfAnotherPlanStays: only records of the same project, plan digest and migrate operation are closed.
func TestARecordOfAnotherPlanStays(t *testing.T) {
	e := newEnv(t, "c01-minimal")
	store, err := openStore(t, e.dir)
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	killed := e.service(e.state)
	killed.Store = store
	killed.Seams.HasFaults, killed.Seams.Faults = true, Faults{CrashAfter: 3, IOErrorAt: -1}
	if !crashed(func() { e.apply(killed, e.digest) }) {
		t.Fatal("no crash")
	}
	rec, err := store.Read("req-1")
	if err != nil || rec.State != "executing" {
		t.Fatalf("%v %+v", err, rec)
	}
	other := newEnv(t, "c01-minimal")
	svc := other.service(other.state)
	svc.Store = store
	if r := other.apply(svc, other.digest); r.Outcome != contract.Succeeded {
		t.Fatalf("%s %+v", r.Outcome, r.Error)
	}
	if rec, _ = store.Read("req-1"); rec.State != "executing" {
		t.Errorf("the record of the other project is %s", rec.State)
	}
}

// Verification F6: a request that names no plan, or not this one, closes no record; only a validated one does.
func TestARequestThatIsNotOfThePlanClosesNoRecord(t *testing.T) {
	e := newEnv(t, "c02-full")
	store, err := openStore(t, e.dir)
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	// the first crash point at which the record says executing and an output is activated
	killed := e.service(e.state)
	killed.Store = store
	killed.Seams.HasFaults, killed.Seams.Faults = true, Faults{CrashAfter: 30, IOErrorAt: -1}
	if !crashed(func() { e.apply(killed, e.digest) }) {
		t.Fatal("no crash")
	}
	if rec, err := store.Read("req-1"); err != nil || rec.State != "executing" {
		t.Fatalf("%v %+v", err, rec)
	}
	svc := e.service(e.state)
	svc.Store = store
	other := "sha256:" + strings.Repeat("0", 64)
	for name, call := range map[string]func() contract.Result{
		"rollback, unknown plan": func() contract.Result {
			return svc.Rollback(context.Background(), RollbackRequest{Meta: e.req(), ProjectRoot: e.root, PlanID: "mg-nonexistent", ExpectedInputDigest: e.digest, Confirmed: true})
		},
		"rollback, other digest": func() contract.Result {
			return svc.Rollback(context.Background(), RollbackRequest{Meta: e.req(), ProjectRoot: e.root, PlanID: e.planID, ExpectedInputDigest: other, Confirmed: true})
		},
		"apply, unknown plan": func() contract.Result {
			return svc.Apply(context.Background(), ApplyRequest{Meta: e.req(), ProjectRoot: e.root, PlanID: "mg-nonexistent", ExpectedInputDigest: e.digest, Confirmed: true})
		},
	} {
		if r := call(); r.Error == nil {
			t.Fatalf("%s: %s", name, r.Outcome)
		}
		if rec, _ := store.Read("req-1"); rec.State != "executing" {
			t.Errorf("%s closed the record: %s", name, rec.State)
		}
	}
	if r := e.rollback(svc); r.Outcome != contract.Succeeded {
		t.Fatalf("rollback: %s %+v", r.Outcome, r.Error)
	}
	if rec, _ := store.Read("req-1"); rec.State == "executing" {
		t.Error("the record of the plan stays open")
	}
}

// Verification round 2, F: a rollback that a damaged journal refuses still closes the record of the killed run.
func TestADamagedJournalDoesNotKeepTheRecordOpen(t *testing.T) {
	e := newEnv(t, "c02-full")
	store, err := openStore(t, e.dir)
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	killed := e.service(e.state)
	killed.Store = store
	killed.Seams.HasFaults, killed.Seams.Faults = true, Faults{CrashAfter: 30, IOErrorAt: -1}
	if !crashed(func() { e.apply(killed, e.digest) }) {
		t.Fatal("no crash")
	}
	found, _ := filepath.Glob(filepath.Join(e.state, "aibox", "migrations", "*", "journal.jsonl"))
	if len(found) != 1 {
		t.Fatalf("journals: %v", found)
	}
	data, err := os.ReadFile(found[0])
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(found[0], append([]byte("not json\n"), data...), 0o600); err != nil {
		t.Fatal(err)
	}
	svc := e.service(e.state)
	svc.Store = store
	if r := e.rollback(svc); r.Error == nil || r.Error.Code != "recovery_required" {
		t.Fatalf("rollback: %s %+v", r.Outcome, r.Error)
	}
	if rec, err := store.Read("req-1"); err != nil || rec.State != "partial" {
		t.Errorf("the record of the killed run: %v %+v", err, rec)
	}
}

func openStore(t *testing.T, dir string) (*operation.OperationRecordStore, error) {
	t.Helper()
	real, err := filepath.EvalSymlinks(dir)
	if err != nil {
		return nil, err
	}
	path := filepath.Join(real, "operations")
	if err := os.MkdirAll(path, 0o700); err != nil {
		return nil, err
	}
	return operation.OpenOperationRecordStore(path)
}
