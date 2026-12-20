package mcpserver

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"

	"github.com/modelcontextprotocol/go-sdk/jsonrpc"
	"github.com/modelcontextprotocol/go-sdk/mcp"
	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/settings"
	"github.com/projectious-work/aibox/internal/terminal/refresh"
	"github.com/projectious-work/aibox/internal/usecase"
)

// portStub answers with fixtures of terminal-workspace@v3 and records the requests.
type portStub struct {
	refreshed []refresh.Request
	inspected []refresh.InspectRequest
}

func twResult(name, requestID string) contract.Result {
	raw, err := os.ReadFile("../../docs/specs/terminal-workspace/v3/fixtures/results/" + name)
	if err != nil {
		panic(err)
	}
	var r contract.Result
	if err := json.Unmarshal(raw, &r); err != nil {
		panic(err)
	}
	r.RequestID, r.Actors.Initiator = requestID, "mcp"
	return r
}

func (p *portStub) Refresh(_ context.Context, _ *settings.Resolved, r refresh.Request, _ usecase.Events) contract.Result {
	p.refreshed = append(p.refreshed, r)
	if r.ExpectedInputDigest == "sha256:"+strings.Repeat("f", 64) {
		return twResult("refresh-input-changed.json", r.RequestID)
	}
	return twResult("refresh-succeeded.json", r.RequestID)
}

func (p *portStub) InspectOperation(_ context.Context, _ *settings.Resolved, r refresh.InspectRequest, _ usecase.Events) contract.Result {
	p.inspected = append(p.inspected, r)
	return twResult("inspect-operation-succeeded.json", r.RequestID)
}

func localSession(t *testing.T, port refresh.Port) *mcp.ClientSession {
	t.Helper()
	return sessionFor(t, Dependencies{Version: "v1.0.0-dev", Context: ContextLocal, Settings: settingsLoaded(t), Refresh: port})
}

func settingsLoaded(t *testing.T) *settings.Loaded {
	t.Helper()
	home := t.TempDir()
	return settings.Load(settings.OSFileSystem{}, settings.Request{Mode: settings.ModeMCP, GOOS: "linux", Environ: []string{"HOME=" + home}, WorkDir: home})
}

func callTool(t *testing.T, s *mcp.ClientSession, name string, args map[string]any) (*mcp.CallToolResult, error) {
	t.Helper()
	return s.CallTool(t.Context(), &mcp.CallToolParams{Name: name, Arguments: args})
}

func TestRefreshWorkspaceCallsThePortAndReturnsItsResult(t *testing.T) {
	port := &portStub{}
	session := localSession(t, port)
	root := t.TempDir()
	digest := "sha256:" + strings.Repeat("a", 64)
	res, err := callTool(t, session, "refresh_workspace", map[string]any{"requestId": "r1", "projectRoot": root, "scope": "tmux", "expectedInputDigest": digest, "layout": "ai"})
	if err != nil || res.IsError {
		t.Fatalf("%v %+v", err, res)
	}
	want := refresh.Request{RequestID: "r1", Initiator: "mcp", ProjectRoot: root, Scope: "tmux", Layout: "ai", ExpectedInputDigest: digest}
	if len(port.refreshed) != 1 || port.refreshed[0] != want {
		t.Fatalf("%+v", port.refreshed)
	}
	var env map[string]any
	_ = json.Unmarshal([]byte(res.Content[0].(*mcp.TextContent).Text), &env)
	if env["operation"] != "refresh_workspace" || env["outcome"] != "succeeded" {
		t.Fatalf("%v", env)
	}
	res, err = callTool(t, session, "refresh_workspace", map[string]any{"requestId": "r2", "projectRoot": root, "scope": "tmux", "expectedInputDigest": "sha256:" + strings.Repeat("f", 64)})
	if err != nil || !res.IsError {
		t.Fatalf("a refused refresh must be isError: %v %+v", err, res)
	}
}

func TestRefreshWorkspaceInputIsClosedAndHasNoThemeScope(t *testing.T) {
	port := &portStub{}
	session := localSession(t, port)
	root := t.TempDir()
	digest := "sha256:" + strings.Repeat("a", 64)
	base := func() map[string]any {
		return map[string]any{"requestId": "r1", "projectRoot": root, "scope": "tmux", "expectedInputDigest": digest}
	}
	for name, mutate := range map[string]func(map[string]any){
		"theme scope": func(m map[string]any) { m["scope"] = "theme" },
		"mode":        func(m map[string]any) { m["mode"] = "dry" },
		"no digest":   func(m map[string]any) { delete(m, "expectedInputDigest") },
		"bad layout":  func(m map[string]any) { m["layout"] = "../x" },
		"policy":      func(m map[string]any) { m["policy"] = "/p" },
	} {
		args := base()
		mutate(args)
		_, err := callTool(t, session, "refresh_workspace", args)
		var rpc *jsonrpc.Error
		if !errors.As(err, &rpc) || rpc.Code != -32602 {
			t.Errorf("%s: err %v", name, err)
		}
	}
	if len(port.refreshed) != 0 {
		t.Fatal("a rejected input reached the port")
	}
}

