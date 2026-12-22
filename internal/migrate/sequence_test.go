package migrate

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/projectious-work/aibox/internal/contract"
)

var sequenceCases = []string{"c01-minimal", "c02-full", "c05-local-overrides", "c06-modified-generated", "c07-named-environments", "c08-audio-latex", "c22-personal-override-wins", "c23-root-user-and-layers", "c31-real-init-rich"}

func TestApplyRepeatRollbackSequence(t *testing.T) {
	for _, cid := range sequenceCases {
		cid := cid
		t.Run(cid, func(t *testing.T) {
			e := newEnv(t, cid)
			before := treeHash(t, e.root)
			wrong := e.apply(e.svc, "sha256:"+string(make([]byte, 0))+"1111111111111111111111111111111111111111111111111111111111111111")
			if wrong.Outcome != contract.Failed && wrong.Outcome != contract.Refused {
				t.Fatalf("a wrong digest: %s", wrong.Outcome)
			}
			if treeHash(t, e.root) != before {
				t.Fatal("a wrong digest changed the project")
			}
			r1 := e.apply(e.svc, e.digest)
			if r1.Outcome != contract.Succeeded {
				t.Fatalf("apply: %s %+v", r1.Outcome, r1.Error)
			}
			after := treeHash(t, e.root)
			r2 := e.apply(e.svc, e.digest)
			if r2.Outcome != contract.NoChange || treeHash(t, e.root) != after {
				t.Fatalf("repeat: %s", r2.Outcome)
			}
			rb := e.rollback(e.svc)
			if rb.Outcome != contract.Succeeded || treeHash(t, e.root) != before {
				t.Fatalf("rollback: %s %+v; tree restored %v", rb.Outcome, rb.Error, treeHash(t, e.root) == before)
			}
			if r := e.rollback(e.svc); r.Outcome != contract.NoChange {
				t.Fatalf("repeat rollback: %s", r.Outcome)
			}
			if r := e.apply(e.svc, e.digest); r.Outcome != contract.Succeeded || treeHash(t, e.root) != after {
				t.Fatalf("reapply: %s %+v", r.Outcome, r.Error)
			}
		})
	}
}

func TestPreviewWritesNothingAndMigratesInPlaceOnly(t *testing.T) {
	e := newEnv(t, "c02-full")
	before := treeHash(t, e.root)
	r := e.preview("")
	if r.Outcome != contract.Succeeded || r.ExitCode() != 0 {
		t.Fatalf("%s %v", r.Outcome, r.Error)
	}
	if treeHash(t, e.root) != before {
		t.Error("a preview changed the project")
	}
	for _, p := range []string{e.state, e.svc.LockDir} {
		if _, err := os.Stat(p); err == nil {
			t.Errorf("a preview made %s", p)
		}
	}
	// the migration is in place: another source or destination is invalid_input (MG-029)
	other := t.TempDir()
	for _, req := range []PreviewRequest{{SourceRoot: other}, {DestinationRoot: other}} {
		req.Meta, req.ProjectRoot = e.req(), e.root
		if r := e.svc.Preview(context.Background(), req); r.Outcome != contract.Failed || codeOf(r) != "invalid_input" || r.ExitCode() != 2 {
			t.Errorf("%+v: %s %v", req, r.Outcome, r.Error)
		}
	}
	same := PreviewRequest{Meta: e.req(), ProjectRoot: e.root, SourceRoot: e.root, DestinationRoot: e.root}
	if r := e.svc.Preview(context.Background(), same); r.Outcome != contract.Succeeded {
		t.Errorf("the canonical root is accepted: %s %v", r.Outcome, r.Error)
	}
}

// A link in the project is never followed: the file is reported, and what it points to is not read (MG-024).
func TestRealLinksInTheProjectAreNeverFollowed(t *testing.T) {
	e := newEnv(t, "c01-minimal")
	secret := filepath.Join(e.dir, "outside.toml")
	os.WriteFile(secret, []byte("[aibox]\nname = \"outside\"\n"), 0o600)
	os.Remove(filepath.Join(e.root, "aibox.toml"))
	if err := os.Symlink(secret, filepath.Join(e.root, "aibox.toml")); err != nil {
		t.Fatal(err)
	}
	r := e.preview("")
	if r.Outcome == contract.Succeeded {
		t.Fatalf("a linked aibox.toml was read: %s", r.Outcome)
	}
	if s := mustJSON(r); strings.Contains(s, "outside") {
		t.Errorf("the target of the link leaked: %s", s)
	}
}

func mustJSON(v any) string {
	b, _ := json.Marshal(v)
	return string(b)
}
