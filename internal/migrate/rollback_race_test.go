package migrate

import (
	"errors"
	"io/fs"
	"os"
	"path/filepath"
	"testing"
)

// spyTree lets a test act as the user between two steps of a run.
type spyTree struct {
	tree
	afterRead    func(rel string)
	afterCreate  func(rel string)
	beforeCreate func(rel string)
}

func (s *spyTree) ReadFile(rel string) ([]byte, error) {
	b, err := s.tree.ReadFile(rel)
	if s.afterRead != nil {
		s.afterRead(rel)
	}
	return b, err
}

func (s *spyTree) CreateExcl(rel string) (*os.File, error) {
	f, err := s.tree.CreateExcl(rel)
	if s.afterCreate != nil {
		s.afterCreate(rel)
	}
	return f, err
}

func (s *spyTree) CreateNoReplace(oldRel, newRel string, caps []string) (bool, error) {
	if s.beforeCreate != nil {
		s.beforeCreate(newRel)
	}
	return s.tree.CreateNoReplace(oldRel, newRel, caps)
}

func (s *spyTree) Replace(oldRel, newRel string) error {
	if s.beforeCreate != nil {
		s.beforeCreate(newRel)
	}
	return s.tree.Replace(oldRel, newRel)
}

// rollbackWith applies c02-full and runs the rollback over a tree that the test watches.
func rollbackWith(t *testing.T, e *env, s *spyTree) error {
	t.Helper()
	if r := e.apply(e.svc, e.digest); r.Outcome != "succeeded" {
		t.Fatalf("apply: %s %+v", r.Outcome, r.Error)
	}
	doc, err := ReadManifest(e.state, e.planID)
	if err != nil {
		t.Fatal(err)
	}
	if s.tree, err = openTree(e.root); err != nil {
		t.Fatal(err)
	}
	_, err = newRun(s, e.state, doc, nil, nil, NoFaults, nil, []string{"rename_noreplace", "link"}).Rollback()
	return err
}

func conflictOf(t *testing.T, err error) {
	t.Helper()
	var refused *refusedErr
	if !errors.As(err, &refused) || refused.code != "migration_conflict" {
		t.Errorf("want migration_conflict, got %v", err)
	}
}

func contentOf(t *testing.T, p, want string) {
	t.Helper()
	b, err := os.ReadFile(p)
	if err != nil || string(b) != want {
		t.Errorf("%s: %q %v, want %q", p, b, err, want)
	}
}

// onSecondRead calls f after the copy of the file was taken (the first read is the comparison).
func onSecondRead(file string, f func()) func(string) {
	n := 0
	return func(rel string) {
		if rel == file {
			if n++; n == 2 {
				f()
			}
		}
	}
}

// MG-084 (verification F2): what a user saves after the rollback took its copy is not removed.
func TestAnEditDuringTheRollbackIsNotRemoved(t *testing.T) {
	e := newEnv(t, "c02-full")
	const file = ".devcontainer/devcontainer.json"
	s := &spyTree{}
	s.afterRead = onSecondRead(file, func() { os.WriteFile(filepath.Join(e.root, file), []byte("USER-LATE-EDIT"), 0o644) })
	conflictOf(t, rollbackWith(t, e, s))
	contentOf(t, filepath.Join(e.root, file), "USER-LATE-EDIT")
	kept, _ := filepath.Glob(filepath.Join(e.state, "aibox/migrations", e.planID, "rolled-back/*", file))
	if len(kept) != 1 {
		t.Errorf("the kept copy is gone: %v", kept)
	}
}

// A parent that becomes a link during the rollback never leads the removal to the file of another directory.
func TestAParentSwapDuringTheRollbackRemovesNothing(t *testing.T) {
	e := newEnv(t, "c02-full")
	const file = ".devcontainer/install-tools.sh"
	mine := filepath.Join(e.root, "mine/install-tools.sh")
	os.MkdirAll(filepath.Dir(mine), 0o755)
	os.WriteFile(mine, []byte("MY-OWN-SCRIPT"), 0o644)
	s := &spyTree{}
	s.afterRead = onSecondRead(file, func() {
		os.Rename(filepath.Join(e.root, ".devcontainer"), filepath.Join(e.root, "dc-old"))
		os.Symlink("mine", filepath.Join(e.root, ".devcontainer"))
	})
	conflictOf(t, rollbackWith(t, e, s))
	contentOf(t, mine, "MY-OWN-SCRIPT")
}

// The same directly before a file is restored: nothing is created through a linked parent.
func TestAParentSwapBeforeTheRestoreCreatesNothing(t *testing.T) {
	e := newEnv(t, "c02-full")
	os.MkdirAll(filepath.Join(e.root, "mine"), 0o755)
	s := &spyTree{}
	done := false
	s.afterCreate = func(rel string) {
		if done || filepath.Dir(rel) != ".devcontainer" {
			return
		}
		done = true
		// the temporary file goes with the directory that the link now names
		os.Rename(filepath.Join(e.root, rel), filepath.Join(e.root, "mine", filepath.Base(rel)))
		os.Rename(filepath.Join(e.root, ".devcontainer"), filepath.Join(e.root, "dc-old"))
		os.Symlink("mine", filepath.Join(e.root, ".devcontainer"))
	}
	conflictOf(t, rollbackWith(t, e, s))
	left, _ := os.ReadDir(filepath.Join(e.root, "mine"))
	for _, f := range left {
		if _, err := os.Lstat(filepath.Join(e.root, "mine", f.Name())); err == nil && (f.Name() == "devcontainer.json" || f.Name() == "Dockerfile") {
			t.Errorf("restored through the link: %s", f.Name())
		}
	}
}

// A file that appears after the last look is not replaced: the restore creates without replacing (MG-084).
func TestAFileThatAppearsBeforeTheRestoreStays(t *testing.T) {
	e := newEnv(t, "c02-full")
	var file string
	s := &spyTree{}
	s.beforeCreate = func(rel string) {
		if file == "" {
			file = rel
			os.WriteFile(filepath.Join(e.root, rel), []byte("USER-NEW-FILE"), 0o644)
		}
	}
	err := rollbackWith(t, e, s)
	conflictOf(t, err)
	if file == "" || errors.Is(err, fs.ErrExist) {
		t.Fatalf("no restore reached: %q %v", file, err)
	}
	contentOf(t, filepath.Join(e.root, file), "USER-NEW-FILE")
}
