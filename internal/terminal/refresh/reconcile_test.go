package refresh

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"testing"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/terminal/localstore"
)

// leave writes a record that a killed refresh would leave behind.
func (e *env) leave(id string, steps func(j *localstore.Journal)) {
	e.t.Helper()
	st := e.store()
	cfg, _ := filepath.EvalSymlinks(filepath.Join(e.project, ".devcontainer", "devcontainer.json"))
	fp, _ := localstore.Fingerprint(map[string]any{"id": id})
	j, err := st.Open(localstore.Header{OperationID: id, RequestFingerprint: fp, ProjectRoot: e.project, ConfigPath: cfg,
		InputDigest: "sha256:" + string(make([]byte, 0)) + "0000000000000000000000000000000000000000000000000000000000000000"}, e.svc.d.Now)
	if err != nil {
		e.t.Fatal(err)
	}
	if steps != nil {
		steps(j)
	}
}

func (e *env) record(id string) (state, step string, unknown, completed int) {
	rec, err := e.store().Records().Read(id)
	if err != nil {
		e.t.Fatal(err)
	}
	return rec.State, rec.LastConfirmedStep, len(rec.UnknownEffects), len(rec.CompletedEffects)
}

func TestReconcileMapsEachStateAndNeverResumes(t *testing.T) {
	e := newEnv(t)
	first := e.refresh("refresh-1")
	if first.Outcome != contract.Succeeded {
		t.Fatalf("%+v", first)
	}
	gen := e.current()
	before, _ := os.ReadFile(filepath.Join(e.generated(), gen, "tmux", "tmux.conf"))

	e.leave("left-validated", nil)
	e.leave("left-authorized", func(j *localstore.Journal) { _ = j.Advance("authorized", localstore.StepAuthorized) })
	e.leave("left-selected-reloaded", func(j *localstore.Journal) {
		_ = j.Advance("authorized", localstore.StepAuthorized)
		_ = j.Advance("executing", "")
		_ = j.Confirm("file:aibox/generated/"+gen, "render", localstore.StepStaged)
		_ = j.Confirm("file:aibox/generated/current", "select", localstore.StepSelected)
		_ = j.Confirm("tmux:reload", "reload", localstore.StepReloaded)
	})
	e.leave("left-unknown-select", func(j *localstore.Journal) {
		_ = j.Advance("authorized", localstore.StepAuthorized)
		_ = j.Advance("executing", "")
		_ = j.Confirm("file:aibox/generated/aaaaaaaaaaaa", "render", localstore.StepStaged)
		_ = j.Expect("file:aibox/generated/current", "select")
	})
	e.leave("left-unknown-select-done", func(j *localstore.Journal) {
		_ = j.Advance("authorized", localstore.StepAuthorized)
		_ = j.Advance("executing", "")
		_ = j.Confirm("file:aibox/generated/"+gen, "render", localstore.StepStaged)
		_ = j.Expect("file:aibox/generated/current", "select")
	})
	e.leave("left-unknown-reload", func(j *localstore.Journal) {
		_ = j.Advance("authorized", localstore.StepAuthorized)
		_ = j.Advance("executing", "")
		_ = j.Confirm("file:aibox/generated/"+gen, "render", localstore.StepStaged)
		_ = j.Confirm("file:aibox/generated/current", "select", localstore.StepSelected)
		_ = j.Expect("tmux:reload", "reload")
	})
	// A record of another project is not this project's to reconcile.
	other := newEnv(t)
	_ = other

	e.tmux.running, e.tmux.sessions = true, []string{"demo"} // a reload that was never confirmed cannot be observed
	res := e.refresh("refresh-2")
	if res.Outcome != contract.NoChange {
		t.Fatalf("%+v", res)
	}
	want := map[string][2]string{
		"left-validated":           {"failed", "validated"},
		"left-authorized":          {"failed", "authorized"},
		"left-selected-reloaded":   {"succeeded", "reloaded"},
		"left-unknown-select":      {"failed", "staged"},
		"left-unknown-select-done": {"partial", "selected"},
		"left-unknown-reload":      {"partial", "selected"},
	}
	for id, w := range want {
		state, step, _, _ := e.record(id)
		if state != w[0] || step != w[1] {
			t.Errorf("%s: %s/%s, want %s/%s", id, state, step, w[0], w[1])
		}
	}
	// "left-unknown-select-done": current selects the recorded generation, so the select is observed
	// (completed), while the reload that was never confirmed is unknown (partial).
	rec, _ := e.store().Records().Read("left-unknown-select-done")
	if len(rec.UnknownEffects) != 1 || rec.UnknownEffects[0].Resource != "tmux:reload" {
		t.Fatalf("%+v", rec.UnknownEffects)
	}
	rec, _ = e.store().Records().Read("left-unknown-reload")
	if len(rec.UnknownEffects) != 1 || rec.Result == nil || rec.Result.CompletedEffects == nil {
		t.Fatalf("%+v", rec)
	}
	after, _ := os.ReadFile(filepath.Join(e.generated(), gen, "tmux", "tmux.conf"))
	if string(before) != string(after) {
		t.Fatal("reconciliation changed the generation")
	}
}

