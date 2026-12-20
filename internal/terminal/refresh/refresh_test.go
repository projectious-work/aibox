package refresh

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/logging"
	"github.com/projectious-work/aibox/internal/settings"
	"github.com/projectious-work/aibox/internal/terminal/localstore"
)

const specFixtures = "../../../docs/specs/terminal-workspace/v3/fixtures/"

type noEvents struct{}

func (noEvents) Emit(logging.Event) {}

// fakeTmux answers the tmux commands of the use case.
type fakeTmux struct {
	mu       sync.Mutex
	calls    [][]string
	running  bool
	sessions []string
	// failSource returns the stderr for a source-file of the given path and
	// content, or "" for success.
	failSource func(path string, content string) string
	sourced    []string
}

func (f *fakeTmux) Run(_ context.Context, argv []string) (Output, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.calls = append(f.calls, argv)
	if argv[0] != "tmux" {
		return Output{ExitCode: 1}, errors.New("not found")
	}
	var sub []string
	for i, a := range argv {
		if a == "-S" {
			sub = argv[i+2:]
			break
		}
	}
	if len(sub) > 1 && sub[0] == "-f" {
		sub = sub[2:]
	}
	socket := argv[2]
	private := strings.Contains(socket, "aibox-validate-")
	switch sub[0] {
	case "list-sessions":
		if !f.running {
			return Output{ExitCode: 1, Stderr: "no server running"}, nil
		}
		return Output{Stdout: strings.Join(f.sessions, "\n")}, nil
	case "source-file":
		data, _ := os.ReadFile(sub[1])
		f.sourced = append(f.sourced, sub[1])
		if f.failSource != nil {
			if msg := f.failSource(sub[1], string(data)); msg != "" {
				return Output{ExitCode: 1, Stderr: msg}, nil
			}
		}
		_ = private
		return Output{}, nil
	}
	return Output{}, nil
}

func (f *fakeTmux) commands(name string) int {
	n := 0
	for _, c := range f.calls {
		for _, a := range c {
			if a == name {
				n++
				break
			}
		}
	}
	return n
}

type env struct {
	t        *testing.T
	home     string
	project  string
	marker   string
	svc      *Service
	tmux     *fakeTmux
	resolved *settings.Resolved
	clock    time.Time
}

func newEnv(t *testing.T) *env {
	t.Helper()
	base, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	e := &env{t: t, home: filepath.Join(base, "home"), project: filepath.Join(base, "project"), tmux: &fakeTmux{}, clock: time.Date(2026, 6, 1, 0, 0, 0, 0, time.UTC)}
	for _, dir := range []string{e.home, filepath.Join(e.project, ".devcontainer"), filepath.Join(base, "marker")} {
		if err := os.MkdirAll(dir, 0o700); err != nil {
			t.Fatal(err)
		}
	}
	e.writeDefinition(`{"name":"demo","image":"x"}`)
	e.marker = filepath.Join(base, "marker", "feature.json")
	e.writeMarker(FeatureVersion)
	loaded := settings.Load(settings.OSFileSystem{}, settings.Request{Mode: settings.ModeCLI, GOOS: "linux", Environ: []string{"HOME=" + e.home}, WorkDir: e.project})
	resolved, rejection := loaded.Resolve(settings.ReadProject(e.project))
	if rejection != nil {
		t.Fatalf("%+v", rejection)
	}
	e.resolved = resolved
	e.svc = NewService(Deps{Home: e.home, ConfigHome: filepath.Join(e.home, ".config"), StateHome: filepath.Join(e.home, ".local", "state"),
		Marker: e.marker, Tmux: "tmux", Socket: filepath.Join(e.home, ".tmux", "aibox.sock"), Runner: e.tmux,
		Now: func() time.Time { e.clock = e.clock.Add(time.Second); return e.clock }, LockWait: 50 * time.Millisecond})
	return e
}

func (e *env) writeDefinition(text string) {
	if err := os.WriteFile(filepath.Join(e.project, ".devcontainer", "devcontainer.json"), []byte(text), 0o600); err != nil {
		e.t.Fatal(err)
	}
}

func (e *env) writeMarker(version string) {
	data, _ := json.Marshal(Marker{FeatureVersion: version, AssetRoot: "/usr/local/share/aibox/" + version + "/terminal/", Items: []MarkerItem{}})
	if err := os.WriteFile(e.marker, data, 0o644); err != nil {
		e.t.Fatal(err)
	}
}

