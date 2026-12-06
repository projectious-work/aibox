package mcpserver

import (
	"context"
	"encoding/json"
	"io"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/logging"
)

type eventList struct {
	mu     sync.Mutex
	events []logging.Event
}

func (e *eventList) Emit(ev logging.Event) {
	e.mu.Lock()
	e.events = append(e.events, ev)
	e.mu.Unlock()
}
func (e *eventList) names() []string {
	e.mu.Lock()
	defer e.mu.Unlock()
	var out []string
	for _, ev := range e.events {
		out = append(out, ev.Name)
	}
	return out
}

// blockingServer is a knowledge server with one extra read tool that waits for
// its context, so that cancellation and shutdown can be observed.
func blockingServer(t *testing.T, started chan<- struct{}) (*Server, *eventList, io.WriteCloser, *io.PipeReader) {
	t.Helper()
	inR, inW := io.Pipe()
	outR, outW := io.Pipe()
	events := &eventList{}
	s, err := build(Dependencies{Version: "v1.0.0-dev", Context: ContextKnowledge, In: inR, Out: outW, Process: events})
	if err != nil {
		t.Fatal(err)
	}
	def := &toolDef{name: "get_guide", schema: s.tools["get_guide"].schema, resolved: s.tools["get_guide"].resolved, ann: s.tools["get_guide"].ann, class: "read",
		run: func(ctx context.Context, c *call) callResult {
			started <- struct{}{}
			<-ctx.Done()
			r := contract.NewResult(contract.ReadLogs, "r1", "mcp")
			r.Outcome, r.Error = contract.Cancelled, contract.ReadError(contract.CodeOperationCancel, "The read was cancelled; it has no effect to inspect.")
			return wrapOperation(r)
		}}
	s.sdk.AddTool(toolFor(def, s), s.handler(def))
	return s, events, inW, outR
}

func TestEndOfInputCancelsCallsInFlightAndWaitsForThem(t *testing.T) {
	started := make(chan struct{}, 1)
	s, events, in, out := blockingServer(t, started)
	done := make(chan error, 1)
	go func() { done <- s.serve(context.Background()) }()
	lines := make(chan string, 16)
	go func() {
		buf := make([]byte, 0, 1<<16)
		tmp := make([]byte, 4096)
		for {
			n, err := out.Read(tmp)
			buf = append(buf, tmp[:n]...)
			for {
				i := strings.IndexByte(string(buf), '\n')
				if i < 0 {
					break
				}
				lines <- string(buf[:i])
				buf = buf[i+1:]
			}
			if err != nil {
				close(lines)
				return
			}
		}
	}()
	send := func(line string) { _, _ = io.WriteString(in, line+"\n") }
	send(`{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"t","version":"0"}}}`)
	<-lines
	send(`{"jsonrpc":"2.0","method":"notifications/initialized"}`)
	send(`{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"get_guide","arguments":{"topic":"start"}}}`)
	<-started
	_ = in.Close() // end of input
	select {
	case err := <-done:
		if err != nil {
			t.Fatalf("Serve returned %v", err)
		}
	case <-time.After(10 * time.Second):
		t.Fatal("Serve did not return after the end of input")
	}
	_ = s.deps.Out.(io.Closer).Close()
	// the cancelled result was written before the stream closed
	var reply map[string]any
	for line := range lines {
		var m map[string]any
		_ = json.Unmarshal([]byte(line), &m)
		if m["id"] == float64(2) {
			reply = m
		}
	}
	result, _ := reply["result"].(map[string]any)
	if result == nil || result["isError"] != true || !strings.Contains(result["content"].([]any)[0].(map[string]any)["text"].(string), `"operation_cancelled"`) {
		t.Fatalf("reply %v", reply)
	}
	names := strings.Join(events.names(), ",")
	if !strings.Contains(names, "process.shutdown") {
		t.Fatalf("events %s", names)
	}
	for _, ev := range events.events {
		if ev.Name == "process.shutdown" && (ev.Fields["trigger"] != "stdin_closed" || ev.Fields["inFlight"] != "1") {
			t.Fatalf("%+v", ev.Fields)
		}
	}
}

