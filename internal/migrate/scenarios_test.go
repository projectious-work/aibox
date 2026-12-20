package migrate

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"syscall"
	"testing"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/operation"
)

func codeOf(r contract.Result) string {
	if r.Error == nil {
		return ""
	}
	return r.Error.Code
}

func conflictsOf2(r contract.Result) []Conflict {
	if d, ok := r.Data.(Data); ok {
		return d.Conflicts
	}
	return nil
}

func conflictCodes(r contract.Result) []string {
	set := map[string]bool{}
	for _, c := range conflictsOf2(r) {
		set[c.Code] = true
	}
	var out []string
	for c := range set {
		out = append(out, c)
	}
	sort.Strings(out)
	return out
}

func evidenceWith(r contract.Result, prefix string) []string {
	var out []string
	for _, e := range r.Evidence {
		if strings.HasPrefix(e, prefix) {
			out = append(out, e)
		}
	}
	return out
}

func (e *env) write(rel, text string, mode os.FileMode) {
	e.t.Helper()
	p := filepath.Join(e.root, rel)
	os.MkdirAll(filepath.Dir(p), 0o755)
	if err := os.WriteFile(p, []byte(text), mode); err != nil {
		e.t.Fatal(err)
	}
	os.Chmod(p, mode)
}

func (e *env) read(rel string) string {
	b, _ := os.ReadFile(filepath.Join(e.root, rel))
	return string(b)
}

func (e *env) journalState() string { return JournalState(e.state, e.planID) }

func (e *env) keptFiles() map[string]string {
	base := filepath.Join(e.state, "aibox", "migrations", e.planID, "rolled-back")
	out := map[string]string{}
	filepath.Walk(base, func(p string, fi os.FileInfo, err error) error {
		if err == nil && fi.Mode().IsRegular() {
			b, _ := os.ReadFile(p)
			rel, _ := filepath.Rel(base, p)
			out[rel] = string(b)
		}
		return nil
	})
	return out
}

func (e *env) preview(decisionsPath string) contract.Result {
	return e.svc.Preview(context.Background(), PreviewRequest{Meta: e.req(), ProjectRoot: e.root, DecisionsPath: decisionsPath})
}

func (e *env) mgDir() string { return filepath.Join(e.state, "aibox", "migrations") }

func TestSequenceMatchesTheScenarioGoldens(t *testing.T) {
	var want map[string]struct {
		TreeAfterApply string `json:"treeAfterApply"`
	}
	readJSONFile(t, "../../docs/specs/v0-migration/v1/fixtures/scenarios.json", &want)
	for _, cid := range sequenceCases {
		e := newEnv(t, cid)
		if r := e.apply(e.svc, e.digest); r.Outcome != contract.Succeeded || r.ExitCode() != 0 {
			t.Fatalf("%s: %s %v", cid, r.Outcome, r.Error)
		}
		if got := treeHash(t, e.root); got != want["sequence/"+cid].TreeAfterApply {
			t.Errorf("%s: tree after the apply %s, golden %s", cid, got, want["sequence/"+cid].TreeAfterApply)
		}
	}
}

func TestSequenceRollbackFolderAndWrongDigest(t *testing.T) {
	e := newEnv(t, "c01-minimal")
	w := e.apply(e.svc, "sha256:"+strings.Repeat("1", 64))
	if w.Outcome != contract.Refused || codeOf(w) != "input_changed" || w.ExitCode() != 2 {
		t.Fatalf("a wrong digest: %s %v exit %d", w.Outcome, w.Error, w.ExitCode())
	}
	e.apply(e.svc, e.digest)
	rb := e.rollback(e.svc)
	if got := evidenceWith(rb, "rolled-back"); len(got) != 1 || !strings.HasPrefix(got[0], "rolled-back rolled-back/2026-12-20T1200") {
		t.Fatalf("evidence %v", got)
	}
}

func TestRollbackAfterEditKeepsTheEdit(t *testing.T) {
	e := newEnv(t, "c01-minimal")
	original := treeHash(t, e.root)
	e.apply(e.svc, e.digest)
	e.write(".devcontainer/devcontainer.json", "// my edit\n{}\n", 0o644)
	os.Remove(filepath.Join(e.root, ".devcontainer/install-tools.sh")) // a created file that is gone: survives
	os.Remove(filepath.Join(e.root, ".gitignore"))                     // a replaced file that is gone: restored
	rb := e.rollback(e.svc)
	if rb.Outcome != contract.Succeeded || rb.ExitCode() != 0 || treeHash(t, e.root) != original {
		t.Fatalf("%s %v tree restored %v", rb.Outcome, rb.Error, treeHash(t, e.root) == original)
	}
	var states []string
	for _, c := range conflictsOf2(rb) {
		states = append(states, strings.SplitN(c.Message[1:], "]", 2)[0])
	}
	sort.Strings(states)
	if fmt.Sprint(states) != "[edited planned planned]" {
		t.Errorf("kept states %v", states)
	}
	found := false
	for _, v := range e.keptFiles() {
		found = found || strings.Contains(v, "my edit")
	}
	if !found {
		t.Error("the edit is not kept")
	}
}