func (e *env) refresh(id string, mutate ...func(*Request)) contract.Result {
	req := Request{RequestID: id, Initiator: "cli", ProjectRoot: e.project, Scope: "tmux"}
	for _, m := range mutate {
		m(&req)
	}
	return e.svc.Refresh(context.Background(), e.resolved, req, noEvents{})
}

func (e *env) store() *localstore.Store {
	s, err := localstore.Open(localstore.Dir(e.home, filepath.Join(e.home, ".local", "state")), false)
	if err != nil {
		e.t.Fatal(err)
	}
	e.t.Cleanup(func() { s.Close() })
	return s
}

func (e *env) generated() string { return filepath.Join(e.home, ".config", "aibox", "generated") }

func (e *env) current() string {
	target, err := os.Readlink(filepath.Join(e.generated(), "current"))
	if err != nil {
		return ""
	}
	return target
}

func (e *env) layout(l string) func(*Request) { return func(r *Request) { r.Layout = l } }

func warnings(r contract.Result) string { return strings.Join(r.Warnings, ",") }

func TestFirstRefreshWithoutServerThenNoChange(t *testing.T) {
	e := newEnv(t)
	first := e.refresh("refresh-1")
	if first.Outcome != contract.Succeeded || first.Error != nil {
		t.Fatalf("%+v", first)
	}
	if err := first.ValidateEnvelope(); err != nil {
		t.Fatal(err)
	}
	if warnings(first) != "reload_skipped_no_server" {
		t.Fatalf("warnings = %v", first.Warnings)
	}
	data := first.Data.(Data)
	id := e.current()
	if len(id) != 12 || data.RebuildRequired || data.SessionRestartRequired {
		t.Fatalf("id %q data %+v", id, data)
	}
	last := data.ChangedFiles[len(data.ChangedFiles)-1]
	if !strings.Contains(strings.Join(data.ChangedFiles, " "), "aibox/generated/"+id+"/tmux/tmux.conf") || last != "file:tmux/tmux.conf" && last != "file:aibox/generated/current" {
		t.Fatalf("changed %v", data.ChangedFiles)
	}
	if !strings.Contains(strings.Join(data.ChangedFiles, " "), "tmux/tmux.conf") {
		t.Fatal("the starter is not listed")
	}
	if got := first.Evidence; len(got) != 1 || got[0] != "operation-record:refresh-1" {
		t.Fatalf("evidence %v", got)
	}
	starter, err := os.ReadFile(filepath.Join(e.home, ".config", "tmux", "tmux.conf"))
	if err != nil || !strings.Contains(string(starter), e.svc.IncludeLine()) {
		t.Fatalf("starter %q %v", starter, err)
	}
	rec, err := e.store().Records().Read("refresh-1")
	if err != nil || rec.State != "succeeded" || rec.LastConfirmedStep != "selected" || rec.Result == nil {
		t.Fatalf("record %+v %v", rec, err)
	}
	var render, selectEffect bool
	for _, eff := range rec.CompletedEffects {
		render = render || eff.Action == "render" && eff.Resource == "file:aibox/generated/"+id
		selectEffect = selectEffect || eff.Action == "select" && eff.Resource == "file:aibox/generated/current"
	}
	if !render || !selectEffect || len(rec.UnknownEffects) != 0 {
		t.Fatalf("effects %+v", rec)
	}
	info, _ := os.Stat(filepath.Join(e.home, ".local", "state", "aibox", "local-operations", "refresh-1.json"))
	if info.Mode().Perm() != 0o600 {
		t.Fatalf("mode %v", info.Mode())
	}

	second := e.refresh("refresh-2")
	if second.Outcome != contract.NoChange || len(second.Data.(Data).ChangedFiles) != 0 || warnings(second) != "" {
		t.Fatalf("%+v", second)
	}
	rec, _ = e.store().Records().Read("refresh-2")
	if rec.State != "no_change" || rec.LastConfirmedStep != "authorized" {
		t.Fatalf("%+v", rec)
	}
}