func TestCancelNotificationIsReportedForACallInFlight(t *testing.T) {
	for _, id := range []string{"2", "1234567", `"abc"`} {
		t.Run(id, func(t *testing.T) { cancelReported(t, id) })
	}
}

func cancelReported(t *testing.T, id string) {
	started := make(chan struct{}, 1)
	s, events, in, out := blockingServer(t, started)
	go func() { _, _ = io.Copy(io.Discard, out) }()
	done := make(chan error, 1)
	go func() { done <- s.serve(context.Background()) }()
	send := func(line string) { _, _ = io.WriteString(in, line+"\n") }
	send(`{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"t","version":"0"}}}`)
	send(`{"jsonrpc":"2.0","method":"notifications/initialized"}`)
	send(`{"jsonrpc":"2.0","id":` + id + `,"method":"tools/call","params":{"name":"get_guide","arguments":{"topic":"start"}}}`)
	<-started
	send(`{"jsonrpc":"2.0","method":"notifications/cancelled","params":{"requestId":` + id + `}}`)
	send(`{"jsonrpc":"2.0","method":"notifications/cancelled","params":{"requestId":99}}`) // unknown: ignored
	deadline := time.Now().Add(5 * time.Second)
	for {
		if strings.Count(strings.Join(events.names(), ","), "request.cancel_received") >= 1 || time.Now().After(deadline) {
			break
		}
		time.Sleep(10 * time.Millisecond)
	}
	_ = in.Close()
	<-done
	got := 0
	for _, ev := range events.events {
		if ev.Name == "request.cancel_received" {
			got++
			if ev.Fields["tool"] != "get_guide" {
				t.Fatalf("%+v", ev.Fields)
			}
		}
	}
	if got != 1 {
		t.Fatalf("%d cancel_received events", got)
	}
}

func TestReadAdmissionQueuesThenRefusesAsBusy(t *testing.T) {
	l := newLimiter(2, 1)
	var releases []func()
	for i := 0; i < 2; i++ {
		rel, ok, err := l.acquire(context.Background())
		if !ok || err != nil {
			t.Fatal("not admitted")
		}
		releases = append(releases, rel)
	}
	queued := make(chan bool, 1)
	go func() {
		rel, ok, _ := l.acquire(context.Background())
		queued <- ok
		if rel != nil {
			rel()
		}
	}()
	time.Sleep(50 * time.Millisecond) // the third waits in the queue
	if _, ok, err := l.acquire(context.Background()); ok || err != nil {
		t.Fatal("the fourth read must be refused as busy")
	}
	releases[0]()
	if !<-queued {
		t.Fatal("the queued read was not admitted")
	}
	releases[1]()
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	full, _, _ := l.acquire(context.Background())
	full2, _, _ := l.acquire(context.Background())
	if _, _, err := l.acquire(ctx); err == nil {
		t.Fatal("a cancelled wait must return its error")
	}
	full()
	full2()
}

