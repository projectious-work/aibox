package mcpserver

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"os/signal"
	"strconv"
	"strings"
	"sync/atomic"
	"syscall"
	"time"

	"github.com/modelcontextprotocol/go-sdk/jsonrpc"
	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/knowledge"
	"github.com/projectious-work/aibox/internal/logging"
)

// limiter is the read admission of limits.readConcurrency: perServer reads run
// at once, queue more wait, and the rest are refused as busy.
type limiter struct {
	slots   chan struct{}
	queue   int64
	waiting atomic.Int64
}

func newLimiter(perServer, queue int) *limiter {
	return &limiter{slots: make(chan struct{}, perServer), queue: int64(queue)}
}

// acquire returns a release function. admitted is false where the queue is
// full; err is set where ctx ended while the call waited.
func (l *limiter) acquire(ctx context.Context) (release func(), admitted bool, err error) {
	release = func() { <-l.slots }
	select {
	case l.slots <- struct{}{}:
		return release, true, nil
	default:
	}
	if l.waiting.Add(1) > l.queue {
		l.waiting.Add(-1)
		return nil, false, nil
	}
	defer l.waiting.Add(-1)
	select {
	case l.slots <- struct{}{}:
		return release, true, nil
	case <-ctx.Done():
		return nil, false, ctx.Err()
	}
}

// ErrSignal is returned by Serve after SIGINT or SIGTERM; the caller exits 130.
var ErrSignal = errors.New("interrupted by a signal")

// The waits of cancellation.shutdown.steps: 5 s of child termination, 10 s of
// inspection and 2 s of log flush.
const shutdownWait = 17 * time.Second

// idKey keys a request ID by its JSON type and value, so that 1234567 matches
// whatever the cancel notification decoded it to, and "2" differs from 2.
func idKey(id jsonrpc.ID) string {
	switch v := id.Raw().(type) {
	case string:
		return "s:" + v
	case int64:
		return "n:" + strconv.FormatInt(v, 10)
	default:
		return "n:" + fmt.Sprint(v)
	}
}

// cancelKey is idKey for the requestId member of notifications/cancelled. It
// follows the SDK, which decodes the member into any and applies MakeID: a
// number is a float64 truncated to int64, so 1.5 matches 1 and numbers beyond
// 2^53 match as the SDK matches them (R-OI-cancel-keys).
func cancelKey(raw json.RawMessage) (string, bool) {
	var v any
	if json.Unmarshal(raw, &v) != nil {
		return "", false
	}
	switch n := v.(type) {
	case string:
		return "s:" + n, true
	case float64:
		return "n:" + strconv.FormatInt(int64(n), 10), true
	}
	return "", false
}

// observe sees every inbound message: it records the tools/call that are in
// flight and reports a cancellation of one as request.cancel_received.
func (s *Server) observe(msg jsonrpc.Message) {
	req, ok := msg.(*jsonrpc.Request)
	if !ok {
		return
	}
	switch req.Method {
	case "tools/call":
		if !req.ID.IsValid() {
			return
		}
		var p struct {
			Name string `json:"name"`
		}
		_ = json.Unmarshal(req.Params, &p)
		s.mu.Lock()
		s.inflight[idKey(req.ID)] = p.Name
		s.mu.Unlock()
	case "notifications/cancelled":
		var p struct {
			RequestID json.RawMessage `json:"requestId"`
		}
		if json.Unmarshal(req.Params, &p) != nil || len(p.RequestID) == 0 {
			return
		}
		key, ok := cancelKey(p.RequestID)
		if !ok {
			return
		}
		s.mu.Lock()
		tool, found := s.inflight[key]
		// A cancelled call may never be answered: it stops counting as in flight.
		delete(s.inflight, key)
		s.mu.Unlock()
		if found && s.deps.Process != nil {
			s.deps.Process.Emit(logging.Event{Severity: logging.Warn, Name: "request.cancel_received", Component: "mcp",
				Fields: map[string]string{"tool": tool}})
		}
	}
}

func (s *Server) responded(id jsonrpc.ID) {
	s.mu.Lock()
	delete(s.inflight, idKey(id))
	s.mu.Unlock()
}

