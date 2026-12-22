package migrate

import (
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/projectious-work/aibox/internal/contract"
)

// MG-100 (verification F3): a migrated project can be rolled back after its v0 settings file was removed or became a
// link; the definition that the migration wrote carries the environment lock then.
func TestRollbackWithoutTheV0SettingsFile(t *testing.T) {
	for _, how := range []string{"removed", "link"} {
		t.Run(how, func(t *testing.T) {
			e := newEnv(t, "c02-full")
			if r := e.apply(e.svc, e.digest); r.Outcome != contract.Succeeded {
				t.Fatalf("apply: %s %+v", r.Outcome, r.Error)
			}
			v0 := filepath.Join(e.root, "aibox.toml")
			if err := os.Rename(v0, filepath.Join(e.root, "v0.toml")); err != nil {
				t.Fatal(err)
			}
			if how == "link" {
				os.Symlink("v0.toml", v0)
			}
			if r := e.rollback(e.svc); r.Outcome != contract.Succeeded {
				t.Fatalf("rollback: %s %+v", r.Outcome, r.Error)
			}
		})
	}
}

// With neither file there is nothing to lock: the refusal says which file to put back, and putting it back helps.
func TestTheLockRefusalNamesTheFileToPutBack(t *testing.T) {
	e := newEnv(t, "c01-minimal")
	if r := e.apply(e.svc, e.digest); r.Outcome != contract.Succeeded {
		t.Fatalf("apply: %s %+v", r.Outcome, r.Error)
	}
	v0, def := filepath.Join(e.root, "aibox.toml"), filepath.Join(e.root, ".devcontainer/devcontainer.json")
	for _, p := range []string{v0, def} {
		if err := os.Rename(p, p+".away"); err != nil {
			t.Fatal(err)
		}
	}
	r := e.rollback(e.svc)
	if r.Error == nil || r.Error.Code != "io_error" || !strings.Contains(r.Error.Message, "put aibox.toml back") {
		t.Fatalf("rollback: %s %+v", r.Outcome, r.Error)
	}
	if err := os.Rename(v0+".away", v0); err != nil {
		t.Fatal(err)
	}
	if r := e.rollback(e.svc); r.Outcome != contract.Succeeded {
		t.Fatalf("rollback: %s %+v", r.Outcome, r.Error)
	}
}