func TestRollbackRefusals(t *testing.T) {
	e := newEnv(t, "c01-minimal")
	e.apply(e.svc, e.digest)
	applied := treeHash(t, e.root)
	other := t.TempDir()
	ctx := context.Background()
	for name, c := range map[string]struct {
		req     RollbackRequest
		outcome contract.Outcome
		code    string
		exit    int
	}{
		"wrongPlanId": {RollbackRequest{ProjectRoot: e.root, PlanID: "mg-" + strings.Repeat("0", 20), ExpectedInputDigest: e.digest, Confirmed: true}, contract.Failed, "plan_not_found", 2},
		"wrongRoot":   {RollbackRequest{ProjectRoot: other, PlanID: e.planID, ExpectedInputDigest: e.digest, Confirmed: true}, contract.Failed, "plan_not_found", 2},
		"wrongDigest": {RollbackRequest{ProjectRoot: e.root, PlanID: e.planID, ExpectedInputDigest: "sha256:" + strings.Repeat("2", 64), Confirmed: true}, contract.Refused, "input_changed", 2},
	} {
		if name == "wrongRoot" {
			os.WriteFile(filepath.Join(other, "aibox.toml"), []byte("[aibox]\n"), 0o644)
		}
		c.req.Meta = e.req()
		r := e.svc.Rollback(ctx, c.req)
		if r.Outcome != c.outcome || codeOf(r) != c.code || r.ExitCode() != c.exit || treeHash(t, e.root) != applied {
			t.Errorf("%s: %s %v exit %d", name, r.Outcome, r.Error, r.ExitCode())
		}
	}
	var bk string
	filepath.Walk(filepath.Join(e.mgDir(), e.planID, "backup"), func(p string, fi os.FileInfo, err error) error {
		if err == nil && fi.Mode().IsRegular() && bk == "" {
			bk = p
		}
		return nil
	})
	b, _ := os.ReadFile(bk)
	os.WriteFile(bk, b[:5], 0o600)
	r := e.rollback(e.svc)
	if r.Outcome != contract.Refused || codeOf(r) != "recovery_required" || r.ExitCode() != 6 || treeHash(t, e.root) != applied {
		t.Errorf("truncatedBackup: %s %v exit %d", r.Outcome, r.Error, r.ExitCode())
	}
}

func TestEditBeforeRenameIsNeverOverwritten(t *testing.T) {
	e := newEnv(t, "c06-modified-generated")
	original := treeHash(t, e.root)
	edited := false
	e.svc.Seams.Hook = func(p string) {
		if p == ".devcontainer/Dockerfile" && !edited {
			e.write(".devcontainer/Dockerfile", "# edited by hand during the apply\n", 0o644)
			edited = true
		}
	}
	r := e.apply(e.svc, e.digest)
	if r.Outcome != contract.Refused || codeOf(r) != "migration_conflict" || r.ExitCode() != 6 {
		t.Fatalf("%s %v", r.Outcome, r.Error)
	}
	if e.read(".devcontainer/Dockerfile") != "# edited by hand during the apply\n" {
		t.Fatal("the edit was overwritten")
	}
	var left []string
	filepath.Walk(e.root, func(p string, fi os.FileInfo, err error) error {
		if err == nil && strings.HasSuffix(p, ".aibox-tmp") {
			left = append(left, p)
		}
		return nil
	})
	if len(left) > 0 {
		t.Errorf("temporary files left: %v", left)
	}
	partial := treeHash(t, e.root)
	rb := e.rollback(e.svc)
	if rb.Outcome != contract.Succeeded {
		t.Fatalf("rollback %s %v", rb.Outcome, rb.Error)
	}
	kept := false
	for _, v := range e.keptFiles() {
		kept = kept || strings.Contains(v, "edited by hand")
	}
	if !kept {
		t.Error("the edit is not kept by the rollback")
	}
	if treeHash(t, e.root) == partial {
		t.Error("the rollback changed nothing")
	}
	_ = original
}

func TestUserFilesWithOurLookingNamesAreNeverTouched(t *testing.T) {
	e := newEnv(t, "c01-minimal")
	mine := map[string]string{".devcontainer/notes.aibox-tmp": "mine\n", ".aibox-stage-mine/x": "mine\n", "x.aibox-tmp": "mine\n"}
	for rel, text := range mine {
		e.write(rel, text, 0o644)
	}
	e.apply(e.svc, e.digest)
	e.rollback(e.svc)
	for rel, text := range mine {
		if e.read(rel) != text {
			t.Errorf("%s was touched", rel)
		}
	}
}