func TestLocalInspectOperationCallsThePort(t *testing.T) {
	port := &portStub{}
	session := localSession(t, port)
	root := t.TempDir()
	res, err := callTool(t, session, "inspect_operation", map[string]any{"requestId": "r1", "projectRoot": root, "operationId": "op-1"})
	if err != nil || res.IsError {
		t.Fatalf("%v %+v", err, res)
	}
	if len(port.inspected) != 1 || port.inspected[0].OperationID != "op-1" || port.inspected[0].ProjectRoot != root {
		t.Fatalf("%+v", port.inspected)
	}
	if _, err := callTool(t, session, "inspect_operation", map[string]any{"requestId": "r1", "projectRoot": root, "operationId": "op-1", "policy": "x"}); err == nil {
		t.Fatal("an unknown member must be rejected")
	}
}

func TestReadLogsLocalOffersSessionAndNotRuntime(t *testing.T) {
	session := localSession(t, nil)
	root := t.TempDir()
	args := map[string]any{"requestId": "r1", "projectRoot": root, "source": "session", "tailLines": 5}
	res, err := callTool(t, session, "read_logs", args)
	if err != nil {
		t.Fatal(err)
	}
	var env struct {
		Error struct{ Code string } `json:"error"`
	}
	_ = json.Unmarshal([]byte(res.Content[0].(*mcp.TextContent).Text), &env)
	if env.Error.Code != "source_unavailable" || !res.IsError {
		t.Fatalf("an absent session.log is source_unavailable: %s", res.Content[0].(*mcp.TextContent).Text)
	}
	args["source"] = "runtime"
	if _, err := callTool(t, session, "read_logs", args); err == nil {
		t.Fatal("source runtime must be rejected by the closed schema in the context local")
	}
}

func TestRefreshWorkspaceIsRegisteredInTheLocalContextOnly(t *testing.T) {
	for _, name := range []string{ContextKnowledge, ContextOperator} {
		session := contextSession(t, name)
		listed, err := session.ListTools(t.Context(), nil)
		if err != nil {
			t.Fatal(err)
		}
		for _, tool := range listed.Tools {
			if tool.Name == "refresh_workspace" {
				t.Errorf("refresh_workspace is registered in the context %s", name)
			}
		}
	}
}

// TestReadLogsSessionMatchesR17 is the MCP side of the parity case p37.
func TestReadLogsSessionMatchesR17(t *testing.T) {
	home := t.TempDir()
	raw, err := os.ReadFile("../../docs/specs/terminal-workspace/v3/fixtures/scenarios/session-log.json")
	if err != nil {
		t.Fatal(err)
	}
	var scenario struct {
		Lines []string `json:"lines"`
	}
	_ = json.Unmarshal(raw, &scenario)
	logDir := filepath.Join(home, ".local", "state", "aibox", "logs")
	if err := os.MkdirAll(logDir, 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(logDir, "session.log"), []byte(strings.Join(scenario.Lines, "\n")+"\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	loaded := settings.Load(settings.OSFileSystem{}, settings.Request{Mode: settings.ModeMCP, GOOS: "linux", Environ: []string{"HOME=" + home}, WorkDir: home})
	paths, err := settings.NewPaths(map[string]string{"HOME": home})
	if err != nil {
		t.Fatal(err)
	}
	deps := Dependencies{Version: "v1.0.0-dev", Context: ContextLocal, Settings: loaded, Logs: usecase.Logs{Paths: paths}}
	session := sessionFor(t, deps)
	root := t.TempDir()
	res, err := callTool(t, session, "read_logs", map[string]any{"requestId": "logs-1", "projectRoot": root, "source": "session", "tailLines": 5})
	if err != nil || res.IsError {
		t.Fatalf("%v %+v", err, res)
	}
	var got map[string]any
	_ = json.Unmarshal([]byte(res.Content[0].(*mcp.TextContent).Text), &got)
	rawWant, _ := os.ReadFile(filepath.Join(oiFixtures, "results", "r17-logs-session-succeeded.json"))
	var want map[string]any
	_ = json.Unmarshal(rawWant, &want)
	normalize := func(m map[string]any) {
		m["inputDigest"] = ""
		m["target"].(map[string]any)["workspaceRoot"] = ""
		m["data"].(map[string]any)["observedAt"] = ""
		m["actors"].(map[string]any)["initiator"] = ""
	}
	normalize(got)
	normalize(want)
	if !reflect.DeepEqual(got, want) {
		g, _ := json.MarshalIndent(got, "", " ")
		w, _ := json.MarshalIndent(want, "", " ")
		t.Fatalf("got %s\nwant %s", g, w)
	}
}
