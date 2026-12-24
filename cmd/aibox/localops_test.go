package main

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/settings"
	"github.com/projectious-work/aibox/internal/terminal/refresh"
	"github.com/projectious-work/aibox/internal/usecase"
)

// recordingPort is a refresh.Port that records its requests and answers with a fixed result.
type recordingPort struct {
	refreshed []refresh.Request
	inspected []refresh.InspectRequest
}

func (p *recordingPort) Refresh(_ context.Context, _ *settings.Resolved, r refresh.Request, _ usecase.Events) contract.Result {
	p.refreshed = append(p.refreshed, r)
	return fixtureResult("refresh-succeeded.json", r.RequestID, r.Initiator)
}

func (p *recordingPort) InspectOperation(_ context.Context, _ *settings.Resolved, r refresh.InspectRequest, _ usecase.Events) contract.Result {
	p.inspected = append(p.inspected, r)
	return fixtureResult("inspect-operation-succeeded.json", r.RequestID, r.Initiator)
}

func TestRefreshMapsTheFlagsToTheRequest(t *testing.T) {
	h := newHarness(t)
	port := &recordingPort{}
	h.refresh = port
	digest := "sha256:" + strings.Repeat("a", 64)
	if code := h.run("refresh", "--project", h.project, "--request-id", "req-9", "--layout", "ai", "--expected-input-digest", digest, "--format", "json"); code != 0 {
		t.Fatalf("exit %d: %s %s", code, h.stdout.String(), h.stderr.String())
	}
	root, _ := filepath.EvalSymlinks(h.project)
	want := refresh.Request{RequestID: "req-9", Initiator: "cli", ProjectRoot: root, Scope: "tmux", Layout: "ai", ExpectedInputDigest: digest}
	if len(port.refreshed) != 1 || !reflect.DeepEqual(port.refreshed[0], want) {
		t.Fatalf("requests %+v, want %+v", port.refreshed, want)
	}
	if code := h.run("refresh", "--scope", "all", "--config", ".devcontainer/devcontainer.json", "--project", h.project, "--format", "json"); code != 0 {
		t.Fatalf("exit %d", code)
	}
	if got := port.refreshed[1]; got.Scope != "all" || got.ConfigPath != filepath.Join(root, ".devcontainer/devcontainer.json") || got.ExpectedInputDigest != "" {
		t.Fatalf("second request %+v", got)
	}
}

func TestRefreshRefusesBadFlagsBeforeAnyCall(t *testing.T) {
	for _, argv := range [][]string{
		{"refresh", "--scope", "theme"}, {"refresh", "--scope", "all", "--scope", "tmux"}, {"refresh", "--mode", "x"},
		{"refresh", "--layout", "../x"}, {"refresh", "--expected-input-digest", "sha256:zz"}, {"refresh", "tmux"},
		{"refresh", "--resource-id", "x"}, {"refresh", "--policy", "/p"},
	} {
		h := newHarness(t)
		port := &recordingPort{}
		h.refresh = port
		if code := h.run(argv...); code != 2 || h.stdout.Len() != 0 || len(port.refreshed) != 0 {
			t.Errorf("%v: exit %d stdout %q calls %d", argv, code, h.stdout.String(), len(port.refreshed))
		}
	}
}

func TestOperationStatusLocalUsesThePortAndTakesNoPolicy(t *testing.T) {
	h := newHarness(t)
	port := &recordingPort{}
	h.refresh = port
	if code := h.run("operation", "status", "op-1", "--context", "local", "--project", h.project, "--request-id", "r-1", "--format", "json"); code != 0 {
		t.Fatalf("exit %d %s", code, h.stderr.String())
	}
	if len(port.inspected) != 1 || port.inspected[0].OperationID != "op-1" || port.inspected[0].RequestID != "r-1" {
		t.Fatalf("%+v", port.inspected)
	}
	if code := h.run("operation", "status", "op-1", "--context", "local", "--policy", "/abs/policy.json"); code != 2 || h.stdout.Len() != 0 {
		t.Fatalf("policy with local: exit %d stdout %q", code, h.stdout.String())
	}
}