func TestLockEngineAndJournalRefusals(t *testing.T) {
	e := newEnv(t, "c01-minimal")
	// a lock held by another operation
	held := e.service(e.state)
	held.Seams.LockHeld = true
	before := treeHash(t, e.root)
	a := e.apply(held, e.digest)
	b := e.rollback(held)
	if a.Outcome != contract.Refused || codeOf(a) != "busy" || a.ExitCode() != 5 || b.Outcome != contract.Refused || codeOf(b) != "busy" || treeHash(t, e.root) != before {
		t.Errorf("lock: %s %v / %s %v", a.Outcome, a.Error, b.Outcome, b.Error)
	}
	// a real lock held by this process
	real := e.service(e.state)
	endpoint, _ := real.Endpoint(context.Background())
	key := lockKeys(e.root, endpoint)[0]
	os.MkdirAll(real.LockDir, 0o700)
	lk, err := acquireForTest(real, key)
	if err != nil {
		t.Fatal(err)
	}
	if r := e.apply(real, e.digest); codeOf(r) != "busy" {
		t.Errorf("a held lock: %s %v", r.Outcome, r.Error)
	}
	lk()
	// an engine that does not answer
	down := e.service(e.state)
	down.Endpoint = func(context.Context) (string, error) { return "", fmt.Errorf("unreachable") }
	r := e.apply(down, e.digest)
	if r.Outcome != contract.Failed || codeOf(r) != "dependency_missing" || r.Error.Category != "missing_dependency" || r.ExitCode() != 4 || treeHash(t, e.root) != before {
		t.Errorf("engine: %s %v exit %d", r.Outcome, r.Error, r.ExitCode())
	}
	if _, err := os.Stat(e.mgDir()); err == nil {
		t.Error("an apply without an engine created state")
	}
	if p := e.preview(""); p.Outcome != contract.Succeeded {
		t.Errorf("a preview needs no engine: %s", p.Outcome)
	}
	e.apply(e.svc, e.digest)
	applied := treeHash(t, e.root)
	if rb := e.rollback(down); rb.Outcome != contract.Failed || codeOf(rb) != "dependency_missing" || rb.ExitCode() != 4 || treeHash(t, e.root) != applied {
		t.Errorf("rollback without an engine: %s %v", rb.Outcome, rb.Error)
	}
}

func TestOpenJournalOfAnotherPlanAndDamagedJournal(t *testing.T) {
	e := newEnv(t, "c01-minimal")
	if !e.crashApply(e.state, 12, false) {
		t.Fatal("no crash")
	}
	cases, _ := loadFixtures(t)
	oc := cases["c04b-processkit-owner-reference"]
	dec := filepath.Join(t.TempDir(), "decisions.json")
	os.WriteFile(dec, oc.Decisions, 0o600)
	pv := e.preview(dec)
	if pv.Outcome != contract.Refused || codeOf(pv) != "recovery_required" || pv.ExitCode() != 6 {
		t.Fatalf("preview: %s %v", pv.Outcome, pv.Error)
	}
	hasBlocker := false
	for _, c := range conflictsOf2(pv) {
		hasBlocker = hasBlocker || c.Code == "migration_in_progress"
	}
	if !hasBlocker {
		t.Error("no migration_in_progress blocker")
	}
	pl, _, _ := e.svc.computePlan(e.root, dec)
	ap := e.svc.Apply(context.Background(), ApplyRequest{Meta: e.req(), ProjectRoot: e.root, PlanID: pl.PlanID, ExpectedInputDigest: pl.Digest, DecisionsPath: dec, Confirmed: true})
	if ap.Outcome != contract.Refused || codeOf(ap) != "recovery_required" {
		t.Errorf("apply of the other plan: %s %v", ap.Outcome, ap.Error)
	}
	j := filepath.Join(e.mgDir(), e.planID, "journal.jsonl")
	b, _ := os.ReadFile(j)
	lines := strings.Split(string(b), "\n")
	lines[1] = lines[1][:len(lines[1])-3] + "xxx"
	os.WriteFile(j, []byte(strings.Join(lines, "\n")), 0o600)
	dm := e.apply(e.svc, e.digest)
	if dm.Outcome != contract.Refused || codeOf(dm) != "recovery_required" || dm.ExitCode() != 6 {
		t.Errorf("damaged: %s %v", dm.Outcome, dm.Error)
	}
}

func TestNoSpaceBeforeTheFirstChange(t *testing.T) {
	e := newEnv(t, "c01-minimal")
	before := treeHash(t, e.root)
	small := e.service(e.state)
	small.Seams.HasFreeBytes, small.Seams.FreeBytes = true, 100
	r := e.apply(small, e.digest)
	if r.Outcome != contract.Failed || codeOf(r) != "no_space" || r.ExitCode() != 5 || treeHash(t, e.root) != before {
		t.Fatalf("no space: %s %v", r.Outcome, r.Error)
	}
	if _, err := os.Stat(e.mgDir()); err == nil {
		t.Error("state was created before the first change")
	}
}

func TestIOErrorDuringApplyIsPartialAndResumes(t *testing.T) {
	e := newEnv(t, "c01-minimal")
	orig := filepath.Join(e.dir, "orig")
	copyTree(t, e.root, orig)
	n := countEffects(t, e, filepath.Join(e.dir, "s2"), false)
	fullTree := treeHash(t, e.root)
	restore(t, e.root, orig)
	svc := e.service(e.state)
	svc.Seams.HasFaults, svc.Seams.Faults = true, Faults{CrashAfter: -1, IOErrorAt: n - 4, IOErrno: syscall.ENOSPC}
	r := e.apply(svc, e.digest)
	if r.Outcome != contract.Partial || codeOf(r) != "no_space" || r.ExitCode() != 5 || r.CompletedEffects == nil || len(*r.CompletedEffects) != 4 || len(*r.UnknownEffects) != 0 || len(r.ChangedResources) != 4 {
		t.Fatalf("partial: %s %v %+v", r.Outcome, r.Error, r.CompletedEffects)
	}
	if treeHash(t, e.root) == fullTree {
		t.Error("the middle state equals the final state")
	}
	if r2 := e.apply(e.svc, e.digest); r2.Outcome != contract.Succeeded || treeHash(t, e.root) != fullTree {
		t.Fatalf("resume: %s %v", r2.Outcome, r2.Error)
	}
}

