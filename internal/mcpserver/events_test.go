package mcpserver

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"github.com/modelcontextprotocol/go-sdk/jsonrpc"
	"io"
	"strings"
	"testing"
	"time"

	"github.com/modelcontextprotocol/go-sdk/mcp"

	"github.com/projectious-work/aibox/internal/logging"
)

// exchange runs a server over pipes and returns the reply of each request line.
func exchange(t *testing.T, events *eventList, lines ...string) []map[string]any {
	t.Helper()
	inR, inW := io.Pipe()
	outR, outW := io.Pipe()
	s, err := build(Dependencies{Version: "v1.0.0-dev", Context: ContextKnowledge, In: inR, Out: outW, Process: events})
	if err != nil {
		t.Fatal(err)
	}
	done := make(chan error, 1)
	go func() { done <- s.serve(context.Background()) }()
	reader := bufio.NewReader(outR)
	var replies []map[string]any
	for _, line := range lines {
		if _, err := io.WriteString(inW, line+"\n"); err != nil {
			t.Fatal(err)
		}
		if !strings.Contains(line, `"id"`) {
			continue
		}
		text, err := reader.ReadString('\n')
		if err != nil {
			t.Fatal(err)
		}
		var m map[string]any
		if err := json.Unmarshal([]byte(text), &m); err != nil {
			t.Fatalf("%q: %v", text, err)
		}
		replies = append(replies, m)
	}
	_ = inW.Close()
	select {
	case <-done:
	case <-time.After(10 * time.Second):
		t.Fatal("serve did not return")
	}
	return replies
}

const initLine = `{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"client-x","version":"9.1"}}}`

func (e *eventList) find(name string) []logEvent {
	e.mu.Lock()
	defer e.mu.Unlock()
	var out []logEvent
	for _, ev := range e.events {
		if ev.Name == name {
			out = append(out, logEvent{ev.Fields, ev.Component, int(ev.Severity)})
		}
	}
	return out
}

type logEvent struct {
	Fields    map[string]string
	Component string
	Severity  int
}

func TestKnowledgeAndSessionEvents(t *testing.T) {
	events := &eventList{}
	exchange(t, events, initLine,
		`{"jsonrpc":"2.0","method":"notifications/initialized"}`,
		`{"jsonrpc":"2.0","id":2,"method":"resources/read","params":{"uri":"aibox://guides/v1/index"}}`,
		`{"jsonrpc":"2.0","id":3,"method":"resources/read","params":{"uri":"aibox://guides/v1/nope"}}`,
		`{"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"get_guide","arguments":{"topic":"start"}}}`)
	si := events.find("session.initialized")
	if len(si) != 1 || si[0].Fields["protocolVersion"] != "2025-11-25" || si[0].Fields["clientName"] != "client-x" ||
		si[0].Fields["clientVersion"] != "9.1" || si[0].Fields["context"] != "knowledge" || si[0].Component != "mcp" {
		t.Fatalf("session.initialized %+v", si)
	}
	if rr := events.find("resource.read"); len(rr) != 1 || rr[0].Fields["uri"] != "aibox://guides/v1/index" || rr[0].Fields["bytes"] == "" || rr[0].Component != "knowledge" {
		t.Fatalf("resource.read %+v", rr)
	}
	if nf := events.find("resource.not_found"); len(nf) != 1 || nf[0].Fields["code"] != "unknown_topic" {
		t.Fatalf("resource.not_found %+v", nf)
	}
	if tk := events.find("tool.knowledge"); len(tk) != 1 || tk[0].Fields["tool"] != "get_guide" || tk[0].Fields["id"] != "start" || tk[0].Fields["outcome"] != "succeeded" {
		t.Fatalf("tool.knowledge %+v", tk)
	}
}

func TestClientNameIsRedactedAndBounded(t *testing.T) {
	events := &eventList{}
	long := strings.Repeat("n", 300)
	exchange(t, events, `{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"`+long+`","version":"ghp_abcdefghijklmnopqrstuvwxyz0123456789"}}}`)
	si := events.find("session.initialized")
	if len(si) != 1 || len(si[0].Fields["clientName"]) != 128 || strings.Contains(si[0].Fields["clientVersion"], "ghp_abcdefghijklmnopqrstuvwxyz") {
		t.Fatalf("%+v", si)
	}
}

func TestUnsupportedMethodsWithoutParamsAreMethodNotFound(t *testing.T) {
	events := &eventList{}
	replies := exchange(t, events, initLine,
		`{"jsonrpc":"2.0","method":"notifications/initialized"}`,
		`{"jsonrpc":"2.0","id":2,"method":"completion/complete"}`,
		`{"jsonrpc":"2.0","id":3,"method":"logging/setLevel"}`,
		`{"jsonrpc":"2.0","id":4,"method":"prompts/list"}`,
		`{"jsonrpc":"2.0","id":5,"method":"tasks/list"}`)
	for _, r := range replies[1:] {
		e, _ := r["error"].(map[string]any)
		if e == nil || e["code"] != float64(-32601) {
			t.Fatalf("reply %v", r)
		}
	}
}