// shutdown is cancellation.shutdown: stop the calls in flight and wait for
// each to return its result. It runs once.
func (s *Server) shutdown(trigger string) {
	s.down.Do(func() {
		n := s.active.Load()
		if s.deps.Process != nil {
			s.deps.Process.Emit(logging.Event{Severity: logging.Info, Name: "process.shutdown", Component: "mcp",
				Fields: map[string]string{"trigger": trigger, "inFlight": strconv.FormatInt(n, 10)}})
		}
		s.mu.Lock()
		s.closing = true
		s.mu.Unlock()
		s.stop()
		done := make(chan struct{})
		go func() {
			s.wg.Wait()
			// The handlers have returned; their results are written by the
			// transport a moment later (Responded drops the entry).
			for {
				s.mu.Lock()
				pending := len(s.inflight)
				s.mu.Unlock()
				if pending == 0 {
					break
				}
				time.Sleep(2 * time.Millisecond)
			}
			close(done)
		}()
		select {
		case <-done:
		case <-time.After(shutdownWait):
		}
	})
}

// Serve runs the server over stdin and stdout. The caller reserves stdout for
// the protocol and sends events to stderr as JSON Lines (LOG-011). It returns
// nil after the end of input, ErrSignal after SIGINT or SIGTERM.
func Serve(ctx context.Context, deps Dependencies) error {
	s, err := build(deps)
	if err != nil {
		return err
	}
	return s.serve(ctx)
}

func (s *Server) serve(ctx context.Context) error {
	in, out := s.deps.In, s.deps.Out
	if in == nil {
		in = os.Stdin
	}
	if out == nil {
		out = os.Stdout
	}
	signals := make(chan os.Signal, 2)
	signal.Notify(signals, syscall.SIGINT, syscall.SIGTERM)
	defer signal.Stop(signals)
	runCtx, cancelRun := context.WithCancel(ctx)
	defer cancelRun()
	transport := &Transport{In: in, Out: out, Observe: s.observe, Responded: s.responded, Redact: func(text string) string { return s.bound(text, 1<<20) }, OnEOF: func() { s.shutdown("stdin_closed") }, Shrink: shrinkResult}
	done := make(chan error, 1)
	go func() { done <- s.sdk.Run(runCtx, transport) }()
	select {
	case err := <-done:
		return runResult(err)
	case sig := <-signals:
		name := "SIGTERM"
		if sig == syscall.SIGINT {
			name = "SIGINT"
		}
		s.shutdown(name)
		cancelRun()
		<-done
		return ErrSignal
	case <-ctx.Done():
		s.shutdown("stdin_closed")
		cancelRun()
		<-done
		return nil
	}
}

func runResult(err error) error {
	if err == nil || errors.Is(err, io.EOF) || errors.Is(err, context.Canceled) {
		return nil
	}
	return err
}

// shrinkResult rebuilds a tools/call result to fit room bytes, the room left
// after the id and the envelope of the message. The outcome of a mutation is
// kept; data and warnings are dropped (protocol.messageLimit.outbound).
func shrinkResult(result json.RawMessage, room int) (json.RawMessage, bool) {
	var r struct {
		StructuredContent json.RawMessage `json:"structuredContent"`
		IsError           bool            `json:"isError"`
	}
	if json.Unmarshal(result, &r) != nil || len(r.StructuredContent) == 0 {
		return nil, false
	}
	var head struct {
		SchemaVersion string `json:"schemaVersion"`
	}
	_ = json.Unmarshal(r.StructuredContent, &head)
	var value any
	if strings.HasPrefix(head.SchemaVersion, "aibox.knowledge-result/") {
		var k knowledge.Result
		if json.Unmarshal(r.StructuredContent, &k) != nil {
			return nil, false
		}
		value = k
	} else {
		var c contract.Result
		if json.Unmarshal(r.StructuredContent, &c) != nil {
			return nil, false
		}
		value = c
	}
	out, err := json.Marshal(serializeWithin(callResult{value: value, isError: r.IsError}, room))
	return out, err == nil
}