func TestPlanDoesNotDependOnTheClock(t *testing.T) {
	e := newEnv(t, "c01-minimal")
	p1, _, _ := e.svc.computePlan(e.root, "")
	later := e.service(e.state)
	later.Clock = func() time.Time { return time.Date(2030, 1, 1, 0, 0, 0, 0, time.UTC) }
	p2, _, _ := later.computePlan(e.root, "")
	if Pretty(p1.Doc) != Pretty(p2.Doc) || p1.Digest != p2.Digest || strings.Contains(Pretty(p1.Doc), "observedAt") {
		t.Error("the plan depends on the clock")
	}
	a, b := e.preview(""), later.Preview(context.Background(), PreviewRequest{Meta: Meta{RequestID: "req-1"}, ProjectRoot: e.root})
	ja, _ := json.Marshal(a)
	jb, _ := json.Marshal(b)
	if string(ja) == string(jb) {
		t.Error("the observation time does not differ in the envelope")
	}
}

func TestRollbackInterruptedKeepsEveryEdit(t *testing.T) {
	e := newEnv(t, "c01-minimal")
	e.apply(e.svc, e.digest)
	const dev = ".devcontainer/devcontainer.json"
	e.write(dev, "EDIT-ONE\n", 0o644)
	applied := filepath.Join(e.dir, "applied")
	copyTree(t, e.root, applied)
	baseState := filepath.Join(e.dir, "base-state")
	copyTree(t, e.state, baseState)
	probe := filepath.Join(e.dir, "probe")
	copyTree(t, baseState, probe)
	n := countEffects(t, e, probe, true)
	var twoWritten int
	for _, torn := range []bool{false, true} {
		for k := 0; k < n; k++ {
			restore(t, e.root, applied)
			st := filepath.Join(e.dir, fmt.Sprintf("st%v-%d", torn, k))
			copyTree(t, baseState, st)
			e.crashRollback(st, k, torn)
			wrote2 := false
			if _, err := os.Lstat(filepath.Join(e.root, dev)); err != nil {
				e.write(dev, "EDIT-TWO\n", 0o644)
				wrote2 = true
				twoWritten++
			}
			e.state = st
			env := e.rollback(e.service(st))
			if env.Outcome != contract.Succeeded {
				t.Fatalf("point %d: %s %v", k, env.Outcome, env.Error)
			}
			kept := strings.Join(values(e.keptFiles()), "")
			if !strings.Contains(kept, "EDIT-ONE") {
				t.Fatalf("point %d (torn=%v): EDIT-ONE lost", k, torn)
			}
			if wrote2 && !strings.Contains(kept+e.read(dev), "EDIT-TWO") {
				t.Fatalf("point %d (torn=%v): EDIT-TWO lost", k, torn)
			}
			named := evidenceWith(env, "kept ")
			var tos []string
			for _, ev := range named {
				tos = append(tos, strings.SplitN(ev, " ", 4)[3])
			}
			recs, _, _, _ := readJournal(filepath.Join(e.mgDir(), e.planID, "journal.jsonl"))
			var jt []string
			paths := map[string]bool{}
			for _, r := range recs {
				if event(r) == "rb_kept" {
					jt = append(jt, strOf(r, "to"))
					paths[strOf(r, "path")] = true
				}
			}
			sort.Strings(tos)
			sort.Strings(jt)
			if fmt.Sprint(tos) != fmt.Sprint(jt) {
				t.Fatalf("point %d: kept files not named: %v vs %v", k, tos, jt)
			}
			for _, c := range conflictsOf2(env) {
				if !paths[c.Path] {
					t.Fatalf("point %d: conflict %s names no kept file", k, c.Path)
				}
			}
		}
	}
	if n != 47 && n != 0 {
		t.Logf("points %d, edit two written %d", n, twoWritten)
	}
	var want map[string]struct {
		Points      int `json:"points"`
		EditTwoWrit int `json:"editTwoWritten"`
	}
	readJSONFile(t, "../../docs/specs/v0-migration/v1/fixtures/scenarios.json", &want)
	w := want["rollback-interrupted-keeps-every-edit"]
	if n != w.Points || twoWritten != w.EditTwoWrit {
		t.Errorf("points %d (model %d), edit two written %d (model %d)", n, w.Points, twoWritten, w.EditTwoWrit)
	}
}

func values(m map[string]string) []string {
	var out []string
	for _, v := range m {
		out = append(out, v)
	}
	sort.Strings(out)
	return out
}

func TestRollbackLeavesTheUsersFile(t *testing.T) {
	e := newEnv(t, "c01-minimal")
	e.svc.Seams.Hook = func(p string) {
		if p == ".devcontainer/install-tools.sh" {
			if _, err := os.Lstat(filepath.Join(e.root, p)); err != nil {
				e.write(p, "USER-FILE\n", 0o644)
			}
		}
	}
	r := e.apply(e.svc, e.digest)
	if r.Outcome != contract.Refused || codeOf(r) != "migration_conflict" {
		t.Fatalf("apply %s %v", r.Outcome, r.Error)
	}
	rb := e.rollback(e.svc)
	if rb.Outcome != contract.Succeeded || e.read(".devcontainer/install-tools.sh") != "USER-FILE\n" {
		t.Fatalf("rollback %s %v; file %q", rb.Outcome, rb.Error, e.read(".devcontainer/install-tools.sh"))
	}
	for _, v := range e.keptFiles() {
		if strings.Contains(v, "USER-FILE") {
			t.Error("the user's file was kept (moved)")
		}
	}
}