func TestSecretShapedRequestIDIsNotEchoed(t *testing.T) {
	secret := "ghp_abcdefghijklmnopqrstuvwxyz0123456789"
	s, err := build(Dependencies{Version: "v1.0.0-dev", Context: ContextLocal})
	if err != nil {
		t.Fatal(err)
	}
	def := s.tools["inspect_workspace"]
	handler := s.handler(def)
	args, _ := json.Marshal(map[string]string{"requestId": secret, "projectRoot": "/tmp"})
	res, err := handler(context.Background(), toolRequest("inspect_workspace", args))
	if err != nil {
		t.Fatal(err)
	}
	out, _ := json.Marshal(res)
	if strings.Contains(string(out), secret) || !res.IsError || !strings.Contains(string(out), "invalid_input") {
		t.Fatalf("%s", out)
	}
}

func toolRequest(name string, args json.RawMessage) *mcp.CallToolRequest {
	return &mcp.CallToolRequest{Params: &mcp.CallToolParamsRaw{Name: name, Arguments: args}}
}

func TestRequiredButClosedSinkWarnsOnKnowledgeResults(t *testing.T) {
	logger := logging.Start(logging.Config{Level: "off", Format: logging.JSONL, Stderr: io.Discard})
	defer logger.Close(logger.Scope("t"))
	s, err := build(Dependencies{Version: "v1.0.0-dev", Context: ContextKnowledge, Logger: logger, LoggingRequired: true})
	if err != nil {
		t.Fatal(err)
	}
	res := s.withSinkWarning(s.getGuide(context.Background(), &call{args: json.RawMessage(`{"topic":"start"}`)}))
	out, _ := json.Marshal(res.value)
	if !strings.Contains(string(out), `"warnings":["log_sink_degraded"]`) {
		t.Fatalf("%s", out)
	}
	s.deps.LoggingRequired = false
	res = s.withSinkWarning(s.getGuide(context.Background(), &call{args: json.RawMessage(`{"topic":"start"}`)}))
	if out, _ = json.Marshal(res.value); strings.Contains(string(out), "log_sink_degraded") {
		t.Fatalf("%s", out)
	}
}

func TestIntegralFloatTailIsAnInvalidInputProtocolError(t *testing.T) {
	events := &eventList{}
	replies := exchange(t, events, initLine,
		`{"jsonrpc":"2.0","method":"notifications/initialized"}`,
		`{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"get_guide","arguments":{"topic":"start","version":1.0}}}`)
	e, _ := replies[1]["error"].(map[string]any)
	if e == nil || e["code"] != float64(-32602) {
		t.Fatalf("%v", replies[1])
	}
}

func TestPanicOfAUseCaseEndsOnlyTheCall(t *testing.T) {
	s, err := build(Dependencies{Version: "v1.0.0-dev", Context: ContextKnowledge})
	if err != nil {
		t.Fatal(err)
	}
	def := &toolDef{name: "read_logs", schema: s.tools["get_guide"].schema, resolved: s.tools["get_guide"].resolved, class: "none",
		run: func(context.Context, *call) callResult { panic("boom") }}
	res, err := s.handler(def)(context.Background(), toolRequest("read_logs", json.RawMessage(`{"topic":"start"}`)))
	if err != nil || res == nil || !res.IsError || !strings.Contains(res.Content[0].(*mcp.TextContent).Text, "internal_error") {
		t.Fatalf("%v %v", res, err)
	}
}

func TestTailLinesOneDotZeroIsRefusedBeforeAnyUseCase(t *testing.T) {
	s, err := build(Dependencies{Version: "v1.0.0-dev", Context: ContextLocal})
	if err != nil {
		t.Fatal(err)
	}
	for _, tail := range []string{"1.0", "1e0"} {
		args := json.RawMessage(`{"requestId":"r1","projectRoot":"/tmp","source":"aibox","tailLines":` + tail + `}`)
		err := s.tools["read_logs"].validate(args)
		var we *jsonrpc.Error
		if !errors.As(err, &we) || we.Code != -32602 {
			t.Fatalf("tailLines %s: %v", tail, err)
		}
	}
}

func TestCancelKeyMatchesLargeNumericIDs(t *testing.T) {
	id, _ := jsonrpc.MakeID(float64(1234567))
	if key, ok := cancelKey(json.RawMessage(`1234567`)); !ok || key != idKey(id) {
		t.Fatalf("%q %q", key, idKey(id))
	}
	str, _ := jsonrpc.MakeID("2")
	num, _ := jsonrpc.MakeID(float64(2))
	if idKey(str) == idKey(num) {
		t.Fatal("a string ID and a number ID share a key")
	}
	if key, _ := cancelKey(json.RawMessage(`"2"`)); key != idKey(str) {
		t.Fatalf("%q", key)
	}
}

func TestProtocolErrorsAndKnowledgeIDsAreRedacted(t *testing.T) {
	canary := "ghp_" + strings.Repeat("A", 36)
	events := &eventList{}
	replies := exchange(t, events, initLine,
		`{"jsonrpc":"2.0","method":"notifications/initialized"}`,
		`{"jsonrpc":"2.0","id":2,"method":"foo/`+canary+`"}`,
		`{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"`+canary+`","arguments":{}}}`,
		`{"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"get_guide","arguments":{"topic":"sk-aaaaaaaaaaaaaaaaaaaaaaaa"}}}`,
		`{"jsonrpc":"2.0","id":5,"method":"resources/read","params":{"uri":"aibox://guides/v1/sk-aaaaaaaaaaaaaaaaaaaaaaaa"}}`)
	for _, r := range replies[1:] {
		b, _ := json.Marshal(r)
		if strings.Contains(string(b), canary) || strings.Contains(string(b), "sk-aaaaaaaaaaaaaaaaaaaaaaaa") {
			t.Fatalf("a secret is echoed: %s", b)
		}
	}
}
