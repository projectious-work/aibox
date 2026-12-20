package mcpserver

import (
	"encoding/json"
	"os"
	"path/filepath"
	"runtime"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/modelcontextprotocol/go-sdk/mcp"
	"github.com/projectious-work/aibox/internal/lifecycle"
	"github.com/projectious-work/aibox/internal/logging"
	"github.com/projectious-work/aibox/internal/operation"
	"github.com/projectious-work/aibox/internal/redact"
)

func operatorSession(t *testing.T, operator *Operator) *mcp.ClientSession {
	t.Helper()
	return sessionFor(t, Dependencies{Version: "test", Operator: operator})
}

func sessionFor(t *testing.T, deps Dependencies) *mcp.ClientSession {
	t.Helper()
	environ := []string{"HOME=/h", "PATH=/usr/bin:/bin"}
	logger := logging.Start(logging.Config{Level: "off", Format: logging.JSONL, Stderr: &discard{}, Redactor: redact.New(environ, "/h"),
		Now: time.Now, Limits: logging.DefaultLimits})
	deps.Logger = logger
	server := New(deps)
	serverTransport, clientTransport := mcp.NewInMemoryTransports()
	serverSession, err := server.Connect(t.Context(), serverTransport, nil)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = serverSession.Close() })
	session, err := mcp.NewClient(&mcp.Implementation{Name: "test", Version: "1"}, nil).Connect(t.Context(), clientTransport, nil)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = session.Close() })
	return session
}

type discard struct{}

func (*discard) Write(p []byte) (int, error) { return len(p), nil }

type contractTool struct {
	Name        string `json:"name"`
	ReadOnly    bool   `json:"readOnly"`
	Destructive bool   `json:"destructive"`
	Idempotent  bool   `json:"idempotent"`
	ClosedWorld bool   `json:"closedWorld"`
	Input       struct {
		Required []string `json:"required"`
		Optional []string `json:"optional"`
	} `json:"input"`
}

func contractTools(t *testing.T) (names []string, tools []contractTool) {
	t.Helper()
	_, file, _, _ := runtime.Caller(0)
	contents, err := os.ReadFile(filepath.Join(filepath.Dir(file), "..", "..", "docs", "specs", "environment-lifecycle", "v1", "interfaces.json"))
	if err != nil {
		t.Fatal(err)
	}
	var document struct {
		MCP struct {
			Contexts struct {
				Operator []string `json:"operator"`
			} `json:"contexts"`
			Tools []contractTool `json:"tools"`
		} `json:"mcp"`
	}
	if err := json.Unmarshal(contents, &document); err != nil {
		t.Fatal(err)
	}
	return document.MCP.Contexts.Operator, document.MCP.Tools
}

func TestOperatorToolListMatchesTheContract(t *testing.T) {
	names, tools := contractTools(t)
	session := operatorSession(t, &Operator{})
	listed, err := session.ListTools(t.Context(), nil)
	if err != nil {
		t.Fatal(err)
	}
	var got []string
	byName := map[string]*mcp.Tool{}
	for _, tool := range listed.Tools {
		got = append(got, tool.Name)
		byName[tool.Name] = tool
	}
	// the lifecycle tools of environment-lifecycle@v2 are all there; the
	// context adds get_guide, get_template and read_logs (registry golden)
	for _, n := range names {
		if !slices.Contains(got, n) {
			t.Fatalf("tools %v lack %s", got, n)
		}
	}
	for _, want := range tools {
		tool := byName[want.Name]
		if tool == nil {
			t.Fatalf("%s is not registered", want.Name)
		}
		a := tool.Annotations
		if a == nil || a.ReadOnlyHint != want.ReadOnly || a.IdempotentHint != want.Idempotent || a.OpenWorldHint == nil || *a.OpenWorldHint == want.ClosedWorld {
			t.Fatalf("%s annotations %+v", want.Name, a)
		}
		if !want.ReadOnly && (a.DestructiveHint == nil || *a.DestructiveHint != want.Destructive) {
			t.Fatalf("%s destructiveHint %v", want.Name, a.DestructiveHint)
		}
		var schema struct {
			Type                 string                     `json:"type"`
			AdditionalProperties *bool                      `json:"additionalProperties"`
			Properties           map[string]json.RawMessage `json:"properties"`
			Required             []string                   `json:"required"`
		}
		encoded, _ := json.Marshal(tool.InputSchema)
		if err := json.Unmarshal(encoded, &schema); err != nil {
			t.Fatal(err)
		}
		members := append(slices.Clone(want.Input.Required), want.Input.Optional...)
		var have []string
		for name := range schema.Properties {
			have = append(have, name)
		}
		if schema.Type != "object" || schema.AdditionalProperties == nil || *schema.AdditionalProperties || !sameSet(have, members) ||
			!sameSet(schema.Required, want.Input.Required) {
			t.Fatalf("%s schema %s", want.Name, encoded)
		}
	}
	for _, forbidden := range []string{"approve", "grant", "exec", "shell", "prune", "inspect_workspace"} {
		if byName[forbidden] != nil {
			t.Fatalf("operator context registers %s", forbidden)
		}
	}
}

func sameSet(a, b []string) bool {
	a, b = slices.Clone(a), slices.Clone(b)
	slices.Sort(a)
	slices.Sort(b)
	return slices.Equal(a, b)
}

