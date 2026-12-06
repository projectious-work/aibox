package lifecycle

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
)

const oiResults = "../../spec/operator-interface/v1/fixtures/results"
const oiScenarios = "../../spec/operator-interface/v1/fixtures/scenarios"

type logsCall struct {
	LogsCall struct {
		Stdout string `json:"stdout"`
		Stderr string `json:"stderr"`
		Exit   int    `json:"exit"`
	} `json:"logsCall"`
}

func logsFixture(t *testing.T, scenario string) (*svcFixture, string) {
	t.Helper()
	f := newSvc(t, "minimal")
	f.policy.Operations = append(f.policy.Operations, "read_logs")
	f.addContainer(cid("c1"), "running", f.homeMount())
	var sc logsCall
	raw, err := os.ReadFile(filepath.Join(oiScenarios, scenario))
	if err != nil {
		t.Fatal(err)
	}
	if err := json.Unmarshal(raw, &sc); err != nil {
		t.Fatal(err)
	}
	digest := f.digest()
	base := f.hook
	f.box.hook = func(a []string) (string, string, int, bool) {
		if len(a) > 2 && a[0] == "docker" && a[1] == "logs" {
			return sc.LogsCall.Stdout, sc.LogsCall.Stderr, sc.LogsCall.Exit, true
		}
		return base(a)
	}
	return f, digest
}

func (f *svcFixture) logs(mutate func(*Request)) *contract.Result {
	return f.run(contract.ReadLogs, func(r *Request) {
		r.ResourceID, r.LogTail = cid("c1"), 5
		if mutate != nil {
			mutate(r)
		}
	})
}

// normalizedLogs applies the normalization of the fixtures and keeps the
// message, which is normative for read_logs.
func (f *svcFixture) normalizedLogs(res *contract.Result) map[string]any {
	raw, _ := json.Marshal(res)
	text := strings.ReplaceAll(string(raw), f.root, "/ROOT")
	if res.InputDigest != "" {
		text = strings.ReplaceAll(text, res.InputDigest, "sha256:"+strings.Repeat("0", 64))
	}
	var m map[string]any
	_ = json.Unmarshal([]byte(text), &m)
	if data, ok := m["data"].(map[string]any); ok {
		data["observedAt"] = "2026-01-01T00:00:00Z"
	}
	delete(m, "requestId")
	return m
}

func goldenLogs(t *testing.T, name string) map[string]any {
	t.Helper()
	raw, err := os.ReadFile(filepath.Join(oiResults, name))
	if err != nil {
		t.Fatal(err)
	}
	var m map[string]any
	_ = json.Unmarshal(raw, &m)
	delete(m, "requestId")
	return m
}

func (f *svcFixture) matchesLogs(t *testing.T, res *contract.Result, name string) {
	t.Helper()
	got, want := f.normalizedLogs(res), goldenLogs(t, name)
	if !reflect.DeepEqual(got, want) {
		g, _ := json.MarshalIndent(got, "", " ")
		w, _ := json.MarshalIndent(want, "", " ")
		t.Fatalf("%s differs\n got %s\nwant %s", name, g, w)
	}
}