func TestReplayAndReuse(t *testing.T) {
	e := newEnv(t)
	first := e.refresh("refresh-1")
	replay := e.refresh("refresh-1")
	if replay.Outcome != first.Outcome || warnings(replay) != warnings(first)+",replayed_result" {
		t.Fatalf("%v", replay.Warnings)
	}
	before, _ := os.ReadDir(filepath.Join(e.home, ".local", "state", "aibox", "local-operations"))
	other := e.refresh("refresh-1", e.layout("ai"))
	if other.Outcome != contract.Refused || other.Error.Code != "request_id_reused" || len(other.Evidence) != 0 {
		t.Fatalf("%+v", other)
	}
	after, _ := os.ReadDir(filepath.Join(e.home, ".local", "state", "aibox", "local-operations"))
	if len(before) != len(after) {
		t.Fatal("a refusal changed the store")
	}
}

func TestTombstoneOnlyIDIsReused(t *testing.T) {
	e := newEnv(t)
	e.refresh("refresh-1")
	st := e.store()
	rec, _ := st.Records().Read("refresh-1")
	old := e.clock.Add(-40 * 24 * time.Hour)
	_ = old
	e.clock = e.clock.Add(31 * 24 * time.Hour)
	e.refresh("refresh-3") // the retention replaces refresh-1 by a tombstone
	if _, err := st.Records().Read("refresh-1"); err == nil {
		t.Fatal("the record should have been replaced")
	}
	if _, ok := st.ReadTombstone("refresh-1"); !ok {
		t.Fatal("no tombstone")
	}
	reuse := e.refresh("refresh-1")
	if reuse.Error == nil || reuse.Error.Code != "request_id_reused" {
		t.Fatalf("%+v", reuse)
	}
	_ = rec
}

func TestRefusalsLeaveNoRecordAndNoFile(t *testing.T) {
	e := newEnv(t)
	cases := []struct {
		name string
		do   func() contract.Result
		code string
	}{
		{"theme scope", func() contract.Result { return e.refresh("r-1", func(r *Request) { r.Scope = "theme" }) }, "unsupported_definition"},
		{"input changed", func() contract.Result {
			return e.refresh("r-2", func(r *Request) { r.ExpectedInputDigest = "sha256:" + strings.Repeat("1", 64) })
		}, "input_changed"},
		{"marker version", func() contract.Result { e.writeMarker("0.0.1"); return e.refresh("r-3") }, "unsupported_definition"},
		{"marker absent", func() contract.Result { os.Remove(e.marker); return e.refresh("r-4") }, "unsupported_definition"},
	}
	for _, c := range cases {
		res := c.do()
		if res.Outcome != contract.Refused || res.Error == nil || res.Error.Code != c.code || len(res.Evidence) != 0 {
			t.Fatalf("%s: %+v", c.name, res)
		}
		if err := res.ValidateEnvelope(); err != nil {
			t.Fatalf("%s: %v", c.name, err)
		}
	}
	for _, p := range []string{filepath.Join(e.home, ".config"), filepath.Join(e.home, ".local")} {
		if _, err := os.Stat(p); err == nil {
			t.Fatalf("%s was created by a refusal", p)
		}
	}
}

func TestPinConflictRefusesBeforeAnyChange(t *testing.T) {
	e := newEnv(t)
	data, _ := json.Marshal(Marker{FeatureVersion: FeatureVersion, AssetRoot: filepath.Join(e.home, "assets"), Items: []MarkerItem{{Name: "tmux-yank", Kind: "plugin", Value: strings.Repeat("a", 40)}}})
	os.WriteFile(e.marker, data, 0o644)
	os.MkdirAll(filepath.Join(e.home, "assets", "tmux", "plugins", "tmux-yank"), 0o755)
	os.WriteFile(filepath.Join(e.home, "assets", "tmux", "plugins", "tmux-yank", ".aibox-pin"), []byte(strings.Repeat("b", 40)), 0o644)
	res := e.refresh("r-1")
	if res.Error == nil || res.Error.Code != "unsupported_definition" || !strings.Contains(res.Error.Message, "tmux-yank") {
		t.Fatalf("%+v", res)
	}
	os.WriteFile(filepath.Join(e.home, "assets", "tmux", "plugins", "tmux-yank", ".aibox-pin"), []byte(strings.Repeat("a", 40)+"\n"), 0o644)
	if res := e.refresh("r-2"); res.Outcome != contract.Succeeded {
		t.Fatalf("%+v", res)
	}
}

