package migrate

import (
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
