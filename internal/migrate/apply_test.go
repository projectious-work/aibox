package migrate

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io/fs"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"testing"

	"github.com/projectious-work/aibox/internal/contract"
)

// treeHash is the hash of the reference model: files with their permission bits and links; directories are not part of it.
func treeHash(t testing.TB, root string) string {
	t.Helper()
	var paths []string
	filepath.WalkDir(root, func(p string, d fs.DirEntry, err error) error {
		if err == nil && p != root {
			paths = append(paths, p)
		}
		return nil
	})
	sort.Strings(paths)
	h := sha256.New()
	for _, p := range paths {
		rel, _ := filepath.Rel(root, p)
		fi, err := os.Lstat(p)
		if err != nil {
			continue
		}
		switch {
		case fi.Mode()&fs.ModeSymlink != 0:
			tgt, _ := os.Readlink(p)
			h.Write([]byte("L\x00" + rel + "\x00" + tgt))
		case fi.Mode().IsRegular():
			b, _ := os.ReadFile(p)
			h.Write([]byte(fmt.Sprintf("F\x00%s\x00%o\x00", rel, fi.Mode().Perm())))
			h.Write(b)
		}
	}
	return hex.EncodeToString(h.Sum(nil))
}

type env struct {
	t       *testing.T
	dir     string
	root    string
	state   string
	c       fixtureCase
	svc     *Service
	planID  string
	digest  string
	request int
	outs    []PlanOutput // the outputs of the plan that create or replace a file
}

func newEnv(t *testing.T, cid string) *env {
	t.Helper()
	cases, _ := loadFixtures(t)
	c, ok := cases[cid]
	if !ok {
		t.Fatalf("no case %s", cid)
	}
	dir := t.TempDir()
	e := &env{t: t, dir: dir, c: c}
	e.root = materialize(t, dir, c)
	e.state = filepath.Join(dir, "state")
	e.svc = e.service(e.state)
	// the digest of the plan of the real root (the golden digests name "/ROOT")
	p, perr2, err := e.svc.computePlan(e.root, "")
	if err != nil || perr2 != nil {
		t.Fatalf("%s: %v %v", cid, err, perr2)
	}
	e.planID, e.digest = p.PlanID, p.Digest
	for _, o := range Outputs(p.Doc) {
		if o.Action == "create" || o.Action == "replace" {
			e.outs = append(e.outs, o)
		}
	}
	return e
}

func (e *env) service(state string) *Service {
	f := factsOf(e.c)
	return &Service{
		StateRoot: state, Clock: modelClock, Facts: &f,
		Endpoint: func(context.Context) (string, error) { return "unix:///run/test-engine.sock", nil },
		LockDir:  filepath.Join(e.dir, "locks"),
		Seams:    Seams{StepClock: true},
	}
}

func (e *env) req() Meta {
	e.request++
	return Meta{RequestID: fmt.Sprintf("req-%d", e.request), Initiator: "operator"}
}

// run calls f and reports whether the simulated process ended inside it.
func crashed(f func()) (dead bool) {
	defer func() {
		if v := recover(); v != nil {
			if !IsCrashPanic(v) {
				panic(v)
			}
			dead = true
		}
	}()
	f()
	return false
}

func (e *env) apply(svc *Service, digest string) contract.Result {
	return svc.Apply(context.Background(), ApplyRequest{Meta: e.req(), ProjectRoot: e.root, PlanID: "mg-" + digest[7:27], ExpectedInputDigest: digest, Confirmed: true})
}

func (e *env) rollback(svc *Service) contract.Result {
	return svc.Rollback(context.Background(), RollbackRequest{Meta: e.req(), ProjectRoot: e.root, PlanID: e.planID, ExpectedInputDigest: e.digest, Confirmed: true})
}

func (e *env) crashApply(state string, k int, torn bool) bool {
	svc := e.service(state)
	svc.Seams.HasFaults, svc.Seams.Faults = true, Faults{CrashAfter: k, Torn: torn, IOErrorAt: -1}
	return crashed(func() { e.apply(svc, e.digest) })
}