func TestBusyWhenAnotherRefreshHoldsTheLock(t *testing.T) {
	e := newEnv(t)
	e.refresh("refresh-1")
	cfg := filepath.Join(e.project, ".devcontainer", "devcontainer.json")
	canonical, _ := filepath.EvalSymlinks(cfg)
	lock, err := e.store().AcquireRefresh(context.Background(), e.project, canonical, 0)
	if err != nil {
		t.Fatal(err)
	}
	res := e.refresh("refresh-2")
	lock.Release()
	if res.Outcome != contract.Refused || res.Error.Code != "busy" || !res.Error.Retryable {
		t.Fatalf("%+v", res)
	}
}

func TestTargetNotOwned(t *testing.T) {
	e := newEnv(t)
	e.refresh("refresh-1")
	cur := filepath.Join(e.generated(), "current")
	os.Remove(cur)
	os.Symlink("/etc", cur)
	res := e.refresh("refresh-2")
	if res.Outcome != contract.Refused || res.Error.Code != "target_not_owned" || res.Error.Category != "denied" {
		t.Fatalf("%+v", res)
	}
	if target, _ := os.Readlink(cur); target != "/etc" {
		t.Fatal("the link was changed")
	}
	// A symbolic link as the aibox directory.
	e2 := newEnv(t)
	os.MkdirAll(filepath.Join(e2.home, ".config"), 0o755)
	os.Symlink(e2.project, filepath.Join(e2.home, ".config", "aibox"))
	if res := e2.refresh("refresh-1"); res.Error == nil || res.Error.Code != "target_not_owned" {
		t.Fatalf("%+v", res)
	}
	// A writable generation directory is refused too.
	e3 := newEnv(t)
	e3.refresh("refresh-1")
	id := e3.current()
	os.Chmod(filepath.Join(e3.generated(), id), 0o777)
	e3.writeDefinition(`{"name":"demo","image":"x"}`)
	if res := e3.refresh("refresh-2"); res.Error == nil || res.Error.Code != "target_not_owned" {
		t.Fatalf("%+v", res)
	}
}

// Minor 7: a `current` that points to something that is no generation is answered with the way out, not with "edit the configuration".
func TestDamagedCurrentNamesTheLinkToRemove(t *testing.T) {
	e := newEnv(t)
	e.refresh("refresh-1")
	cur := filepath.Join(e.generated(), "current")
	os.Remove(cur)
	os.MkdirAll(filepath.Join(e.generated(), "broken"), 0o700)
	os.Symlink(filepath.Join(e.generated(), "broken"), cur)
	res := e.refresh("refresh-2")
	if res.Outcome != contract.Refused || res.Error == nil || res.Error.Code != "target_not_owned" {
		t.Fatalf("%+v", res)
	}
	if res.Error.NextAction != "manual_recovery" || !strings.Contains(res.Error.Message, "remove "+cur) {
		t.Fatalf("the answer does not name the link to remove: %+v", res.Error)
	}
	os.Remove(cur)
	if res := e.refresh("refresh-3"); res.Outcome != contract.Succeeded && res.Outcome != contract.NoChange {
		t.Fatalf("removing the link does not repair it: %+v", res)
	}
	// A link that points into a real generation whose files changed stays `edit_configuration`: removing the link does not help there.
	e2 := newEnv(t)
	e2.refresh("refresh-1")
	id := e2.current()
	os.Chmod(filepath.Join(e2.generated(), id), 0o777)
	e2.writeDefinition(`{"name":"demo","image":"x"}`)
	if res := e2.refresh("refresh-2"); res.Error == nil || res.Error.NextAction != "edit_configuration" {
		t.Fatalf("%+v", res.Error)
	}
}

func TestLeftoversAreRemovedAndNeverSelected(t *testing.T) {
	e := newEnv(t)
	os.MkdirAll(filepath.Join(e.generated(), ".staging-abc", "tmux"), 0o700)
	os.WriteFile(filepath.Join(e.generated(), ".staging-abc", "tmux", "x"), []byte("x"), 0o600)
	os.Symlink("deadbeef0000", filepath.Join(e.generated(), ".current-zzz"))
	if res := e.refresh("refresh-1"); res.Outcome != contract.Succeeded {
		t.Fatalf("%+v", res)
	}
	entries, _ := os.ReadDir(e.generated())
	for _, entry := range entries {
		if strings.HasPrefix(entry.Name(), ".") {
			t.Fatalf("left over %s", entry.Name())
		}
	}
}

