package lifecycle

import (
	"context"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/operation"
)

type sink bool

func (s sink) FileSinkOpen() bool { return bool(s) }

func TestCheckRecordSink(t *testing.T) {
	cases := []struct {
		required bool
		sink     FileSink
		refused  bool
	}{
		{true, sink(true), false}, {true, sink(false), true}, {true, nil, true}, {false, sink(false), false}, {false, nil, false},
	}
	for i, c := range cases {
		err := CheckRecordSink(c.required, c.sink)
		code, _, _, _, _ := RefusalFor(err)
		if c.refused != (code == CodeRecordUnavailable) || (!c.refused && err != nil) {
			t.Errorf("case %d: %v", i, err)
		}
	}
}

type mutationFixture struct {
	root, config string
	store        *operation.OperationRecordStore
	lockd        string
	box          *fakeBox
	rt           *Runtime
	before       *Discovery
	key          operation.LockKey
	digest       string
}

func newMutationFixture(t *testing.T) *mutationFixture {
	t.Helper()
	lockd := filepath.Join(t.TempDir(), "locks")
	if err := os.Mkdir(lockd, 0o700); err != nil {
		t.Fatal(err)
	}
	root, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	config := filepath.Join(root, ".devcontainer", "devcontainer.json")
	if err := os.MkdirAll(filepath.Dir(config), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(config, []byte("{}"), 0o644); err != nil {
		t.Fatal(err)
	}
	box := newFakeBox()
	f := &mutationFixture{root: root, config: config, store: openStore(t), lockd: lockd, box: box, digest: digestA,
		key: operation.LockKey{ProjectRoot: root, ConfigPath: config, Endpoint: EndpointFingerprint(fakeEngine)}}
	f.rt = newTestRuntime(box, root, config)
	f.addContainer("1", "running")
	before, err := f.rt.Discover(context.Background(), f.spec())
	if err != nil {
		t.Fatal(err)
	}
	f.before = before
	return f
}

func (m *mutationFixture) spec() EnvSpec { return EnvSpec{Root: m.root, ConfigPath: m.config} }

func (m *mutationFixture) addContainer(c, status string) {
	m.box.add(&fakeContainer{ID: hexID(c), Status: status, Labels: map[string]string{LabelLocalFolder: m.root, LabelConfigFile: m.config}, Created: time.Date(2030, 1, 1, 0, 0, 0, 0, time.UTC)})
}

func (m *mutationFixture) params(id string) MutationParams {
	h := header(id, contract.StopEnvironment)
	h.ProjectRoot, h.ConfigPath = m.root, m.config
	return MutationParams{
		Store: m.store, LockDir: m.lockd, LockKey: m.key, Header: h,
		Runtime: m.rt, Spec: m.spec(), Before: m.before, RuntimeContext: "fake",
		RecomputeDigest: func(context.Context) (string, error) { return m.digest, nil },
	}
}

func TestBeginMutationOrder(t *testing.T) {
	f := newMutationFixture(t)
	f.box.reset()
	m, err := BeginMutation(context.Background(), f.params("lc-m1"))
	if err != nil {
		t.Fatal(err)
	}
	defer m.Release()
	rec, _ := f.store.Read("lc-m1")
	if rec.State != "authorized" || rec.LastConfirmedStep != StepRevalidated || rec.GrantID != "cli-lc-m1" || rec.PolicyDigest != digestA {
		t.Fatalf("%+v", rec)
	}
	if m.Discovery.Primary() == nil || len(m.Reconciled) != 0 {
		t.Fatalf("%+v", m)
	}
	// a second operation for the same environment is busy, with the evidence of the first
	p := f.params("lc-m2")
	_, err = BeginMutation(context.Background(), p)
	code, outcome, _, evidence, _ := RefusalFor(err)
	if code != CodeBusy || outcome != contract.Refused || len(evidence) != 1 || evidence[0] != "operation-record:lc-m1" {
		t.Fatalf("busy: %v %v", err, evidence)
	}
	if _, readErr := f.store.Read("lc-m2"); readErr == nil {
		t.Fatal("a busy request left a record")
	}
	// another environment runs at the same time
	p = f.params("lc-m3")
	alt := filepath.Join(f.root, ".devcontainer.json")
	if err := os.WriteFile(alt, []byte("{}"), 0o644); err != nil {
		t.Fatal(err)
	}
	p.LockKey.ConfigPath, p.Header.ConfigPath = alt, alt
	other, err := BeginMutation(context.Background(), p)
	if err != nil {
		t.Fatalf("different environment: %v", err)
	}
	other.Release()
}

func TestBeginMutationWaitTimesOutAsBusy(t *testing.T) {
	f := newMutationFixture(t)
	m, err := BeginMutation(context.Background(), f.params("lc-w1"))
	if err != nil {
		t.Fatal(err)
	}
	defer m.Release()
	p := f.params("lc-w2")
	p.Wait = 50 * time.Millisecond
	start := time.Now()
	_, err = BeginMutation(context.Background(), p)
	if code, _, _, _, _ := RefusalFor(err); code != CodeBusy || time.Since(start) < 40*time.Millisecond {
		t.Fatalf("%v after %v", err, time.Since(start))
	}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if _, err = BeginMutation(ctx, f.params("lc-w3")); err != context.Canceled {
		t.Fatalf("cancelled: %v", err)
	}
}

func TestBeginMutationRevalidationRefusals(t *testing.T) {
	f := newMutationFixture(t)
	f.digest = digestB
	m, err := BeginMutation(context.Background(), f.params("lc-i1"))
	if code, _, _, _, _ := RefusalFor(err); code != CodeInputChanged || m == nil {
		t.Fatalf("input: %v %v", err, m)
	}
	// the record is authorized and the caller finishes it as refused
	if rec, _ := f.store.Read("lc-i1"); rec.State != "authorized" {
		t.Fatalf("%+v", rec)
	}
	if err := m.Journal.Finish(resultFor("lc-i1", contract.StopEnvironment, contract.Refused)); err != nil {
		t.Fatal(err)
	}
	m.Release()
	if rec, _ := f.store.Read("lc-i1"); rec.State != "refused" || rec.Result == nil {
		t.Fatalf("%+v", rec)
	}

	// the container was recreated between the discovery and the lock
	f.digest = digestA
	delete(f.box.containers, hexID("1"))
	f.addContainer("2", "running")
	m, err = BeginMutation(context.Background(), f.params("lc-i2"))
	if code, _, _, _, _ := RefusalFor(err); code != CodeIdentityChanged || m == nil {
		t.Fatalf("identity: %v", err)
	}
	m.Release()
}

func TestBeginMutationReconcilesFirst(t *testing.T) {
	f := newMutationFixture(t)
	cid := hexID("1")
	staleRecordAt(t, f.store, f.root, f.config, "lc-old", contract.StopEnvironment, "executing",
		[]operation.Resource{{Kind: "container", ID: cid, Role: "primary", State: "running", Owned: true}}, nil,
		[]contract.Effect{effect("container:"+cid, "stop", "unknown")})
	m, err := BeginMutation(context.Background(), f.params("lc-new"))
	if err != nil {
		t.Fatal(err)
	}
	defer m.Release()
	if len(m.Reconciled) != 1 || m.Reconciled[0].OperationID != "lc-old" {
		t.Fatalf("%+v", m.Reconciled)
	}
	if old, _ := f.store.Read("lc-old"); old.State != "partial" {
		t.Fatalf("%+v", old)
	}
	if rec, _ := f.store.Read("lc-new"); rec.State != "authorized" {
		t.Fatalf("%+v", rec)
	}

	// an unresolvable record: recovery_required, and the new record is refusable
	g := newMutationFixture(t)
	staleRecordAt(t, g.store, g.root, g.config, "lc-bad", contract.StopEnvironment, "executing",
		[]operation.Resource{}, nil, []contract.Effect{effect("container:unresolved", "up", "unknown")})
	g.addContainer("2", "running")
	n, err := BeginMutation(context.Background(), g.params("lc-new2"))
	if code, _, _, _, _ := RefusalFor(err); code != CodeRecoveryRequired || n == nil {
		t.Fatalf("%v", err)
	}
	n.Release()
}