func TestReadLogsRuntimeGoldens(t *testing.T) {
	t.Run("r04 succeeded", func(t *testing.T) {
		f, _ := logsFixture(t, "oi-logs-runtime.json")
		res := f.logs(nil)
		f.matchesLogs(t, res, "r04-logs-runtime-succeeded.json")
		calls := f.box.callLines()
		if last := calls[len(calls)-1]; last != "docker logs --tail 6 --timestamps "+cid("c1") {
			t.Fatalf("argv %s", last)
		}
		// no lock, no record
		recs, _ := f.store.List()
		for _, r := range recs {
			if r.Operation == contract.ReadLogs {
				t.Fatal("a read left a record")
			}
		}
	})
	t.Run("r15 split canary", func(t *testing.T) {
		f, _ := logsFixture(t, "oi-logs-runtime-split.json")
		f.matchesLogs(t, f.logs(nil), "r15-logs-runtime-split-canary.json")
	})
	t.Run("r05 not authorized", func(t *testing.T) {
		f, _ := logsFixture(t, "oi-logs-runtime.json")
		f.policy.Operations = f.policy.Operations[:len(f.policy.Operations)-1]
		f.matchesLogs(t, f.logs(nil), "r05-logs-runtime-not-authorized.json")
	})
	t.Run("r06 input changed", func(t *testing.T) {
		f, _ := logsFixture(t, "oi-logs-runtime.json")
		f.matchesLogs(t, f.logs(func(r *Request) { r.ExpectedInputDigest = "sha256:" + strings.Repeat("1", 64) }), "r06-logs-runtime-input-changed.json")
	})
	t.Run("r07 identity changed", func(t *testing.T) {
		f, _ := logsFixture(t, "oi-logs-runtime.json")
		f.matchesLogs(t, f.logs(func(r *Request) { r.ResourceID = cid("d2") }), "r07-logs-runtime-identity-changed.json")
	})
	t.Run("r12 child failed", func(t *testing.T) {
		f, _ := logsFixture(t, "oi-logs-runtime.json")
		f.box.hook = func(a []string) (string, string, int, bool) {
			if len(a) > 2 && a[1] == "logs" {
				return "", "boom", 1, true
			}
			return f.hook(a)
		}
		f.matchesLogs(t, f.logs(nil), "r12-logs-child-failed.json")
	})
	t.Run("r14 no resource id", func(t *testing.T) {
		f, _ := logsFixture(t, "oi-logs-runtime.json")
		f.matchesLogs(t, f.logs(func(r *Request) { r.ResourceID = "" }), "r14-logs-runtime-no-resource-id.json")
	})
	t.Run("r08 cancelled and r09 timed out", func(t *testing.T) {
		for name, tc := range map[string]struct {
			golden string
			ctx    func() (context.Context, context.CancelFunc)
		}{
			"cancel": {"r08-logs-cancelled.json", func() (context.Context, context.CancelFunc) {
				c, cancel := context.WithCancel(context.Background())
				return c, cancel
			}},
			"timeout": {"r09-logs-timed-out.json", func() (context.Context, context.CancelFunc) {
				return context.WithTimeout(context.Background(), 30*time.Millisecond)
			}},
		} {
			f, _ := logsFixture(t, "oi-logs-runtime.json")
			ctx, cancel := tc.ctx()
			base := f.box.hook
			f.box.hook = func(a []string) (string, string, int, bool) {
				if len(a) > 2 && a[1] == "logs" {
					if name == "cancel" {
						cancel()
					} else {
						<-ctx.Done()
					}
					return "", "", 0, true
				}
				return base(a)
			}
			res := f.svc.Execute(ctx, f.req(contract.ReadLogs, func(r *Request) { r.ResourceID, r.LogTail = cid("c1"), 5 }))
			cancel()
			f.matchesLogs(t, res, tc.golden)
		}
	})
}

func TestRuntimeLogOrderAndTruncation(t *testing.T) {
	obs := time.Date(2026, 1, 1, 0, 0, 9, 0, time.UTC)
	out := CallResult{
		Stdout: "2026-01-01T00:00:02Z b\nno stamp\n2026-01-01T00:00:01Z a\n",
		Stderr: "2026-01-01T00:00:02Z e\n",
	}
	data := buildRuntimeLogs(nil, out, cid("c1"), 3, obs)
	var texts []string
	for _, e := range data.Entries {
		texts = append(texts, e.Stream+":"+e.Text)
	}
	// a (t1), then t2: stdout b, stdout "no stamp" (previous line's time), stderr e; tail 3 keeps the last three
	if !reflect.DeepEqual(texts, []string{"stdout:b", "stdout:no stamp", "stderr:e"}) || !data.Truncated || data.TruncatedBy[0] != "lines" {
		t.Fatalf("%v %+v", texts, data)
	}
	out = CallResult{Stdout: "partial\n2026-01-01T00:00:02Z whole\n", Truncated: true}
	data = buildRuntimeLogs(nil, out, cid("c1"), 5, obs)
	if len(data.Entries) != 1 || data.Entries[0].Text != "whole" || !reflect.DeepEqual(data.TruncatedBy, []string{"child_tail"}) {
		t.Fatalf("%+v", data)
	}
}
