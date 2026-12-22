package migrate

import (
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"github.com/projectious-work/aibox/internal/contract"
)

// reportsWhatItDid checks the result and the record of an operation that stopped after some of its effects: the outcome
// stays refused and both list what was done.
func reportsWhatItDid(t *testing.T, e *env, r contract.Result, action string) {
	t.Helper()
	if r.Outcome != contract.Refused || r.Error == nil || r.Error.Code != "migration_conflict" {
		t.Fatalf("%s %+v", r.Outcome, r.Error)
	}
	// OPC-012: only a partial result carries the effect lists
	if err := r.ValidateEnvelope(); err != nil {
		t.Fatal(err)
	}
	done := evidenceWith(r, "completed "+action+" ")
	if len(done) == 0 || len(r.ChangedResources) != len(done) {
		t.Fatalf("effects %v, changed %v", r.Evidence, r.ChangedResources)
	}
	for _, c := range done {
		if !slices.Contains(r.ChangedResources, strings.Fields(c)[2]) {
			t.Errorf("effect %q", c)
		}
	}
	if strings.Contains(r.Error.Message, "nothing was") || !strings.Contains(r.Error.Message, "already") {
		t.Errorf("message %q", r.Error.Message)
	}
	rec, err := e.svc.Store.Read(r.RequestID)
	if err != nil {
		t.Fatal(err)
	}
	if rec.State != "refused" || len(rec.CompletedEffects) != len(done) || rec.Result == nil || len(rec.Result.ChangedResources) == 0 {
		t.Errorf("record %s %+v", rec.State, rec.CompletedEffects)
	}
}

// Verification F5: a rollback that stops midway says which files it restored and where the kept files are.
func TestARollbackThatStopsMidwayReportsWhatItDid(t *testing.T) {
	e := newEnv(t, "c02-full")
	store, err := openStore(t, e.dir)
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	e.svc.Store = store
	if r := e.apply(e.svc, e.digest); r.Outcome != contract.Succeeded {
		t.Fatalf("apply: %s %+v", r.Outcome, r.Error)
	}
	last := e.outs[len(e.outs)-1].Path
	os.Remove(filepath.Join(e.root, last))
	if err := os.Mkdir(filepath.Join(e.root, last), 0o755); err != nil {
		t.Fatal(err)
	}
	r := e.rollback(e.svc)
	reportsWhatItDid(t, e, r, "restore")
	folder := evidenceWith(r, "rolled-back ")
	kept := evidenceWith(r, "kept ")
	if len(folder) != 1 || len(kept) != len(evidenceWith(r, "completed restore ")) {
		t.Errorf("evidence %v", r.Evidence)
	}
}

// The same for an apply that stops after its first activations.
func TestAnApplyThatStopsMidwayReportsWhatItDid(t *testing.T) {
	e := newEnv(t, "c02-full")
	store, err := openStore(t, e.dir)
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	e.svc.Store = store
	last := e.outs[len(e.outs)-1].Path
	e.svc.Seams.Hook = func(p string) {
		if p == last {
			os.MkdirAll(filepath.Dir(filepath.Join(e.root, p)), 0o755)
			os.WriteFile(filepath.Join(e.root, p), []byte("mine\n"), 0o644)
		}
	}
	reportsWhatItDid(t, e, e.apply(e.svc, e.digest), "activate")
}

// Minor 5: a file that the user removed after the migration is restored and named as changed.
func TestARestoredFileThatWasRemovedIsNamed(t *testing.T) {
	e := newEnv(t, "c07-named-environments")
	if r := e.apply(e.svc, e.digest); r.Outcome != contract.Succeeded {
		t.Fatalf("apply: %s %+v", r.Outcome, r.Error)
	}
	const file = ".devcontainer/devcontainer.json"
	if err := os.Remove(filepath.Join(e.root, file)); err != nil {
		t.Fatal(err)
	}
	r := e.rollback(e.svc)
	if r.Outcome != contract.Succeeded || !slices.Contains(r.ChangedResources, file) {
		t.Errorf("%s changed %v", r.Outcome, r.ChangedResources)
	}
}