func outsideTree(t *testing.T, dir string) map[string]string {
	out := map[string]string{}
	filepath.Walk(dir, func(p string, fi os.FileInfo, err error) error {
		if err == nil && fi.Mode().IsRegular() {
			b, _ := os.ReadFile(p)
			rel, _ := filepath.Rel(dir, p)
			out[rel] = Sha(b)
		}
		return nil
	})
	return out
}

func TestNothingIsDoneThroughALinkedParent(t *testing.T) {
	t.Run("rollback", func(t *testing.T) {
		e := newEnv(t, "c01-minimal")
		e.apply(e.svc, e.digest)
		outside := filepath.Join(e.dir, "outside")
		os.Rename(filepath.Join(e.root, ".devcontainer"), outside)
		os.Symlink(outside, filepath.Join(e.root, ".devcontainer"))
		snap := fmt.Sprint(outsideTree(t, outside))
		rb := e.rollback(e.svc)
		if rb.Outcome != contract.Refused || codeOf(rb) != "migration_conflict" || rb.ExitCode() != 6 || fmt.Sprint(outsideTree(t, outside)) != snap {
			t.Fatalf("%s %v", rb.Outcome, rb.Error)
		}
		if fi, err := os.Lstat(filepath.Join(e.root, ".devcontainer")); err != nil || fi.Mode()&os.ModeSymlink == 0 {
			t.Error("the link is gone")
		}
	})
	t.Run("apply", func(t *testing.T) {
		e := newEnv(t, "c01-minimal")
		outside := filepath.Join(e.dir, "outside")
		var snap string
		swapped := false
		e.svc.Seams.Hook = func(p string) {
			if p == ".devcontainer/install-tools.sh" && !swapped {
				os.Rename(filepath.Join(e.root, ".devcontainer"), outside)
				os.Symlink(outside, filepath.Join(e.root, ".devcontainer"))
				snap = fmt.Sprint(outsideTree(t, outside))
				swapped = true
			}
		}
		r := e.apply(e.svc, e.digest)
		if r.Outcome != contract.Refused || codeOf(r) != "migration_conflict" || r.ExitCode() != 6 || fmt.Sprint(conflictCodes(r)) != "[changed_during_apply]" || !swapped || fmt.Sprint(outsideTree(t, outside)) != snap {
			t.Fatalf("%s %v %v", r.Outcome, r.Error, conflictCodes(r))
		}
	})
}

func TestJournalOfAnotherProjectDoesNotCount(t *testing.T) {
	e := newEnv(t, "c01-minimal")
	if !e.crashApply(e.state, 12, false) {
		t.Fatal("no crash")
	}
	other := filepath.Join(e.dir, "other")
	copyTree(t, e.root, other)
	if p := e.preview(""); p.Outcome != contract.Succeeded {
		t.Errorf("the same plan: %s", p.Outcome)
	}
	toml := e.read("aibox.toml")
	e.write("aibox.toml", strings.Replace(toml, `"minimal"`, `"renamed"`, 1), 0o644)
	own := e.preview("")
	if own.Outcome != contract.Refused || codeOf(own) != "recovery_required" {
		t.Errorf("another plan of the same project: %s %v", own.Outcome, own.Error)
	}
	osvc := e.service(e.state)
	ov := osvc.Preview(context.Background(), PreviewRequest{Meta: e.req(), ProjectRoot: other})
	if ov.Outcome != contract.Succeeded || len(conflictCodes(ov)) > 0 && contains(conflictCodes(ov), "migration_in_progress") {
		t.Errorf("the other project: %s %v", ov.Outcome, conflictCodes(ov))
	}
	pl, _, _ := osvc.computePlan(other, "")
	ap := osvc.Apply(context.Background(), ApplyRequest{Meta: e.req(), ProjectRoot: other, PlanID: pl.PlanID, ExpectedInputDigest: pl.Digest, Confirmed: true})
	if ap.Outcome != contract.Succeeded {
		t.Errorf("apply of the other project: %s %v", ap.Outcome, ap.Error)
	}
}

func TestJournalWithoutManifestChangedNothing(t *testing.T) {
	for k := 1; k <= 3; k++ {
		e := newEnv(t, "c01-minimal")
		before := treeHash(t, e.root)
		if !e.crashApply(e.state, k, false) {
			t.Fatalf("no crash at %d", k)
		}
		if _, err := os.Stat(filepath.Join(e.mgDir(), e.planID, "manifest.json")); err == nil {
			t.Fatalf("%d: a manifest exists", k)
		}
		if treeHash(t, e.root) != before {
			t.Fatalf("%d: the project changed", k)
		}
		e.write("aibox.toml", strings.Replace(e.read("aibox.toml"), `"minimal"`, `"renamed"`, 1), 0o644)
		if p := e.preview(""); p.Outcome != contract.Succeeded {
			t.Errorf("%d: new preview %s %v", k, p.Outcome, p.Error)
		}
		pl, _, _ := e.svc.computePlan(e.root, "")
		if ap := e.svc.Apply(context.Background(), ApplyRequest{Meta: e.req(), ProjectRoot: e.root, PlanID: pl.PlanID, ExpectedInputDigest: pl.Digest, Confirmed: true}); ap.Outcome != contract.Succeeded {
			t.Errorf("%d: new apply %s %v", k, ap.Outcome, ap.Error)
		}
		if rb := e.rollback(e.svc); rb.Outcome != contract.Failed || codeOf(rb) != "plan_not_found" {
			t.Errorf("%d: old rollback %s %v", k, rb.Outcome, rb.Error)
		}
	}
}