func (e *env) crashRollback(state string, k int, torn bool) bool {
	svc := e.service(state)
	svc.Seams.HasFaults, svc.Seams.Faults = true, Faults{CrashAfter: k, Torn: torn, IOErrorAt: -1}
	return crashed(func() { e.rollback(svc) })
}

func copyTree(t testing.TB, from, to string) {
	t.Helper()
	if _, err := os.Stat(from); err != nil {
		return
	}
	if out, err := exec.Command("cp", "-a", from, to).CombinedOutput(); err != nil {
		t.Fatalf("cp: %v %s", err, out)
	}
}

// count runs an operation with the crash counter set beyond any effect and reads the number of durable effects.
func countEffects(t *testing.T, e *env, state string, rollback bool) int {
	t.Helper()
	svc := e.service(state)
	n := 0
	svc.Seams.HasFaults, svc.Seams.Faults = true, Faults{CrashAfter: 1 << 30, IOErrorAt: -1}
	svc.Seams.Effects = &n
	if rollback {
		if r := e.rollback(svc); r.Outcome != contract.Succeeded {
			t.Fatalf("rollback: %s", r.Outcome)
		}
	} else if r := e.apply(svc, e.digest); r.Outcome != contract.Succeeded {
		t.Fatalf("apply: %s %+v", r.Outcome, r.Error)
	}
	return n
}

var interruptCases = []string{"c01-minimal", "c06-modified-generated", "c07-named-environments", "c23-root-user-and-layers"}
var rollbackInterruptCases = map[string]bool{"c01-minimal": true, "c06-modified-generated": true}

// restore makes the project root hold the tree of a snapshot again (the plan names the root, so the root keeps its path).
func restore(t testing.TB, root, snap string) {
	t.Helper()
	if err := os.RemoveAll(root); err != nil {
		t.Fatal(err)
	}
	copyTree(t, snap, root)
}

