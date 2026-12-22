package migrate

import (
	"os"
	"path/filepath"
	"testing"

	"github.com/projectious-work/aibox/internal/contract"
)

// MG-063: the core refuses the apply for every client, and a rollback of state that already lies there stays possible.
func TestTheCoreRefusesAStateDirectoryInsideTheProject(t *testing.T) {
	e := newEnv(t, "c01-minimal")
	original := treeHash(t, e.root)
	for _, state := range []string{e.root, filepath.Join(e.root, "a/b")} {
		r := e.apply(e.service(state), e.digest)
		if r.Outcome != contract.Failed || r.Error == nil || r.Error.Code != "invalid_input" {
			t.Errorf("state %s: %s %+v", state, r.Outcome, r.Error)
		}
	}
	if _, err := os.Lstat(filepath.Join(e.root, "a")); err == nil || treeHash(t, e.root) != original {
		t.Error("the refused apply wrote into the project")
	}
	if StateInside(filepath.Join(e.dir, "state"), e.root) || StateInside(e.dir, e.root) {
		t.Error("a directory outside the project counts as inside")
	}
}