func TestEditOfAnActivatedOutputStopsTheApply(t *testing.T) {
	e := newEnv(t, "c01-minimal")
	first, last := e.outs[0].Path, e.outs[len(e.outs)-1].Path
	done := false
	e.svc.Seams.Hook = func(p string) {
		if p == last && !done {
			e.write(first, "// edited after its activation\n", 0o644)
			done = true
		}
	}
	r := e.apply(e.svc, e.digest)
	if r.Outcome != contract.Refused || codeOf(r) != "migration_conflict" || r.ExitCode() != 6 || fmt.Sprint(conflictCodes(r)) != "[changed_during_apply]" ||
		e.read(first) != "// edited after its activation\n" || e.journalState() != jInProgress {
		t.Fatalf("%s %v %v %s", r.Outcome, r.Error, conflictCodes(r), e.journalState())
	}
}

func TestInvalidValueStopsThePlan(t *testing.T) {
	cases, _ := loadFixtures(t)
	c := cases["b30-invalid-latex-engine"]
	dir := t.TempDir()
	e := &env{t: t, dir: dir, c: c, root: materialize(t, dir, c), state: filepath.Join(dir, "state")}
	e.svc = e.service(e.state)
	pl, _, err := e.svc.computePlan(e.root, "")
	if err != nil || pl == nil {
		t.Fatalf("no plan: %v", err)
	}
	before := treeHash(t, e.root)
	r := e.svc.Apply(context.Background(), ApplyRequest{Meta: e.req(), ProjectRoot: e.root, PlanID: pl.PlanID, ExpectedInputDigest: pl.Digest, Confirmed: true})
	if r.Outcome != contract.Refused || codeOf(r) != "migration_conflict" || r.ExitCode() != 6 || treeHash(t, e.root) != before {
		t.Fatalf("%s %v", r.Outcome, r.Error)
	}
	if _, err := os.Stat(filepath.Join(e.state, "aibox", "migrations")); err == nil {
		t.Error("state created")
	}
}

func TestHomeNamesAreNotInThePlan(t *testing.T) {
	e := newEnv(t, "c01-minimal")
	e.write(".aibox-home/.lesshst", "history\n", 0o644)
	f, err := os.Create(filepath.Join(e.root, ".aibox-home", "bad\xff"))
	if err == nil {
		f.Write([]byte("x"))
		f.Close()
	}
	p, _, _ := e.svc.computePlan(e.root, "")
	if p.Digest != e.digest || strings.Contains(Pretty(p.Doc), "\"entries\"") {
		t.Error("the plan depends on the names in the old home")
	}
	if r := e.apply(e.svc, e.digest); r.Outcome != contract.Succeeded {
		t.Errorf("apply %s %v", r.Outcome, r.Error)
	}
}

func TestJournalTailIsCutBeforeAppending(t *testing.T) {
	for name, tail := range map[string]string{"two damaged lines": "37 deadbeef {\"seq\":\n9 00000000 {\"a\":1}\n", "zero bytes": "\x00\x00\x00\x00", "half a line": "12 1234"} {
		e := newEnv(t, "c01-minimal")
		if !e.crashApply(e.state, 12, false) {
			t.Fatal("no crash")
		}
		j := filepath.Join(e.mgDir(), e.planID, "journal.jsonl")
		b, _ := os.ReadFile(j)
		os.WriteFile(j, append(b, tail...), 0o600)
		r := e.apply(e.svc, e.digest)
		recs, good, damaged, _ := readJournal(j)
		fi, _ := os.Stat(j)
		seq := true
		for i, rec := range recs {
			if n, _ := rec.Get("seq"); n != i+1 {
				seq = false
			}
		}
		if r.Outcome != contract.Succeeded || damaged || good != fi.Size() || !seq {
			t.Errorf("%s: %s %v damaged=%v seq=%v", name, r.Outcome, r.Error, damaged, seq)
		}
	}
}

