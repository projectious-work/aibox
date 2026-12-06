package mcpserver

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"strings"
	"sync"

	"github.com/modelcontextprotocol/go-sdk/jsonrpc"
	"github.com/modelcontextprotocol/go-sdk/mcp"
)

// MaxLineBytes is the longest accepted inbound message line (protocol.maxMessageBytes).
const MaxLineBytes = 1 << 20

// JSON-RPC error codes the transport itself produces.
const (
	codeParseError     = -32700
	codeInvalidRequest = -32600
)

// Transport is the stdio transport of aibox. It is built on the SDK's
// jsonrpc.DecodeMessage and EncodeMessage and adds what the SDK transport does
// not: lines bounded at MaxLineBytes without buffering the excess, an answer
// with id null for every undecodable or oversize line, and one mutex for all
// writes. The server never hand-writes any other JSON-RPC.
type Transport struct {
	In  io.Reader
	Out io.Writer
	// Observe sees every message that was decoded, before the server does.
	Observe func(jsonrpc.Message)
	// Responded sees the ID of every response that was written.
	Responded func(id jsonrpc.ID)
	// OnEOF runs when the input ends, before the end is reported to the
	// server, so that calls in flight can finish on the open connection.
	OnEOF func()
	// Redact is applied to the message of every error response (OI-250).
	Redact func(string) string
	// Shrink rebuilds a tools/call result so that it fits into room bytes of
	// message, which already count the JSON-RPC id (protocol.messageLimit).
	// It reports false where it cannot.
	Shrink func(result json.RawMessage, room int) (json.RawMessage, bool)
}

var _ mcp.Transport = (*Transport)(nil)

// Connect implements mcp.Transport.
func (t *Transport) Connect(context.Context) (mcp.Connection, error) {
	c := &conn{t: t, in: bufio.NewReaderSize(t.In, 64*1024), lines: make(chan lineResult), done: make(chan struct{})}
	go c.readLoop()
	return c, nil
}

type lineResult struct {
	msg jsonrpc.Message
	err error
}

type conn struct {
	t         *Transport
	in        *bufio.Reader
	lines     chan lineResult
	done      chan struct{}
	closeOnce sync.Once
	writeMu   sync.Mutex
}

// readLoop reads LF-terminated lines. A line longer than MaxLineBytes is
// discarded as it is read (nothing beyond the bound is kept) and answered
// with -32600 and id null; the stream continues after the line.
func (c *conn) readLoop() {
	defer close(c.lines)
	for {
		line, oversize, err := c.readLine()
		if len(line) > 0 || oversize {
			switch {
			case oversize:
				c.reply(codeInvalidRequest, "message too large")
			default:
				c.dispatch(line)
			}
		}
		if err != nil {
			if c.t.OnEOF != nil {
				c.t.OnEOF()
			}
			select {
			case c.lines <- lineResult{err: io.EOF}:
			case <-c.done:
			}
			return
		}
	}
}

// readLine returns the next non-empty line without its terminator. Where the
// line exceeds the bound the rest is skipped without being kept.
func (c *conn) readLine() (line []byte, oversize bool, err error) {
	for {
		chunk, isPrefix, rerr := c.in.ReadLine()
		if rerr != nil {
			return line, oversize, rerr
		}
		if !oversize {
			if len(line)+len(chunk) > MaxLineBytes {
				oversize, line = true, nil
			} else {
				line = append(line, chunk...)
			}
		}
		if !isPrefix {
			return line, oversize, nil
		}
	}
}

func (c *conn) dispatch(line []byte) {
	if !json.Valid(line) {
		c.reply(codeParseError, "parse error")
		return
	}
	msg, err := jsonrpc.DecodeMessage(line)
	if err != nil {
		c.reply(codeInvalidRequest, "invalid request")
		return
	}
	// The SDK refuses a known method without params as -32600 before the
	// middleware runs; the unsupported methods are -32601 whatever they carry.
	if req, ok := msg.(*jsonrpc.Request); ok && req.IsCall() && len(req.Params) == 0 && unsupportedMethod(req.Method) {
		req.Params = json.RawMessage("{}")
	}
	if c.t.Observe != nil {
		c.t.Observe(msg)
	}
	select {
	case c.lines <- lineResult{msg: msg}:
	case <-c.done:
	}
}

// reply answers a line that cannot be a request: the id is null.
func (c *conn) reply(code int64, message string) {
	data, _ := json.Marshal(map[string]string{"code": "invalid_input"})
	_ = c.write(&jsonrpc.Response{Error: &jsonrpc.Error{Code: code, Message: message, Data: data}})
}

func (c *conn) Read(ctx context.Context) (jsonrpc.Message, error) {
	select {
	case r, ok := <-c.lines:
		if !ok {
			return nil, io.EOF
		}
		return r.msg, r.err
	case <-ctx.Done():
		return nil, ctx.Err()
	case <-c.done:
		return nil, io.EOF
	}
}

func (c *conn) Write(_ context.Context, msg jsonrpc.Message) error { return c.write(msg) }

