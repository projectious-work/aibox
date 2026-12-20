package pdfserver

import (
	"bufio"
	"io"
	"net"
	"os"
	"path/filepath"
	"strings"
	"syscall"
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

// m9: the file that resolve() chose is opened without following a link and must be that same regular file.
func TestOpenResolvedRefusesASwap(t *testing.T) {
	dir := t.TempDir()
	a, b := filepath.Join(dir, "a.pdf"), filepath.Join(dir, "b.pdf")
	for _, p := range []string{a, b} {
		if err := os.WriteFile(p, []byte("%PDF-1.7\n"), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	want, _ := os.Lstat(a)
	if f, _, err := openResolved(a, want); err != nil {
		t.Fatalf("the file itself: %v", err)
	} else {
		f.Close()
	}
	if f, _, err := openResolved(b, want); err == nil { // another file than the one that was checked
		f.Close()
		t.Fatal("a swapped file was opened")
	}
	link := filepath.Join(dir, "l.pdf")
	if err := os.Symlink(b, link); err != nil {
		t.Fatal(err)
	}
	if f, _, err := openResolved(link, want); err == nil {
		f.Close()
		t.Fatal("a symbolic link was followed")
	}
	fifo := filepath.Join(dir, "p.pdf")
	if err := syscall.Mkfifo(fifo, 0o644); err != nil {
		t.Fatal(err)
	}
	fi, _ := os.Lstat(fifo)
	if f, _, err := openResolved(fifo, fi); err == nil {
		f.Close()
		t.Fatal("a FIFO was opened")
	}
}

func TestLogTextRemovesControls(t *testing.T) {
	got := logText("G\x1b]52;c;QQ\x07T\x9b31m\xff\x7f\u0085é", 200)
	for _, c := range []byte(got) {
		if c < 0x20 || c == 0x7f || c == 0x9b {
			t.Fatalf("control byte %#x in %q", c, got)
		}
	}
	if strings.ContainsRune(got, 0x85) || !strings.Contains(got, "é") {
		t.Fatalf("C1 kept or letters lost: %q", got)
	}
	if len(logText(strings.Repeat("a", 500), 16)) != 16 {
		t.Fatal("not cut")
	}
}

// F13 (filesystem.reads): the manifest is not read through a symbolic link at <root>/preview (the directory), as it is not
// read through a link at documents.json.
func TestManifestIsNotReadThroughALinkedPreviewDirectory(t *testing.T) {
	root := t.TempDir()
	other := t.TempDir()
	_ = os.MkdirAll(filepath.Join(root, "a"), 0o755)
	_ = os.WriteFile(filepath.Join(root, "a", "a.pdf"), []byte("%PDF-1.4\n%%EOF\n"), 0o644)
	_ = os.WriteFile(filepath.Join(other, "documents.json"), []byte(`{"schemaVersion":"aibox.preview-site/v1","preferred":"a","documents":[{"name":"a","pdf":"a/a.pdf"}]}`), 0o644)
	if err := os.Symlink(other, filepath.Join(root, "preview")); err != nil {
		t.Fatal(err)
	}
	s := New(root, nil, io.Discard)
	s.loadManifest()
	if len(s.man.Docs) != 0 {
		t.Fatalf("the manifest was read through the linked directory: %+v", s.man)
	}
	// control: the same manifest in a real directory is read
	_ = os.Remove(filepath.Join(root, "preview"))
	_ = os.MkdirAll(filepath.Join(root, "preview"), 0o755)
	b, _ := os.ReadFile(filepath.Join(other, "documents.json"))
	_ = os.WriteFile(filepath.Join(root, "preview", "documents.json"), b, 0o644)
	s.loadManifest()
	if len(s.man.Docs) != 1 {
		t.Fatalf("control: %+v", s.man)
	}
}