func TestCreateWithoutReplace(t *testing.T) {
	want := map[string]struct {
		outcome contract.Outcome
		effects int
	}{"rename": {contract.Succeeded, 46}, "link": {contract.Succeeded, 48}, "both": {contract.Succeeded, 46}, "neither": {contract.Failed, 0}}
	for name, caps := range map[string][]string{"rename": {"rename_noreplace"}, "link": {"link"}, "both": {"rename_noreplace", "link"}, "neither": {}} {
		e := newEnv(t, "c01-minimal")
		before := treeHash(t, e.root)
		svc := e.service(e.state)
		svc.Seams.HasCreateCaps, svc.Seams.CreateCaps = true, caps
		n := 0
		svc.Seams.Effects = &n
		r := e.apply(svc, e.digest)
		w := want[name]
		if r.Outcome != w.outcome || n != w.effects {
			t.Errorf("%s: %s %v effects %d (model %d)", name, r.Outcome, r.Error, n, w.effects)
		}
		if r.Outcome == contract.Succeeded {
			rb := e.rollback(svc)
			if rb.Outcome != contract.Succeeded || treeHash(t, e.root) != before {
				t.Errorf("%s: rollback %s %v", name, rb.Outcome, rb.Error)
			}
		} else if codeOf(r) != "io_error" || r.ExitCode() != 5 || treeHash(t, e.root) != before {
			t.Errorf("%s: %v", name, r.Error)
		} else if _, err := os.Stat(e.mgDir()); err == nil {
			t.Errorf("%s: state created", name)
		}
	}
}

func TestEveryInterruptionPointWithOnlyAHardLink(t *testing.T) {
	e := newEnv(t, "c01-minimal")
	orig := filepath.Join(e.dir, "orig")
	copyTree(t, e.root, orig)
	lc := func(st string) *Service {
		s := e.service(st)
		s.Seams.HasCreateCaps, s.Seams.CreateCaps = true, []string{"link"}
		return s
	}
	n := 0
	fs := lc(filepath.Join(e.dir, "fs"))
	fs.Seams.Effects = &n
	fs.Seams.HasFaults, fs.Seams.Faults = true, Faults{CrashAfter: 1 << 30, IOErrorAt: -1}
	e.apply(fs, e.digest)
	full := treeHash(t, e.root)
	if n != 48 {
		t.Fatalf("effects %d, the model counts 48", n)
	}
	for k := 0; k < n; k++ {
		restore(t, e.root, orig)
		st := filepath.Join(e.dir, fmt.Sprintf("l%d", k))
		svc := lc(st)
		svc.Seams.HasFaults, svc.Seams.Faults = true, Faults{CrashAfter: k, Torn: k%2 == 1, IOErrorAt: -1}
		if !crashed(func() { e.apply(svc, e.digest) }) {
			t.Fatalf("no crash at %d", k)
		}
		if r := e.apply(lc(st), e.digest); r.Outcome != contract.Succeeded || treeHash(t, e.root) != full {
			t.Fatalf("point %d: %s %v", k, r.Outcome, r.Error)
		}
	}
}

func TestPrivateOutputsMigrateOnce(t *testing.T) {
	e := newEnv(t, "c05-local-overrides")
	e.apply(e.svc, e.digest)
	h := treeHash(t, e.root)
	r := e.apply(e.svc, e.digest)
	ents, _ := os.ReadDir(e.mgDir())
	if r.Outcome != contract.NoChange || treeHash(t, e.root) != h || len(ents) != 1 {
		t.Errorf("%s %v migrations %d", r.Outcome, r.Error, len(ents))
	}
}

func TestReplacedFileKeepsItsMode(t *testing.T) {
	e := newEnv(t, "c42-gitignore-mode-kept")
	before := treeHash(t, e.root)
	e.apply(e.svc, e.digest)
	fi, _ := os.Stat(filepath.Join(e.root, ".gitignore"))
	if fi.Mode().Perm() != 0o600 {
		t.Errorf("after the apply: %o", fi.Mode().Perm())
	}
	rb := e.rollback(e.svc)
	fi, _ = os.Stat(filepath.Join(e.root, ".gitignore"))
	if rb.Outcome != contract.Succeeded || treeHash(t, e.root) != before || fi.Mode().Perm() != 0o600 {
		t.Errorf("rollback %s %v mode %o", rb.Outcome, rb.Error, fi.Mode().Perm())
	}
}

func acquireForTest(s *Service, key operation.LockKey) (func(), error) {
	l, err := operation.TryAcquire(context.Background(), s.LockDir, key)
	if err != nil {
		return nil, err
	}
	return func() { _ = l.Release() }, nil
}

// The parity cases p48 and p50 of operator-interface@v5: a stale digest with the identifier of the plan, and a rollback of
// an unknown plan with the digest of the plan.
func TestStaleDigestAndUnknownPlanOfTheParityCases(t *testing.T) {
	e := newEnv(t, "c01-minimal")
	r := e.svc.Apply(context.Background(), ApplyRequest{Meta: e.req(), ProjectRoot: e.root, PlanID: e.planID, ExpectedInputDigest: "sha256:" + strings.Repeat("3", 64), Confirmed: true})
	if r.Outcome != contract.Refused || codeOf(r) != "input_changed" || r.ExitCode() != 2 {
		t.Errorf("p48: %s %v exit %d", r.Outcome, r.Error, r.ExitCode())
	}
	e.apply(e.svc, e.digest)
	rb := e.svc.Rollback(context.Background(), RollbackRequest{Meta: e.req(), ProjectRoot: e.root, PlanID: "mg-" + strings.Repeat("0", 20), ExpectedInputDigest: e.digest, Confirmed: true})
	if rb.Outcome != contract.Failed || codeOf(rb) != "plan_not_found" || rb.ExitCode() != 2 {
		t.Errorf("p50: %s %v exit %d", rb.Outcome, rb.Error, rb.ExitCode())
	}
	un := e.svc.Apply(context.Background(), ApplyRequest{Meta: e.req(), ProjectRoot: e.root, PlanID: "mg-" + strings.Repeat("0", 20), ExpectedInputDigest: e.digest, Confirmed: true})
	if un.Outcome != contract.Failed || codeOf(un) != "plan_not_found" {
		t.Errorf("apply of an unknown plan: %s %v", un.Outcome, un.Error)
	}
	no := e.svc.Apply(context.Background(), ApplyRequest{Meta: e.req(), ProjectRoot: e.root, PlanID: e.planID, ExpectedInputDigest: e.digest})
	if no.Outcome != contract.Refused || codeOf(no) != "not_authorized" {
		t.Errorf("apply without the confirmation: %s %v", no.Outcome, no.Error)
	}
}

