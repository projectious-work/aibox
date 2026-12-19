package pdfserver

import (
	"bufio"
	"io"
	"net"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func startServer(t *testing.T) (*Server, net.Listener, string) {
	root := t.TempDir()
	_ = os.MkdirAll(filepath.Join(root, "preview"), 0o755)
	_ = os.MkdirAll(filepath.Join(root, "a"), 0o755)
	_ = os.WriteFile(filepath.Join(root, "preview", "documents.json"), []byte(`{"schemaVersion":"aibox.preview-site/v1","preferred":"a","documents":[{"name":"a","pdf":"a/a.pdf"}]}`), 0o644)
	_ = os.WriteFile(filepath.Join(root, "a", "a.pdf"), []byte("%PDF-1.4\n0123456789\n%%EOF\n"), 0o644)
	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	s := New(root, nil, io.Discard)
	s.Poll = 20 * time.Millisecond
	go func() { _ = s.Serve(l) }()
	t.Cleanup(func() { s.Stop(l) })
	return s, l, root
}

func raw(t *testing.T, l net.Listener, req string) string {
	c, err := net.Dial("tcp", l.Addr().String())
	if err != nil {
		t.Fatal(err)
	}
	defer c.Close()
	_ = c.SetDeadline(time.Now().Add(3 * time.Second))
	_, _ = io.WriteString(c, req)
	b, _ := io.ReadAll(c)
	return string(b)
}

func TestLiveRoutes(t *testing.T) {
	_, l, _ := startServer(t)
	r := raw(t, l, "GET /health HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
	if !strings.HasPrefix(r, "HTTP/1.1 200") || !strings.HasSuffix(r, `{"status":"ok"}`) {
		t.Fatalf("health: %q", r)
	}
	r = raw(t, l, "GET /document.pdf HTTP/1.1\r\nHost: localhost\r\nRange: bytes=0-4\r\nConnection: close\r\n\r\n")
	if !strings.HasPrefix(r, "HTTP/1.1 206") || !strings.HasSuffix(r, "%PDF-") || !strings.Contains(r, "Content-Range: bytes 0-4/") {
		t.Fatalf("range: %q", r)
	}
	if r = raw(t, l, "GET /health HTTP/1.1\r\nHost: localhost\r\nHost: evil\r\n\r\n"); !strings.HasPrefix(r, "HTTP/1.1 400") {
		t.Fatalf("two hosts: %q", r)
	}
	if r = raw(t, l, "GET /health HTTP/1.1\r\nHost: evil.example\r\nConnection: close\r\n\r\n"); !strings.HasPrefix(r, "HTTP/1.1 403") {
		t.Fatalf("host: %q", r)
	}
	if r = raw(t, l, "POST /health HTTP/1.1\r\nHost: localhost\r\nContent-Length: 3\r\n\r\nabc"); !strings.HasPrefix(r, "HTTP/1.1 400") {
		t.Fatalf("body: %q", r)
	}
	for _, h := range []string{"Server:", "Set-Cookie:", "Access-Control-Allow-Origin:"} {
		if strings.Contains(raw(t, l, "GET / HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n"), h) {
			t.Errorf("header %s present", h)
		}
	}
}

func TestLiveEventsAnnounceOnlyStableRevisions(t *testing.T) {
	_, l, root := startServer(t)
	c, _ := net.Dial("tcp", l.Addr().String())
	defer c.Close()
	_, _ = io.WriteString(c, "GET /events HTTP/1.1\r\nHost: localhost\r\n\r\n")
	br := bufio.NewReader(c)
	_ = c.SetDeadline(time.Now().Add(3 * time.Second))
	for {
		line, err := br.ReadString('\n')
		if err != nil {
			t.Fatal(err)
		}
		if line == "\r\n" {
			break
		}
	}
	time.Sleep(100 * time.Millisecond)
	_ = os.WriteFile(filepath.Join(root, "a", "a.pdf"), []byte("%PDF-1.5\nchanged content\n%%EOF\n"), 0o644)
	var got []string
	for len(got) < 2 {
		line, err := br.ReadString('\n')
		if err != nil {
			t.Fatalf("no revision event: %v (%v)", err, got)
		}
		got = append(got, strings.TrimSpace(line))
	}
	if got[0] != "event: revision" || !strings.HasPrefix(got[1], "data: ") {
		t.Fatalf("events: %v", got)
	}
}
