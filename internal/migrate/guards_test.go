package migrate

import (
	"context"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/operation"
)

// MG-081: a rollback without the confirmation is refused and changes nothing.
func TestARollbackNeedsTheConfirmation(t *testing.T) {
	e := newEnv(t, "c01-minimal")
	if r := e.apply(e.svc, e.digest); r.Outcome != contract.Succeeded {
		t.Fatalf("apply: %s %+v", r.Outcome, r.Error)
	}
	after := treeHash(t, e.root)
	r := e.svc.Rollback(context.Background(), RollbackRequest{Meta: e.req(), ProjectRoot: e.root, PlanID: e.planID, ExpectedInputDigest: e.digest})
	if r.Outcome != contract.Refused || codeOf(r) != "not_authorized" || treeHash(t, e.root) != after {
		t.Errorf("%s %+v", r.Outcome, r.Error)
	}
}

// MG-087: a plan is not resumed over a source that changed since it, even where the change alters no output.
func TestAResumeOverAChangedSourceIsRefused(t *testing.T) {
	e := newEnv(t, "c01-minimal")
	if !e.crashApply(e.state, 30, false) {
		t.Fatal("no crash")
	}
	if JournalState(e.svc.StateRoot, e.planID) != jInProgress {
		t.Fatal("the journal is not in progress")
	}
	v0 := filepath.Join(e.root, "aibox.toml")
	b, _ := os.ReadFile(v0)
	if err := os.WriteFile(v0, append(b, []byte("\n# edited\n")...), 0o644); err != nil {
		t.Fatal(err)
	}
	if r := e.apply(e.svc, e.digest); r.Outcome != contract.Refused || codeOf(r) != "input_changed" {
		t.Errorf("%s %+v", r.Outcome, r.Error)
	}
}

// MG-063: everything that the migration writes into its state is private to the user.
func TestTheStateFilesArePrivate(t *testing.T) {
	e := newEnv(t, "c05-local-overrides")
	if r := e.apply(e.svc, e.digest); r.Outcome != contract.Succeeded {
		t.Fatalf("apply: %s %+v", r.Outcome, r.Error)
	}
	private := 0
	filepath.WalkDir(filepath.Join(e.state, "aibox", "migrations"), func(p string, d fs.DirEntry, err error) error {
		if err != nil || d.IsDir() {
			return err
		}
		if strings.Contains(p, "/private/") {
			private++
		}
		if info, err := d.Info(); err != nil || info.Mode().Perm() != 0o600 {
			t.Errorf("%s: %v %v", p, info.Mode(), err)
		}
		return nil
	})
	if private == 0 {
		t.Fatal("the case writes no private file")
	}
}

// MG-065: a decisions file that is a link is not followed.
func TestALinkAsTheDecisionsFileIsNotFollowed(t *testing.T) {
	e := newEnv(t, "c01-minimal")
	real, link := filepath.Join(e.dir, "decisions.json"), filepath.Join(e.dir, "link.json")
	if err := os.WriteFile(real, []byte(`{"schemaVersion":"aibox.migration-decisions/v1"}`), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(real, link); err != nil {
		t.Fatal(err)
	}
	invalid := func(path string) bool {
		p, perr, err := e.svc.computePlan(e.root, path)
		if err != nil || perr != nil {
			t.Fatal(err, perr)
		}
		return hasCode(p.Findings, "decisions_invalid")
	}
	if invalid(real) {
		t.Fatal("the file itself is invalid")
	}
	if !invalid(link) {
		t.Error("the link was followed")
	}
}

// MG-082, MG-105: the definition is a key of the lock, which excludes `up` and `stop` of the same project.
func TestTheDefinitionIsAKeyOfTheLock(t *testing.T) {
	e := newEnv(t, "c01-minimal")
	endpoint, _ := e.svc.Endpoint(context.Background())
	if err := os.MkdirAll(e.svc.LockDir, 0o700); err != nil {
		t.Fatal(err)
	}
	held, err := operation.TryAcquire(context.Background(), e.svc.LockDir, operation.LockKey{ProjectRoot: e.root,
		ConfigPath: filepath.Join(e.root, ".devcontainer", "devcontainer.json"), Endpoint: endpoint})
	if err != nil {
		t.Fatal(err)
	}
	defer held.Release()
	before := treeHash(t, e.root)
	if r := e.apply(e.svc, e.digest); r.Outcome != contract.Refused || codeOf(r) != "busy" || treeHash(t, e.root) != before {
		t.Errorf("%s %+v", r.Outcome, r.Error)
	}
}

// MG-090: the smaller free space of the project and of the state directory counts.
func TestTheFreeSpaceOfTheStateDirectoryCounts(t *testing.T) {
	e := newEnv(t, "c01-minimal")
	defer func() { statFree = freeBytesOf }()
	statFree = func(dir string) int64 {
		if strings.HasPrefix(dir, e.state) {
			return 10
		}
		return 1 << 40
	}
	before := treeHash(t, e.root)
	if r := e.apply(e.svc, e.digest); r.Outcome != contract.Failed || codeOf(r) != "no_space" || treeHash(t, e.root) != before {
		t.Errorf("%s %+v", r.Outcome, r.Error)
	}
}

// resumable reports that the killed run left a journal in progress and its manifest: the next apply is a resume.
func resumable(e *env) bool {
	_, err := ReadManifest(e.svc.StateRoot, e.planID)
	return err == nil && JournalState(e.svc.StateRoot, e.planID) == jInProgress
}

// An effect of a killed run that the files can neither prove nor exclude is unknown, never untouched.
func TestAnUnprovableEffectOfAKilledRunIsUnknown(t *testing.T) {
	for k := 0; k < 40; k++ {
		e := newEnv(t, "c01-minimal")
		store, err := openStore(t, e.dir)
		if err != nil {
			t.Fatal(err)
		}
		killed := e.service(e.state)
		killed.Store = store
		killed.Seams.HasFaults, killed.Seams.Faults = true, Faults{CrashAfter: k, IOErrorAt: -1}
		if !crashed(func() { e.apply(killed, e.digest) }) {
			t.Fatal("no executing record before the run ended")
		}
		if rec, err := store.Read("req-1"); err != nil || rec.State != "executing" || !resumable(e) {
			store.Close()
			continue
		}
		const file = ".devcontainer/devcontainer.json"
		if err := os.WriteFile(filepath.Join(e.root, file), []byte("neither\n"), 0o644); err != nil {
			t.Fatal(err)
		}
		next := e.service(e.state)
		next.Store = store
		e.apply(next, e.digest) // refused or resumed: the record of the killed run is closed first
		rec, err := store.Read("req-1")
		store.Close()
		if err != nil {
			t.Fatal(err)
		}
		found := false
		for _, u := range rec.UnknownEffects {
			found = found || u.Resource == file
		}
		if rec.State != "partial" || !found {
			t.Errorf("record %s, unknown %+v", rec.State, rec.UnknownEffects)
		}
		return
	}
	t.Fatal("no crash point with an executing record")
}