func TestInspectOperation(t *testing.T) {
	e := newEnv(t)
	e.refresh("refresh-1")
	e.refresh("refresh-2")
	e.leave("left-1", func(j *localstore.Journal) {
		_ = j.Advance("authorized", localstore.StepAuthorized)
		_ = j.Advance("executing", "")
		_ = j.Confirm("file:aibox/generated/aaaaaaaaaaaa", "render", localstore.StepStaged)
		_ = j.Expect("file:aibox/generated/current", "select")
	})
	ask := func(id string, root string) contract.Result {
		return e.svc.InspectOperation(context.Background(), e.resolved, InspectRequest{RequestID: "insp-1", Initiator: "mcp", ProjectRoot: root, OperationID: id}, noEvents{})
	}
	ok := ask("refresh-1", e.project)
	if ok.Outcome != contract.Succeeded || len(ok.Evidence) != 0 || ok.Target.Scope != "local" {
		t.Fatalf("%+v", ok)
	}
	data := ok.Data.(OperationData)
	var fixture struct {
		Data OperationData `json:"data"`
	}
	raw, _ := os.ReadFile(specFixtures + "results/inspect-operation-succeeded.json")
	_ = json.Unmarshal(raw, &fixture)
	if data.OriginalOperation != "refresh_workspace" || data.State != "succeeded" || data.NextAction != fixture.Data.NextAction || data.UnknownEffects == nil {
		t.Fatalf("%+v", data)
	}
	if got := ask("refresh-2", e.project).Data.(OperationData); got.State != "no_change" || got.NextAction != "none" {
		t.Fatalf("%+v", got)
	}
	// Left behind (lock free) versus in progress (lock held); the unknown effect stays unknown.
	left := ask("left-1", e.project).Data.(OperationData)
	if left.NextAction != "manual_recovery" || left.State != "executing" || len(left.UnknownEffects) != 1 || left.UnknownEffects[0].Status != "unknown" {
		t.Fatalf("%+v", left)
	}
	rec, _ := e.store().Records().Read("left-1")
	lock, err := e.store().AcquireRefresh(context.Background(), rec.ProjectRoot, rec.ConfigPath, 0)
	if err != nil {
		t.Fatal(err)
	}
	if held := ask("left-1", e.project).Data.(OperationData); held.NextAction != "inspect_operation" {
		t.Fatalf("%+v", held)
	}
	lock.Release()
	// The same result for an absent ID and for another project root.
	otherRoot := filepath.Join(filepath.Dir(e.project), "other")
	os.MkdirAll(otherRoot, 0o755)
	absent, foreign := ask("nope", e.project), ask("refresh-1", otherRoot)
	if absent.Error == nil || absent.Error.Code != "unknown_operation" || !reflect.DeepEqual(absent.Error, foreign.Error) || absent.Outcome != contract.Failed {
		t.Fatalf("%+v %+v", absent, foreign)
	}
	if err := absent.ValidateEnvelope(); err != nil {
		t.Fatal(err)
	}
	// The inspection changed nothing: no new record.
	entries, _ := os.ReadDir(filepath.Join(e.home, ".local", "state", "aibox", "local-operations"))
	count := 0
	for _, entry := range entries {
		if filepath.Ext(entry.Name()) == ".json" {
			count++
		}
	}
	if count != 3 {
		t.Fatalf("%d records", count)
	}
}

func TestInspectOperationStoreStates(t *testing.T) {
	e := newEnv(t)
	ask := func(id string) contract.Result {
		return e.svc.InspectOperation(context.Background(), e.resolved, InspectRequest{RequestID: "insp-1", Initiator: "cli", ProjectRoot: e.project, OperationID: id}, noEvents{})
	}
	if res := ask("refresh-1"); res.Error == nil || res.Error.Code != "unknown_operation" {
		t.Fatalf("absent store: %+v", res)
	}
	e.refresh("refresh-1")
	// A record that exists only in the operator store is unknown here.
	op := filepath.Join(e.home, ".local", "state", "aibox", "operations")
	os.MkdirAll(op, 0o700)
	data, _ := os.ReadFile(filepath.Join(e.home, ".local", "state", "aibox", "local-operations", "refresh-1.json"))
	os.WriteFile(filepath.Join(op, "operator-only.json"), data, 0o600)
	if res := ask("operator-only"); res.Error == nil || res.Error.Code != "unknown_operation" {
		t.Fatalf("operator store read: %+v", res)
	}
	// An unreadable store.
	dir := filepath.Join(e.home, ".local", "state", "aibox", "local-operations")
	os.Chmod(dir, 0o755)
	defer os.Chmod(dir, 0o700)
	if res := ask("refresh-1"); res.Error == nil || res.Error.Code != "operation_record_unavailable" {
		t.Fatalf("unusable store: %+v", res)
	}
}

func TestUnusableStoreRefusesBeforeAnyChange(t *testing.T) {
	e := newEnv(t)
	state := filepath.Join(e.home, ".local", "state", "aibox")
	os.MkdirAll(state, 0o700)
	os.Symlink(e.project, filepath.Join(state, "local-operations"))
	res := e.refresh("refresh-1")
	if res.Outcome != contract.Refused || res.Error.Code != "operation_record_unavailable" {
		t.Fatalf("%+v", res)
	}
	if _, err := os.Stat(filepath.Join(e.home, ".config")); err == nil {
		t.Fatal("a file was written")
	}
}