// TestCancelReceivedReachesTheLogFile runs the event through a real logger with
// a file sink, for a numeric request ID of 1234567.
func TestCancelReceivedReachesTheLogFile(t *testing.T) {
	path := filepath.Join(t.TempDir(), "aibox.log")
	sink, failure := logging.OpenFileSink(logging.FileSinkConfig{Path: path, RotationMiB: 10, RetentionFiles: 3, RetentionDays: 7, LockWait: time.Second})
	if failure != "" {
		t.Fatal(failure)
	}
	logger := logging.Start(logging.Config{Level: "info", Format: logging.JSONL, Stderr: io.Discard, File: sink, Limits: logging.DefaultLimits})
	process := logger.Scope("process-test")
	started := make(chan struct{}, 1)
	s, _, in, out := blockingServer(t, started)
	s.deps.Process = process
	go func() { _, _ = io.Copy(io.Discard, out) }()
	done := make(chan error, 1)
	go func() { done <- s.serve(context.Background()) }()
	send := func(line string) { _, _ = io.WriteString(in, line+"\n") }
	send(`{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"t","version":"0"}}}`)
	send(`{"jsonrpc":"2.0","method":"notifications/initialized"}`)
	send(`{"jsonrpc":"2.0","id":1234567,"method":"tools/call","params":{"name":"get_guide","arguments":{"topic":"start"}}}`)
	<-started
	send(`{"jsonrpc":"2.0","method":"notifications/cancelled","params":{"requestId":1234567}}`)
	deadline := time.Now().Add(5 * time.Second)
	for time.Now().Before(deadline) {
		if data, _ := os.ReadFile(path); strings.Contains(string(data), `"request.cancel_received"`) {
			break
		}
		time.Sleep(20 * time.Millisecond)
	}
	_ = in.Close()
	<-done
	logger.Close(process)
	data, _ := os.ReadFile(path)
	if !strings.Contains(string(data), `"event":"request.cancel_received"`) || !strings.Contains(string(data), `"tool":"get_guide"`) {
		t.Fatalf("the log file lacks the event:\n%s", data)
	}
}

func TestAdmissionTimeoutCarriesTargetAndDigest(t *testing.T) {
	args := json.RawMessage(`{"requestId":"r1","projectRoot":"/ROOT","source":"runtime","tailLines":5,"runtimeContext":"fake","resourceId":"c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1"}`)
	ctx, cancel := context.WithTimeout(context.Background(), time.Nanosecond)
	defer cancel()
	<-ctx.Done()
	res := timedOrCancelled(&toolDef{name: "read_logs"}, "r1", args, ContextOperator, ctx).value.(contract.Result)
	if res.Outcome != contract.TimedOut || res.Target == nil || res.Target.Scope != "operator" || res.Target.WorkspaceRoot != "/ROOT" ||
		res.Target.RuntimeContext != "fake" || res.Target.ResourceID == "" || !strings.HasPrefix(res.InputDigest, "sha256:") || len(res.InputDigest) != 71 {
		t.Fatalf("%+v", res)
	}
	if err := res.ValidateEnvelope(); err != nil {
		t.Fatal(err)
	}
	cctx, stop := context.WithCancel(context.Background())
	stop()
	got := timedOrCancelled(&toolDef{name: "read_logs"}, "r1", args, ContextOperator, cctx).value.(contract.Result)
	if got.Outcome != contract.Cancelled || got.Target == nil || got.InputDigest == "" || got.ValidateEnvelope() != nil {
		t.Fatalf("%+v", got)
	}
}

// TestCancelOfAStringIDDoesNotCancelTheNumericCall: "2" and 2 are different
// JSON-RPC request IDs.
func TestCancelOfAStringIDDoesNotCancelTheNumericCall(t *testing.T) {
	started := make(chan struct{}, 1)
	s, events, in, out := blockingServer(t, started)
	go func() { _, _ = io.Copy(io.Discard, out) }()
	done := make(chan error, 1)
	go func() { done <- s.serve(context.Background()) }()
	send := func(line string) { _, _ = io.WriteString(in, line+"\n") }
	send(`{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"t","version":"0"}}}`)
	send(`{"jsonrpc":"2.0","method":"notifications/initialized"}`)
	send(`{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"get_guide","arguments":{"topic":"start"}}}`)
	<-started
	send(`{"jsonrpc":"2.0","method":"notifications/cancelled","params":{"requestId":"2"}}`)
	time.Sleep(200 * time.Millisecond)
	if n := strings.Count(strings.Join(events.names(), ","), "request.cancel_received"); n != 0 {
		t.Fatalf("a cancel of \"2\" was matched to call 2 (%d events)", n)
	}
	_ = in.Close()
	<-done
}
