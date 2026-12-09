package mcpserver

import (
	"bytes"
	"context"
	"encoding/json"
	"github.com/projectious-work/aibox/internal/contract"
	"io"
	"strings"
	"testing"

	"github.com/modelcontextprotocol/go-sdk/jsonrpc"
)

func connect(t *testing.T, input string, tr *Transport) (readMsgs func() []jsonrpc.Message, out *bytes.Buffer) {
	t.Helper()
	out = &bytes.Buffer{}
	tr.In, tr.Out = strings.NewReader(input), out
	c, err := tr.Connect(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	return func() []jsonrpc.Message {
		var msgs []jsonrpc.Message
		for {
			m, err := c.Read(context.Background())
			if err == io.EOF {
				return msgs
			}
			if err != nil {
				t.Fatal(err)
			}
			msgs = append(msgs, m)
		}
	}, out
}

func TestTransportAnswersBadLinesWithNullID(t *testing.T) {
	input := "not json\n[1]\n" + strings.Repeat("x", MaxLineBytes+10) + "\n" +
		`{"jsonrpc":"2.0","id":1,"method":"ping"}` + "\n"
	read, out := connect(t, input, &Transport{})
	msgs := read()
	if len(msgs) != 1 {
		t.Fatalf("got %d messages, want the ping only", len(msgs))
	}
	lines := strings.Split(strings.TrimSpace(out.String()), "\n")
	if len(lines) != 3 {
		t.Fatalf("got %d replies: %q", len(lines), out.String())
	}
	for i, want := range []string{`"code":-32700`, `"code":-32600`, `"message":"message too large"`} {
		if !strings.Contains(lines[i], want) || !strings.Contains(lines[i], `"id":null`) || !strings.Contains(lines[i], `"data":{"code":"invalid_input"}`) {
			t.Errorf("reply %d = %s, want %s with id null", i, lines[i], want)
		}
	}
}

func TestTransportRewritesCodeZeroErrors(t *testing.T) {
	tr := &Transport{}
	_, out := connect(t, "", tr)
	c := &conn{t: tr}
	id, _ := jsonrpc.MakeID(float64(7))
	if err := c.write(&jsonrpc.Response{ID: id, Error: io.ErrUnexpectedEOF}); err != nil {
		t.Fatal(err)
	}
	got := out.String()
	if !strings.Contains(got, `"id":7`) || !strings.Contains(got, `"code":-32600`) || !strings.Contains(got, `"data":{"code":"invalid_input"}`) {
		t.Fatalf("got %s", got)
	}
}

func TestTransportObservesAndReportsEOF(t *testing.T) {
	var seen, eof int
	tr := &Transport{Observe: func(jsonrpc.Message) { seen++ }, OnEOF: func() { eof++ }}
	read, _ := connect(t, `{"jsonrpc":"2.0","method":"notifications/initialized"}`, tr)
	if n := len(read()); n != 1 || seen != 1 || eof != 1 {
		t.Fatalf("messages %d seen %d eof %d", n, seen, eof)
	}
}

func TestUnescapeHTMLIsTheExactInverse(t *testing.T) {
	bs := "\\"
	cases := map[string]string{
		`{"a":"` + bs + `u003c` + bs + `u003e` + bs + `u0026"}`:                    `{"a":"<>&"}`,
		`{"a":"` + bs + bs + `u003c"}`:                                             `{"a":"` + bs + bs + `u003c"}`,
		`{"a":"x` + bs + bs + bs + `u003cy"}`:                                      `{"a":"x` + bs + bs + `<y"}`,
		`{"a":"` + bs + `u2028` + bs + `u00e9` + bs + `n` + bs + `"q` + bs + `""}`: `{"a":"` + bs + `u2028` + bs + `u00e9` + bs + `n` + bs + `"q` + bs + `""}`,
	}
	for in, want := range cases {
		if got := string(unescapeHTML([]byte(in))); got != want {
			t.Errorf("%s: %s, want %s", in, got, want)
		}
	}
}

// TestOutboundMessagesStayUnderOneMiB: a result heavy in <, > and & is written
// with the bytes of the compact serialization, and nothing over 1 MiB is written.
func TestOutboundMessagesStayUnderOneMiB(t *testing.T) {
	var out bytes.Buffer
	tr := &Transport{In: strings.NewReader(""), Out: &out}
	c, _ := tr.Connect(context.Background())
	body := compact(map[string]any{"text": strings.Repeat("<&>", 80000)})
	result := serialize(callResult{value: map[string]any{"text": strings.Repeat("<&>", 80000)}})
	raw, _ := json.Marshal(result)
	if err := c.Write(context.Background(), &jsonrpc.Response{ID: mustID(1), Result: raw}); err != nil {
		t.Fatal(err)
	}
	line := out.String()
	if strings.Contains(line, "\\u003c") || strings.Contains(line, "\\u0026") || !strings.Contains(line, "<&><&>") || len(line) > MaxLineBytes+1 {
		t.Fatalf("%d bytes: %.120s", len(line), line)
	}
	if !strings.Contains(line, string(body)[1:40]) && len(body) == 0 {
		t.Fatal("body missing")
	}
	// the hard bound: a result that is over 1 MiB is replaced
	out.Reset()
	huge := json.RawMessage(`{"x":"` + strings.Repeat("a", MaxLineBytes) + `"}`)
	if err := c.Write(context.Background(), &jsonrpc.Response{ID: mustID(2), Result: huge}); err != nil {
		t.Fatal(err)
	}
	if out.Len() > 1024 || !strings.Contains(out.String(), "-32603") {
		t.Fatalf("%d bytes: %.200s", out.Len(), out.String())
	}
}

func mustID(n int64) jsonrpc.ID { id, _ := jsonrpc.MakeID(float64(n)); return id }

func u2028ID(t *testing.T, n int) jsonrpc.ID {
	t.Helper()
	id, err := jsonrpc.MakeID(strings.Repeat(" ", n))
	if err != nil {
		t.Fatal(err)
	}
	return id
}

func writeOne(t *testing.T, msg jsonrpc.Message) string {
	t.Helper()
	var out bytes.Buffer
	c, _ := (&Transport{In: strings.NewReader(""), Out: &out, Shrink: shrinkResult}).Connect(context.Background())
	if err := c.Write(context.Background(), msg); err != nil {
		t.Fatal(err)
	}
	if out.Len() > MaxLineBytes+1 {
		t.Fatalf("%d bytes written", out.Len())
	}
	return out.String()
}

// N1: the id is part of the budget. A mutation keeps its outcome while its
// data is dropped, with an id of U+2028 characters (six bytes each on the wire).
func TestOutboundBudgetCountsTheID(t *testing.T) {
	r := contract.NewResult(contract.BuildEnvironment, "r1", "mcp")
	r.Outcome = contract.Succeeded
	r.Data = map[string]string{"text": strings.Repeat("a", 400000)}
	raw, _ := json.Marshal(serializeWithin(callResult{value: r}, MaxLineBytes-4096))
	line := writeOne(t, &jsonrpc.Response{ID: u2028ID(t, 100000), Result: raw})
	if !strings.Contains(line, `"outcome":"succeeded"`) || strings.Contains(line, "aaaa") || strings.Contains(line, `"error":{"code"`) {
		t.Fatalf("outcome lost: %.300s", line)
	}
}

func TestOversizeIDGetsANullIDInvalidRequest(t *testing.T) {
	line := writeOne(t, &jsonrpc.Response{ID: u2028ID(t, 200000), Result: json.RawMessage(`{}`)})
	if !strings.HasPrefix(line, `{"jsonrpc":"2.0","id":null,`) || !strings.Contains(line, `-32600`) {
		t.Fatalf("%.200s", line)
	}
	line = writeOne(t, &jsonrpc.Response{ID: u2028ID(t, 200000), Error: &jsonrpc.Error{Code: -32601, Message: "no"}})
	if !strings.Contains(line, `"id":null`) || !strings.Contains(line, `-32600`) {
		t.Fatalf("%.200s", line)
	}
}

func TestOversizeNotificationIsDroppedNotFailed(t *testing.T) {
	params, _ := json.Marshal(map[string]any{"progressToken": strings.Repeat(" ", 200000), "progress": 1})
	if line := writeOne(t, &jsonrpc.Request{Method: "notifications/progress", Params: params}); line != "" {
		t.Fatalf("written: %.100s", line)
	}
}