func TestLogsSessionLocalMatchesR17(t *testing.T) {
	h := newHarness(t)
	var scenario struct {
		Lines []string `json:"lines"`
	}
	raw, err := os.ReadFile("../../docs/specs/terminal-workspace/v3/fixtures/scenarios/session-log.json")
	if err != nil {
		t.Fatal(err)
	}
	_ = json.Unmarshal(raw, &scenario)
	h.write(filepath.Join(h.home, ".local", "state", "aibox", "logs", "session.log"), strings.Join(scenario.Lines, "\n")+"\n")
	if code := h.run("logs", "--context", "local", "--source", "session", "--tail", "5", "--project", h.project, "--format", "json", "--request-id", "logs-1"); code != 0 {
		t.Fatalf("exit %d %s %s", code, h.stdout.String(), h.stderr.String())
	}
	got := h.result()
	want := readJSONFile(t, "../../docs/specs/operator-interface/v6/fixtures/results/r17-logs-session-succeeded.json")
	normalize := func(m map[string]any) {
		m["inputDigest"] = ""
		m["target"].(map[string]any)["workspaceRoot"] = ""
		m["data"].(map[string]any)["observedAt"] = ""
	}
	normalize(got)
	normalize(want)
	if !reflect.DeepEqual(got, want) {
		g, _ := json.MarshalIndent(got, "", " ")
		w, _ := json.MarshalIndent(want, "", " ")
		t.Fatalf("got %s\nwant %s", g, w)
	}
}

func TestLogsSessionOperatorMatchesR16(t *testing.T) {
	h := newHarness(t)
	code := h.run("logs", "--context", "operator", "--source", "session", "--tail", "5", "--project", h.project, "--policy", "/abs/p.json", "--format", "json", "--request-id", "oi-r16")
	if code != 2 {
		t.Fatalf("exit %d", code)
	}
	got, want := h.result(), readJSONFile(t, "../../docs/specs/operator-interface/v6/fixtures/results/r16-logs-operator-session.json")
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("got %v\nwant %v", got, want)
	}
}

func TestLogsRuntimeInLocalMatchesR10(t *testing.T) {
	h := newHarness(t)
	code := h.run("logs", "--context", "local", "--source", "runtime", "--resource-id", strings.Repeat("c", 64), "--project", h.project, "--format", "json", "--request-id", "oi-r10")
	got := h.result()
	want := readJSONFile(t, "../../docs/specs/operator-interface/v6/fixtures/results/r10-logs-invalid-input-wrong-context.json")
	delete(got, "requestId")
	delete(want, "requestId")
	if code != 2 || !reflect.DeepEqual(got, want) {
		t.Fatalf("exit %d got %v\nwant %v", code, got, want)
	}
}

func TestLogsSessionAbsentIsSourceUnavailable(t *testing.T) {
	h := newHarness(t)
	if code := h.run("logs", "--source", "session", "--project", h.project, "--format", "json"); code != 4 {
		t.Fatalf("exit %d", code)
	}
	if got := h.result()["error"].(map[string]any)["code"]; got != "source_unavailable" {
		t.Fatalf("code %v", got)
	}
}

func TestInspectAcceptsRequestID(t *testing.T) {
	h := newHarness(t)
	if code := h.run("inspect", "--project", h.project, "--request-id", "p01-id", "--format", "json"); code != 0 {
		t.Fatalf("exit %d %s", code, h.stderr.String())
	}
	if h.result()["requestId"] != "p01-id" {
		t.Fatalf("request ID %v", h.result()["requestId"])
	}
}

func readJSONFile(t *testing.T, path string) map[string]any {
	t.Helper()
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	var m map[string]any
	if err := json.Unmarshal(raw, &m); err != nil {
		t.Fatal(err)
	}
	return m
}

// fixtureResult is a result of terminal-workspace@v3 fixtures/results with the identity of the call.
func fixtureResult(name, requestID, initiator string) contract.Result {
	raw, err := os.ReadFile("../../docs/specs/terminal-workspace/v3/fixtures/results/" + name)
	if err != nil {
		panic(err)
	}
	var result contract.Result
	if err := json.Unmarshal(raw, &result); err != nil {
		panic(err)
	}
	result.RequestID, result.Actors.Initiator = requestID, initiator
	return result
}