func TestSymlinkedConfigHomeIsAcceptedWithWarning(t *testing.T) {
	e := newEnv(t)
	real := filepath.Join(filepath.Dir(e.home), "dotfiles")
	os.MkdirAll(real, 0o755)
	os.Symlink(real, filepath.Join(e.home, ".config"))
	res := e.refresh("refresh-1")
	if res.Outcome != contract.Succeeded || !strings.Contains(warnings(res), "symlinked_parent") {
		t.Fatalf("%+v", res)
	}
	if _, err := os.Stat(filepath.Join(real, "aibox", "generated", "current")); err != nil {
		t.Fatal(err)
	}
}

func TestExistingStarterIsNeverTouched(t *testing.T) {
	e := newEnv(t)
	dir := filepath.Join(e.home, ".config", "tmux")
	os.MkdirAll(dir, 0o755)
	user := []byte("set -g mouse off\n")
	os.WriteFile(filepath.Join(dir, "tmux.conf"), user, 0o600)
	os.WriteFile(filepath.Join(dir, "user.conf"), []byte("u"), 0o600)
	res := e.refresh("refresh-1")
	if res.Outcome != contract.Succeeded || !strings.Contains(warnings(res), "managed_integration_inactive") {
		t.Fatalf("%+v", res)
	}
	got, _ := os.ReadFile(filepath.Join(dir, "tmux.conf"))
	if string(got) != string(user) {
		t.Fatal("the user's starter was changed")
	}
}

func TestScopeAllAddsThemeDeferred(t *testing.T) {
	e := newEnv(t)
	res := e.refresh("refresh-1", func(r *Request) { r.Scope = "all" })
	if !strings.Contains(warnings(res), "theme_deferred") {
		t.Fatalf("%v", res.Warnings)
	}
}

func TestRunningServerReloadsInOrderAndKeepsThePreviousGeneration(t *testing.T) {
	e := newEnv(t)
	e.refresh("refresh-1")
	prev := e.current()
	e.tmux.running, e.tmux.sessions = true, []string{"demo"}
	res := e.refresh("refresh-2", e.layout("ai"))
	if res.Outcome != contract.Succeeded || strings.Contains(warnings(res), "reload_skipped_no_server") {
		t.Fatalf("%+v", res)
	}
	now := e.current()
	if now == prev {
		t.Fatal("the pointer did not move")
	}
	if _, err := os.Stat(filepath.Join(e.generated(), prev)); err != nil {
		t.Fatal("the previous generation was deleted")
	}
	if !res.Data.(Data).SessionRestartRequired {
		t.Fatal("a layout change of a running session requires a session restart (Q21)")
	}
	// Order: validation on the private server, then the reset file, then the new conf.
	var kinds []string
	for _, c := range e.tmux.calls {
		for _, a := range c {
			if a == "start-server" || a == "source-file" {
				kinds = append(kinds, a)
			}
		}
	}
	if strings.Join(kinds, ",") != "start-server,source-file,source-file,source-file" {
		t.Fatalf("calls %v", kinds)
	}
	rec, _ := e.store().Records().Read("refresh-2")
	if rec.State != "succeeded" || rec.LastConfirmedStep != "reloaded" {
		t.Fatalf("%+v", rec)
	}
	seen := ""
	for _, eff := range rec.CompletedEffects {
		seen += eff.Action + ","
	}
	if seen != "render,select,reset,reload," {
		t.Fatalf("effects %s", seen)
	}
	// A third refresh keeps the previous and deletes older ones.
	res = e.refresh("refresh-3", e.layout("focus"))
	entries, _ := os.ReadDir(e.generated())
	n := 0
	for _, entry := range entries {
		if generationName.MatchString(entry.Name()) {
			n++
		}
	}
	if res.Outcome != contract.Succeeded || n != 2 {
		t.Fatalf("%v generations, %+v", n, res)
	}
}

func TestSessionNeedsNoRestartForLiveSettings(t *testing.T) {
	e := newEnv(t)
	e.refresh("refresh-1")
	e.tmux.running, e.tmux.sessions = true, []string{"demo"}
	e.writeDefinition(`{"name":"demo","image":"x","customizations":{"aibox":{"workspace":{"tmux":{"prefix":"C-a"}}}}}`)
	res := e.refresh("refresh-2")
	if res.Outcome != contract.Succeeded || res.Data.(Data).SessionRestartRequired {
		t.Fatalf("%+v", res)
	}
}

