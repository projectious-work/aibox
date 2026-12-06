package mcpserver

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"reflect"
	"sort"
	"strings"
	"testing"
	"time"
)

type transcript struct {
	ID      string            `json:"id"`
	Context string            `json:"context"`
	Steps   []json.RawMessage `json:"steps"`
}

type wireMessage map[string]any

// runner plays a transcript against Serve over pipes.
type runner struct {
	t       *testing.T
	in      io.WriteCloser
	msgs    chan wireMessage
	pending []wireMessage
	seen    []wireMessage
}

func startRunner(t *testing.T, deps Dependencies) *runner {
	t.Helper()
	inR, inW := io.Pipe()
	outR, outW := io.Pipe()
	deps.In, deps.Out = inR, outW
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan error, 1)
	go func() { done <- Serve(ctx, deps); _ = outW.Close() }()
	r := &runner{t: t, in: inW, msgs: make(chan wireMessage, 256)}
	go func() {
		sc := bufio.NewScanner(outR)
		sc.Buffer(make([]byte, 0, 1<<20), 4<<20)
		for sc.Scan() {
			var m wireMessage
			if err := json.Unmarshal(sc.Bytes(), &m); err != nil {
				t.Errorf("stdout is not JSON: %q", sc.Text())
				continue
			}
			r.msgs <- m
		}
		close(r.msgs)
	}()
	t.Cleanup(func() { _ = inW.Close(); cancel(); <-done })
	return r
}

func (r *runner) send(line string) {
	r.t.Helper()
	if _, err := io.WriteString(r.in, line+"\n"); err != nil {
		r.t.Fatal(err)
	}
}

func matches(want, got any) bool {
	if s, ok := want.(string); ok && s == "$ANY" {
		return true
	}
	switch w := want.(type) {
	case map[string]any:
		g, ok := got.(map[string]any)
		if !ok {
			return false
		}
		for k, v := range w {
			if gv, present := g[k]; !present || !matches(v, gv) {
				return false
			}
		}
		return true
	case []any:
		g, ok := got.([]any)
		if !ok || len(g) != len(w) {
			return false
		}
		for i := range w {
			if !matches(w[i], g[i]) {
				return false
			}
		}
		return true
	}
	return reflect.DeepEqual(want, got)
}

func (r *runner) next(timeout time.Duration) (wireMessage, bool) {
	if len(r.pending) > 0 {
		m := r.pending[0]
		r.pending = r.pending[1:]
		return m, true
	}
	select {
	case m, ok := <-r.msgs:
		return m, ok
	case <-time.After(timeout):
		return nil, false
	}
}

func idEqual(a, b any) bool { return fmt.Sprint(a) == fmt.Sprint(b) }

func errorOf(m wireMessage) (int, string, map[string]any) {
	e, _ := m["error"].(map[string]any)
	code, _ := e["code"].(float64)
	data, _ := e["data"].(map[string]any)
	dc, _ := data["code"].(string)
	return int(code), dc, data
}

func (r *runner) expect(step map[string]any) {
	r.t.Helper()
	deadline := time.Now().Add(5 * time.Second)
	_, hasID := step["id"]
	for {
		left := time.Until(deadline)
		if left <= 0 {
			r.t.Fatalf("no message for %v; seen %v", step, r.seen)
		}
		m, ok := r.next(left)
		if !ok {
			r.t.Fatalf("no message for %v; seen %v", step, r.seen)
		}
		r.seen = append(r.seen, m)
		if hasID {
			id, present := m["id"]
			if !present || m["method"] != nil || !idEqual(id, step["id"]) && !(step["id"] == nil && id == nil) {
				continue
			}
		} else if m["method"] != step["method"] {
			continue
		}
		if want, ok := step["result"]; ok && !matches(want, m["result"]) {
			r.t.Fatalf("result %v does not match %v", m["result"], want)
		}
		if want, ok := step["errorCode"]; ok {
			code, _, _ := errorOf(m)
			if float64(code) != want.(float64) {
				r.t.Fatalf("error code %d, want %v: %v", code, want, m)
			}
		}
		if want, ok := step["errorDataCode"]; ok {
			if _, dc, _ := errorOf(m); dc != want.(string) {
				r.t.Fatalf("error data code %q, want %v: %v", dc, want, m)
			}
		}
		return
	}
}

func dotted(m any, path string) bool {
	for _, part := range strings.Split(path, ".") {
		obj, ok := m.(map[string]any)
		if !ok {
			return false
		}
		if m, ok = obj[part]; !ok {
			return false
		}
	}
	return true
}

func oversize(idLast bool) string {
	pad := strings.Repeat("x", MaxLineBytes+10)
	if idLast {
		return `{"jsonrpc":"2.0","method":"tools/list","params":{"pad":"` + pad + `"},"id":2}`
	}
	return `{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{"pad":"` + pad + `"}}`
}

func (r *runner) play(tr transcript) {
	r.t.Helper()
	for _, raw := range tr.Steps {
		var step map[string]json.RawMessage
		_ = json.Unmarshal(raw, &step)
		for kind, body := range step {
			switch kind {
			case "send":
				var line bytes.Buffer
				_ = json.Compact(&line, body)
				r.send(line.String())
			case "sendRaw":
				var line string
				_ = json.Unmarshal(body, &line)
				switch line {
				case "$OVERSIZE_REQUEST_WITH_ID_2":
					line = oversize(false)
				case "$OVERSIZE_REQUEST_ID_LAST":
					line = oversize(true)
				}
				r.send(line)
			case "expect":
				var e map[string]any
				_ = json.Unmarshal(body, &e)
				r.expect(e)
			case "expectAbsent":
				var e struct {
					ID      any      `json:"id"`
					Members []string `json:"resultMembers"`
				}
				_ = json.Unmarshal(body, &e)
				for _, m := range r.seen {
					if idEqual(m["id"], e.ID) {
						for _, path := range e.Members {
							if dotted(m["result"], path) {
								r.t.Errorf("result member %s is present", path)
							}
						}
					}
				}
			case "expectNone":
				var e struct {
					Within int    `json:"withinMillis"`
					Method string `json:"method"`
				}
				_ = json.Unmarshal(body, &e)
				if m, ok := r.next(time.Duration(e.Within) * time.Millisecond); ok && (e.Method == "" || m["method"] == e.Method) {
					r.t.Fatalf("unexpected message %v", m)
				}
			case "expectNoReply":
				var e struct{ ID any }
				_ = json.Unmarshal(body, &e)
				for _, m := range r.seen {
					if idEqual(m["id"], e.ID) {
						r.t.Errorf("a reply to %v arrived", e.ID)
					}
				}
			}
		}
	}
}

func TestKnowledgeProtocolTranscripts(t *testing.T) {
	files, _ := filepath.Glob(filepath.Join(oiFixtures, "protocol", "t*.json"))
	sort.Strings(files)
	for _, file := range files {
		raw, err := os.ReadFile(file)
		if err != nil {
			t.Fatal(err)
		}
		var tr transcript
		if err := json.Unmarshal(raw, &tr); err != nil {
			t.Fatal(err)
		}
		if tr.Context != ContextKnowledge {
			continue
		}
		t.Run(tr.ID, func(t *testing.T) {
			r := startRunner(t, Dependencies{Version: "v1.0.0-dev", Context: ContextKnowledge})
			r.play(tr)
		})
	}
}