func TestEveryDurableEffectIsAnInterruptionPoint(t *testing.T) {
	var want struct {
		Cases map[string]struct {
			Effects         int    `json:"effects"`
			RollbackEffects int    `json:"rollbackEffects"`
			AfterApplyTree  string `json:"afterApplyTree"`
			OriginalTree    string `json:"originalTree"`
		} `json:"cases"`
	}
	readJSONFile(t, "../../docs/specs/v0-migration/v1/fixtures/interrupts.json", &want)
	for _, cid := range interruptCases {
		cid := cid
		t.Run(cid, func(t *testing.T) {
			e := newEnv(t, cid)
			mine := map[string]string{".devcontainer/keep.aibox-tmp": "user\n", ".aibox-stage-user/x": "user\n"}
			for rel, text := range mine {
				p := filepath.Join(e.root, rel)
				os.MkdirAll(filepath.Dir(p), 0o755)
				os.WriteFile(p, []byte(text), 0o644)
				os.Chmod(p, 0o644)
			}
			original := treeHash(t, e.root)
			if original != want.Cases[cid].OriginalTree {
				t.Errorf("original tree %s, model %s", original, want.Cases[cid].OriginalTree)
			}
			origSnap := filepath.Join(e.dir, "orig")
			copyTree(t, e.root, origSnap)
			fullState := filepath.Join(e.dir, "state-full")
			n := countEffects(t, e, fullState, false)
			fullTree := treeHash(t, e.root)
			fullSnap := filepath.Join(e.dir, "full")
			copyTree(t, e.root, fullSnap)
			if n != want.Cases[cid].Effects {
				t.Fatalf("durable effects of the apply: %d, the model counts %d", n, want.Cases[cid].Effects)
			}
			if fullTree != want.Cases[cid].AfterApplyTree {
				t.Errorf("tree after the apply %s, model %s", fullTree, want.Cases[cid].AfterApplyTree)
			}
			for _, torn := range []bool{false, true} {
				for k := 0; k < n; k++ {
					restore(t, e.root, origSnap)
					st := filepath.Join(e.dir, fmt.Sprintf("s%v-%d", torn, k))
					if !e.crashApply(st, k, torn) {
						t.Fatalf("no crash at point %d", k)
					}
					assertNoPartial(t, e, e.root)
					if !torn { // a rollback directly after the crash returns to the original
						snap, sst := filepath.Join(e.dir, "snap"), st+"-snap"
						os.RemoveAll(snap)
						copyTree(t, e.root, snap)
						copyTree(t, st, sst)
						rb := e.rollback(e.service(sst))
						if h := treeHash(t, e.root); h != original || (rb.Outcome != contract.Succeeded && rb.Outcome != contract.NoChange && !(rb.Outcome == contract.Failed && rb.Error != nil && rb.Error.Code == "plan_not_found")) {
							t.Fatalf("rollback after a crash at point %d: %s %v, tree equal %v", k, rb.Outcome, rb.Error, h == original)
						}
						restore(t, e.root, snap)
						os.RemoveAll(sst)
					}
					res := e.apply(e.service(st), e.digest)
					if h := treeHash(t, e.root); h != fullTree || (res.Outcome != contract.Succeeded && res.Outcome != contract.NoChange) {
						t.Fatalf("resume after point %d (torn=%v): %s %v; tree equals the uninterrupted apply: %v", k, torn, res.Outcome, res.Error, h == fullTree)
					}
					if torn || k%5 == 0 {
						rb := e.rollback(e.service(st))
						if h := treeHash(t, e.root); h != original || rb.Outcome != contract.Succeeded {
							t.Fatalf("rollback after the resume of point %d (torn=%v): %s %v; tree equals the original: %v", k, torn, rb.Outcome, rb.Error, h == original)
						}
					}
					os.RemoveAll(st)
				}
			}
			restore(t, e.root, fullSnap)
			for rel, text := range mine {
				b, err := os.ReadFile(filepath.Join(e.root, rel))
				if err != nil || string(b) != text {
					t.Errorf("the user's file %s was touched", rel)
				}
			}
			if !rollbackInterruptCases[cid] {
				return
			}
			rstate := filepath.Join(e.dir, "rstate-full")
			copyTree(t, fullState, rstate)
			rn := countEffects(t, e, rstate, true)
			if rn != want.Cases[cid].RollbackEffects {
				t.Fatalf("durable effects of the rollback: %d, the model counts %d", rn, want.Cases[cid].RollbackEffects)
			}
			rtree := treeHash(t, e.root)
			for _, torn := range []bool{false, true} {
				for k := 0; k < rn; k++ {
					restore(t, e.root, fullSnap)
					st := filepath.Join(e.dir, fmt.Sprintf("rs%v-%d", torn, k))
					copyTree(t, fullState, st)
					if !e.crashRollback(st, k, torn) {
						t.Fatalf("no rollback crash at point %d", k)
					}
					rb := e.rollback(e.service(st))
					if h := treeHash(t, e.root); h != rtree || h != original || rb.Outcome != contract.Succeeded {
						t.Fatalf("rollback resume after point %d (torn=%v): %s %v", k, torn, rb.Outcome, rb.Error)
					}
					os.RemoveAll(st)
				}
			}
		})
	}
}

func assertNoPartial(t *testing.T, e *env, root string) {
	t.Helper()
	for _, o := range e.outs {
		b, err := os.ReadFile(filepath.Join(root, o.Path))
		if err != nil {
			continue
		}
		s := Sha(b)
		if s == o.SHA256 || (o.Before != nil && s == *o.Before) {
			continue
		}
		t.Fatalf("%s holds a partial file after an interruption", o.Path)
	}
}

func readJSONFile(t testing.TB, path string, v any) {
	t.Helper()
	b, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	if err := json.Unmarshal(b, v); err != nil {
		t.Fatal(err)
	}
}