// write serializes one message. An error response that has code 0 becomes
// -32600 with data.code invalid_input (protocol.errors).
func (c *conn) write(msg jsonrpc.Message) error {
	if resp, ok := msg.(*jsonrpc.Response); ok && resp.Error != nil {
		var we *jsonrpc.Error
		if !errors.As(resp.Error, &we) || we.Code == 0 {
			text := resp.Error.Error()
			if we != nil {
				text = we.Message
			}
			data, _ := json.Marshal(map[string]string{"code": "invalid_input"})
			resp = &jsonrpc.Response{ID: resp.ID, Error: &jsonrpc.Error{Code: codeInvalidRequest, Message: text, Data: data}}
			msg = resp
		}
	}
	if resp, ok := msg.(*jsonrpc.Response); ok && resp.Error != nil {
		var we *jsonrpc.Error
		if errors.As(resp.Error, &we) {
			clean := *we
			clean.Message = c.t.sanitize(we.Message)
			msg = &jsonrpc.Response{ID: resp.ID, Error: &clean}
		}
	}
	encoded, err := jsonrpc.EncodeMessage(msg)
	if err != nil {
		return err
	}
	encoded = unescapeHTML(encoded)
	if len(encoded) > MaxLineBytes {
		// The hard outbound bound (protocol.messageLimit): nothing over 1 MiB
		// is ever written, and every replacement is measured again. The id and
		// any other member echoed from the client count (R-OI-outbound-bound).
		resp, ok := msg.(*jsonrpc.Response)
		if !ok {
			// A notification or request that is too large (a progress
			// notification with a huge progressToken) is dropped; it is not
			// an error of the connection.
			return nil
		}
		msg, encoded, err = c.fit(resp, encoded)
		if err != nil {
			return err
		}
	}
	if resp, ok := msg.(*jsonrpc.Response); ok && !resp.ID.IsValid() {
		// The SDK omits an absent id; JSON-RPC requires id null here.
		const head = `{"jsonrpc":"2.0",`
		if bytes.HasPrefix(encoded, []byte(head)) {
			encoded = append([]byte(head+`"id":null,`), encoded[len(head):]...)
		}
	}
	c.writeMu.Lock()
	defer c.writeMu.Unlock()
	_, err = c.t.Out.Write(append(encoded, '\n'))
	if resp, ok := msg.(*jsonrpc.Response); ok && c.t.Responded != nil && resp.ID.IsValid() {
		c.t.Responded(resp.ID)
	}
	return err
}

// fit replaces an oversize response: first a tool result that is made smaller
// with its id counted, then -32603 with the same id, and last -32600 with id
// null, which carries no client member and always fits.
func (c *conn) fit(resp *jsonrpc.Response, encoded []byte) (jsonrpc.Message, []byte, error) {
	try := func(r *jsonrpc.Response) ([]byte, bool, error) {
		b, err := jsonrpc.EncodeMessage(r)
		if err != nil {
			return nil, false, err
		}
		b = unescapeHTML(b)
		return b, len(b) <= MaxLineBytes, nil
	}
	if resp.Error == nil && len(resp.Result) > 0 && c.t.Shrink != nil {
		room := MaxLineBytes - (len(encoded) - len(resp.Result))
		if shrunk, ok := c.t.Shrink(resp.Result, room); ok {
			r := &jsonrpc.Response{ID: resp.ID, Result: shrunk}
			if b, fits, err := try(r); err != nil {
				return nil, nil, err
			} else if fits {
				return r, b, nil
			}
		}
	}
	data, _ := json.Marshal(map[string]string{"code": "internal_error"})
	internal := &jsonrpc.Response{ID: resp.ID, Error: &jsonrpc.Error{Code: -32603, Message: "the result is too large for one message", Data: data}}
	if b, fits, err := try(internal); err != nil {
		return nil, nil, err
	} else if fits {
		return internal, b, nil
	}
	data, _ = json.Marshal(map[string]string{"code": "invalid_input"})
	minimal := &jsonrpc.Response{Error: &jsonrpc.Error{Code: codeInvalidRequest, Message: "the request id is too large to be answered", Data: data}}
	b, _, err := try(minimal)
	return minimal, b, err
}

func (c *conn) Close() error {
	c.closeOnce.Do(func() { close(c.done) })
	return nil
}

func (c *conn) SessionID() string { return "" }

// unsupportedMethod is protocol.methods.unsupported.
func unsupportedMethod(method string) bool {
	return strings.HasPrefix(method, "prompts/") || strings.HasPrefix(method, "tasks/") ||
		method == "logging/setLevel" || method == "completion/complete" ||
		method == "resources/subscribe" || method == "resources/unsubscribe"
}

// unescapeHTML turns the \u003c, \u003e and \u0026 that the SDK encoder
// writes back into <, > and &, so that the message carries the bytes of the
// compact serialization (OI-015). It is the exact inverse: a backslash pair is
// skipped as a unit, so an escaped backslash before u003c is left alone.
func unescapeHTML(in []byte) []byte {
	if !bytes.Contains(in, []byte(`\u00`)) {
		return in
	}
	out := make([]byte, 0, len(in))
	for i := 0; i < len(in); i++ {
		if in[i] != '\\' || i+1 >= len(in) {
			out = append(out, in[i])
			continue
		}
		if in[i+1] == 'u' && i+5 < len(in) && in[i+2] == '0' && in[i+3] == '0' {
			switch string(in[i+4 : i+6]) {
			case "3c", "3C":
				out, i = append(out, '<'), i+5
				continue
			case "3e", "3E":
				out, i = append(out, '>'), i+5
				continue
			case "26":
				out, i = append(out, '&'), i+5
				continue
			}
		}
		out = append(out, in[i], in[i+1])
		i++
	}
	return out
}

// sanitize redacts an error message, drops control characters and cuts it to
// 512 characters, so that an echoed client value is neither secret nor large
// (OI-250, OI-255).
func (t *Transport) sanitize(message string) string {
	if t.Redact != nil {
		message = t.Redact(message)
	}
	message = strings.Map(func(r rune) rune {
		if r < 0x20 || r == 0x7f {
			return ' '
		}
		return r
	}, message)
	if runes := []rune(message); len(runes) > 512 {
		message = string(runes[:512])
	}
	return message
}