func TestInvalidCandidateFailsWithoutChange(t *testing.T) {
	e := newEnv(t)
	e.refresh("refresh-1")
	prev := e.current()
	e.tmux.running, e.tmux.sessions = true, []string{"demo"}
	e.tmux.failSource = func(path, _ string) string {
		if strings.Contains(path, ".staging-") {
			return "/x/tmux.conf:3: unknown command: nonsense"
		}
		return ""
	}
	res := e.refresh("refresh-2", e.layout("ai"))
	if res.Outcome != contract.Failed || res.Error.Code != "invalid_input" || !strings.Contains(res.Error.Message, "unknown command") {
		t.Fatalf("%+v", res)
	}
	if e.current() != prev {
		t.Fatal("the pointer moved")
	}
	entries, _ := os.ReadDir(e.generated())
	if len(entries) != 2 { // the previous generation and current
		t.Fatalf("%d entries", len(entries))
	}
	rec, _ := e.store().Records().Read("refresh-2")
	if rec.State != "failed" {
		t.Fatalf("%+v", rec)
	}
}

func TestFailedReloadRestoresThePreviousGeneration(t *testing.T) {
	e := newEnv(t)
	e.refresh("refresh-1")
	prev := e.current()
	e.tmux.running, e.tmux.sessions = true, []string{"demo"}
	fail := true
	e.tmux.failSource = func(path, content string) string {
		if fail && strings.HasSuffix(path, "steps.conf") && strings.HasPrefix(strings.TrimSpace(content), "source-file") && strings.Contains(content, "generated/current") {
			fail = false
			return "error loading the new generation"
		}
		return ""
	}
	res := e.refresh("refresh-2", e.layout("ai"))
	if res.Outcome != contract.Failed || res.Error.Code != "reload_failed" || !strings.Contains(res.Error.Message, "previous generation is active") {
		t.Fatalf("%+v", res)
	}
	if e.current() != prev {
		t.Fatalf("pointer %s, want %s", e.current(), prev)
	}
	rec, _ := e.store().Records().Read("refresh-2")
	if rec.State != "failed" || rec.LastConfirmedStep != "restored" || len(rec.UnknownEffects) != 0 {
		t.Fatalf("%+v", rec)
	}
}

func TestFailedRestoreIsPartial(t *testing.T) {
	e := newEnv(t)
	e.refresh("refresh-1")
	e.tmux.running, e.tmux.sessions = true, []string{"demo"}
	e.tmux.failSource = func(path, content string) string {
		if strings.HasSuffix(path, "steps.conf") && strings.Contains(content, "source-file") {
			return "error"
		}
		return ""
	}
	res := e.refresh("refresh-2", e.layout("ai"))
	if res.Outcome != contract.Partial || res.Error.Code != "reload_failed" || res.CompletedEffects == nil || len(*res.UnknownEffects) == 0 {
		t.Fatalf("%+v", res)
	}
	if err := res.ValidateEnvelope(); err != nil {
		t.Fatal(err)
	}
	rec, _ := e.store().Records().Read("refresh-2")
	if rec.State != "partial" {
		t.Fatalf("%+v", rec)
	}
	ins := e.svc.InspectOperation(context.Background(), e.resolved, InspectRequest{RequestID: "i-1", Initiator: "cli", ProjectRoot: e.project, OperationID: "refresh-2"}, noEvents{})
	if ins.Data.(OperationData).NextAction != "manual_recovery" || ins.Data.(OperationData).State != "partial" {
		t.Fatalf("%+v", ins)
	}
}

func TestFailedReloadWhereNoPreviousGenerationExists(t *testing.T) {
	e := newEnv(t)
	e.tmux.running, e.tmux.sessions = true, []string{"demo"}
	fail := true
	e.tmux.failSource = func(path, content string) string {
		if fail && strings.HasSuffix(path, "steps.conf") && strings.Contains(content, "generated/current") {
			fail = false
			return "boom"
		}
		return ""
	}
	res := e.refresh("refresh-1")
	if res.Outcome != contract.Failed || res.Error.Code != "reload_failed" {
		t.Fatalf("%+v", res)
	}
	if e.current() != "" {
		t.Fatal("the pointer should be removed when there was no previous generation")
	}
}

func TestCancelledContextLeavesRecordsOnly(t *testing.T) {
	e := newEnv(t)
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	res := e.svc.Refresh(ctx, e.resolved, Request{RequestID: "r-1", Initiator: "cli", ProjectRoot: e.project, Scope: "tmux"}, noEvents{})
	if res.Outcome != contract.Cancelled {
		t.Fatalf("%+v", res)
	}
}
