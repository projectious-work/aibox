package mcpserver

import (
	"bytes"
	"context"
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