func TestLocalContextTools(t *testing.T) {
	session := operatorSession(t, nil)
	listed, err := session.ListTools(t.Context(), nil)
	var got []string
	for _, tool := range listed.Tools {
		got = append(got, tool.Name)
	}
	if err != nil || !slices.Equal(got, []string{"check_workspace", "get_guide", "get_template", "inspect_operation", "inspect_workspace", "read_logs", "refresh_workspace"}) {
		t.Fatalf("%v %v", err, got)
	}
}

func TestOperatorInputsAreClosedAndChecked(t *testing.T) {
	session := operatorSession(t, &Operator{})
	digest := "sha256:" + string(make([]byte, 0)) + "0000000000000000000000000000000000000000000000000000000000000000"
	base := func() map[string]any {
		return map[string]any{"requestId": "r1", "projectRoot": "/p", "expectedInputDigest": digest, "runtimeContext": "fake",
			"resourceId": "abc", "acknowledgeDisruption": true}
	}
	with := func(key string, value any) map[string]any {
		m := base()
		m[key] = value
		return m
	}
	without := func(key string) map[string]any {
		m := base()
		delete(m, key)
		return m
	}
	invalid := map[string]map[string]any{
		"remove_environment: unknown member":     with("actor", "root"),
		"remove_environment: grant member":       with("grantId", "g"),
		"remove_environment: no acknowledgement": without("acknowledgeDisruption"),
		"remove_environment: acknowledge false":  with("acknowledgeDisruption", false),
		"remove_environment: purge alone":        with("purgeHome", true),
		"remove_environment: volume alone":       with("homeVolume", "aibox-home-"+"0000000000000000000000000000000000000000000000000000"),
		"remove_environment: relative root":      with("projectRoot", "p"),
		"remove_environment: bad digest":         with("expectedInputDigest", "sha256:abc"),
		"remove_environment: no resource":        without("resourceId"),
		"remove_environment: noCache":            with("noCache", true),
	}
	for name, arguments := range invalid {
		tool := name[:len("remove_environment")]
		response, err := session.CallTool(t.Context(), &mcp.CallToolParams{Name: tool, Arguments: arguments})
		if err == nil && (response == nil || !response.IsError) {
			t.Fatalf("%s was accepted", name)
		}
	}
	for _, tool := range []string{"build_environment", "start_environment", "stop_environment", "rebuild_environment", "inspect_environment", "inspect_operation"} {
		arguments := base()
		arguments["bogus"] = true
		if response, err := session.CallTool(t.Context(), &mcp.CallToolParams{Name: tool, Arguments: arguments}); err == nil && !response.IsError {
			t.Fatalf("%s accepted an unknown member", tool)
		}
	}
}

func TestOperatorCallWithoutPolicyIsRefused(t *testing.T) {
	root := t.TempDir()
	store, err := lifecycleStore(t)
	if err != nil {
		t.Fatal(err)
	}
	session := operatorSession(t, &Operator{Config: lifecycle.Config{Store: store, LockDir: t.TempDir()}})
	response, err := session.CallTool(t.Context(), &mcp.CallToolParams{Name: "inspect_environment",
		Arguments: map[string]any{"requestId": "mcp-1", "projectRoot": root, "runtimeContext": "fake"}})
	if err != nil {
		t.Fatal(err)
	}
	encoded, _ := json.Marshal(response.StructuredContent)
	var result map[string]any
	_ = json.Unmarshal(encoded, &result)
	failure, _ := result["error"].(map[string]any)
	actors, _ := result["actors"].(map[string]any)
	if !response.IsError || result["outcome"] != "refused" || failure["code"] != "not_authorized" || actors["initiator"] != "mcp" {
		t.Fatalf("%s", encoded)
	}
	// effectiveConfig true is invalid_input (interfaces.json mcp.tools).
	response, err = session.CallTool(t.Context(), &mcp.CallToolParams{Name: "inspect_environment",
		Arguments: map[string]any{"requestId": "mcp-2", "projectRoot": root, "runtimeContext": "fake", "effectiveConfig": true}})
	if err != nil || !response.IsError {
		t.Fatalf("%v %+v", err, response)
	}
	encoded, _ = json.Marshal(response.StructuredContent)
	if !json.Valid(encoded) || !strings.Contains(string(encoded), `"invalid_input"`) {
		t.Fatalf("%s", encoded)
	}
}

func TestOperatorRequestMapping(t *testing.T) {
	op := &Operator{Requester: "ops-1"}
	no := false
	request := op.request(operatorTools[3], OperatorInput{RequestID: "r", ProjectRoot: "/p", ResourceID: "abc", AcknowledgeDisruption: true,
		PurgeHome: true, HomeVolume: "v", FrozenLockfile: &no})
	if request.Initiator != lifecycle.InitiatorMCP || request.Requester != "ops-1" || request.Confirm != nil || request.Yes || request.NoInput ||
		!request.AcknowledgeDisruption || !request.PurgeHome || request.HomeVolume != "v" || request.Operation != "remove_environment" {
		t.Fatalf("%+v", request)
	}
	if !op.request(operatorTools[0], OperatorInput{}).FrozenLockfile || op.request(operatorTools[0], OperatorInput{FrozenLockfile: &no}).FrozenLockfile {
		t.Fatal("frozenLockfile default or override")
	}
}

func lifecycleStore(t *testing.T) (*operation.OperationRecordStore, error) {
	dir := filepath.Join(t.TempDir(), "ops")
	if err := os.Mkdir(dir, 0o700); err != nil {
		return nil, err
	}
	store, err := operation.OpenOperationRecordStore(dir)
	if err == nil {
		t.Cleanup(func() { _ = store.Close() })
	}
	return store, err
}