func TestCancelledApplyStopsAtABoundaryAndResumes(t *testing.T) {
	e := newEnv(t, "c01-minimal")
	orig := filepath.Join(e.dir, "orig")
	copyTree(t, e.root, orig)
	e.apply(e.svc, e.digest)
	fullTree := treeHash(t, e.root)
	for _, c := range []struct {
		name string
		err  error
		code string
		exit int
		out  contract.Outcome
	}{{"cancelled", context.Canceled, "operation_cancelled", 130, contract.Partial}, {"deadline", context.DeadlineExceeded, "operation_timeout", 124, contract.Partial}} {
		restore(t, e.root, orig)
		os.RemoveAll(e.state)
		var ctx context.Context
		var cancel context.CancelFunc
		if c.err == context.Canceled {
			ctx, cancel = context.WithCancel(context.Background())
		} else {
			ctx, cancel = context.WithDeadline(context.Background(), time.Now().Add(-time.Second))
		}
		defer cancel()
		seen := 0
		svc := e.service(e.state)
		svc.Seams.Hook = func(p string) {
			seen++
			if seen == 3 && c.err == context.Canceled {
				cancel()
			}
		}
		if c.err != context.Canceled { // a deadline that passes after the second activation: replace the context by one that expires then
			ctx2, cancel2 := context.WithCancelCause(context.Background())
			ctx = &deadlineAfter{Context: ctx2, cancel: cancel2, expire: func() bool { return seen >= 3 }}
		}
		r := svc.Apply(ctx, ApplyRequest{Meta: e.req(), ProjectRoot: e.root, PlanID: e.planID, ExpectedInputDigest: e.digest, Confirmed: true})
		if r.Outcome != c.out || codeOf(r) != c.code || r.ExitCode() != c.exit || r.CompletedEffects == nil || len(*r.CompletedEffects) != 2 {
			t.Fatalf("%s: %s %v exit %d completed %+v", c.name, r.Outcome, r.Error, r.ExitCode(), r.CompletedEffects)
		}
		if e.journalState() != jInProgress {
			t.Errorf("%s: journal %s", c.name, e.journalState())
		}
		if r2 := e.apply(e.svc, e.digest); r2.Outcome != contract.Succeeded || treeHash(t, e.root) != fullTree {
			t.Fatalf("%s: resume %s %v", c.name, r2.Outcome, r2.Error)
		}
	}
	// a context that is over before the lock: no effect, no state
	restore(t, e.root, orig)
	os.RemoveAll(e.state)
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	r := e.svc.Apply(ctx, ApplyRequest{Meta: e.req(), ProjectRoot: e.root, PlanID: e.planID, ExpectedInputDigest: e.digest, Confirmed: true})
	if r.Outcome != contract.Cancelled || r.ExitCode() != 130 || treeHash(t, e.root) != treeHash(t, orig) {
		t.Errorf("%s %v", r.Outcome, r.Error)
	}
}

// deadlineAfter is a context whose deadline passes when expire says so.
type deadlineAfter struct {
	context.Context
	cancel context.CancelCauseFunc
	expire func() bool
}

func (d *deadlineAfter) Err() error {
	if d.expire() {
		return context.DeadlineExceeded
	}
	return d.Context.Err()
}

func TestOperationRecordsEndInTheStateOfTheOutcome(t *testing.T) {
	e := newEnv(t, "c01-minimal")
	records := filepath.Join(e.dir, "ops")
	os.MkdirAll(records, 0o700)
	store, err := operation.OpenOperationRecordStore(records)
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	e.svc.Store = store
	pv := e.preview("")
	e.apply(e.svc, e.digest)
	e.apply(e.svc, e.digest)
	e.apply(e.svc, "sha256:"+strings.Repeat("4", 64))
	e.rollback(e.svc)
	e.rollback(e.svc)
	list, err := store.List()
	if err != nil {
		t.Fatal(err)
	}
	if pv.Outcome != contract.Succeeded || len(list) != 5 {
		t.Fatalf("%d records (a preview writes none)", len(list))
	}
	states := map[string]int{}
	for _, r := range list {
		states[string(r.Operation)+":"+r.State]++
		if r.Result == nil || string(r.Result.Outcome) != r.State {
			t.Errorf("record %s: state %s, result %v", r.OperationID, r.State, r.Result)
		}
	}
	want := map[string]int{"migrate_apply:succeeded": 1, "migrate_apply:no_change": 1, "migrate_apply:refused": 1, "migrate_rollback:succeeded": 1, "migrate_rollback:no_change": 1}
	if fmt.Sprint(states) != fmt.Sprint(want) {
		t.Errorf("%v, want %v", states, want)
	}
}
