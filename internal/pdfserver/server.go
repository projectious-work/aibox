package pdfserver

import (
	"bufio"
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"syscall"
	"time"
	"unicode/utf8"
)

// Server serves one root directory.
type Server struct {
	Cfg     *Config
	Root    string
	Hosts   []string
	Log     io.Writer
	Poll    time.Duration // revision poll interval (250 ms)
	Keep    time.Duration // keepalive interval (15 s)
	mu      sync.RWMutex
	man     Manifest
	streams int32
	conns   int32
	stop    chan struct{}
	cmu     sync.Mutex
	active  map[net.Conn]bool // true while the connection carries an event stream
	wg      sync.WaitGroup
}

// New creates a server; call Serve.
func New(root string, hosts []string, logw io.Writer) *Server {
	abs, err := filepath.EvalSymlinks(root)
	if err != nil {
		abs = root
	}
	return &Server{Cfg: LoadConfig(), Root: abs, Hosts: hosts, Log: logw, Poll: 250 * time.Millisecond, Keep: 15 * time.Second, stop: make(chan struct{}), active: map[net.Conn]bool{}}
}

var pdfPathRe = regexp.MustCompile(`^(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+\.pdf$`)

// loadManifest reads <root>/preview/documents.json (at most 65536 bytes) and keeps the last valid one.
func (s *Server) loadManifest() {
	// a regular file that is not reached through a symbolic link, opened without blocking (PV-236, M12)
	// the directory <root>/preview is opened without following a link too (F13), the file relative to it
	var f *os.File
	dfd, err := syscall.Open(filepath.Join(s.Root, "preview"), syscall.O_RDONLY|syscall.O_DIRECTORY|syscall.O_NOFOLLOW|syscall.O_CLOEXEC, 0)
	if err == nil {
		fd, oerr := syscall.Openat(dfd, "documents.json", syscall.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK|syscall.O_CLOEXEC, 0)
		_ = syscall.Close(dfd)
		err = oerr
		if oerr == nil {
			f = os.NewFile(uintptr(fd), "documents.json")
		}
	}
	if err == nil {
		if fi, serr := f.Stat(); serr != nil || !fi.Mode().IsRegular() {
			f.Close()
			err = os.ErrInvalid
		}
	}
	if err != nil {
		s.mu.Lock()
		s.man = Manifest{}
		s.mu.Unlock()
		return
	}
	defer f.Close()
	data, _ := io.ReadAll(io.LimitReader(f, 65537))
	if len(data) > 65536 {
		return
	}
	var raw struct {
		SchemaVersion string  `json:"schemaVersion"`
		Preferred     *string `json:"preferred"`
		Documents     []struct {
			Name string `json:"name"`
			PDF  string `json:"pdf"`
		} `json:"documents"`
	}
	if json.Unmarshal(data, &raw) != nil || raw.SchemaVersion != "aibox.preview-site/v1" || len(raw.Documents) > 32 {
		return
	}
	m := Manifest{}
	if raw.Preferred != nil {
		m.Preferred = *raw.Preferred
	}
	for _, d := range raw.Documents {
		if !nameRe.MatchString(d.Name) {
			return
		}
		// filesystem.reads: a path that is not relative, holds `..` or leaves the pattern makes that document not_built;
		// it is never opened (the other documents stay served).
		pdf := d.PDF
		if len(pdf) > 256 || !pdfPathRe.MatchString(pdf) || strings.Contains(pdf, "..") || strings.Contains(pdf, "//") || strings.HasPrefix(pdf, "/") {
			pdf = ""
		}
		m.Docs = append(m.Docs, Doc{d.Name, pdf})
	}
	s.mu.Lock()
	s.man = m
	s.mu.Unlock()
}

func (s *Server) manifest() Manifest {
	s.mu.RLock()
	defer s.mu.RUnlock()
	return s.man
}

// resolve returns the real path of a manifest PDF inside the root, or "" (PV-179).
func (s *Server) resolve(rel string) (string, os.FileInfo) {
	if rel == "" {
		return "", nil
	}
	p, err := filepath.EvalSymlinks(filepath.Join(s.Root, rel))
	if err != nil || !strings.HasPrefix(p, s.Root+string(filepath.Separator)) {
		return "", nil
	}
	fi, err := os.Stat(p)
	if err != nil || !fi.Mode().IsRegular() {
		return "", nil
	}
	return p, fi
}

func (s *Server) file(rel string) File {
	if rel == "" {
		return File{Kind: "missing"}
	}
	p, fi := s.resolve(rel)
	if p == "" {
		if q, err := filepath.EvalSymlinks(filepath.Join(s.Root, rel)); err == nil && !strings.HasPrefix(q, s.Root+string(filepath.Separator)) {
			return File{Kind: "link-out"}
		}
		return File{Kind: "missing"}
	}
	f, st, err := openResolved(p, fi)
	if err != nil {
		return File{Kind: "missing"}
	}
	defer f.Close()
	fi = st
	head := make([]byte, 5)
	if n, _ := io.ReadFull(f, head); n < 5 || string(head) != "%PDF-" {
		return File{Kind: "nonpdf", Size: fi.Size()}
	}
	return File{Kind: "pdf", Size: fi.Size()}
}

// Revision is (mtime_ns XOR (size << 17)) AND (2^53 - 1), 0 where the PDF does not exist.
func (s *Server) revision(rel string) uint64 {
	_, fi := s.resolve(rel)
	if fi == nil {
		return 0
	}
	return (uint64(fi.ModTime().UnixNano()) ^ (uint64(fi.Size()) << 17)) & (1<<53 - 1)
}

// Serve accepts connections until Stop; it returns after in-flight responses finish (at most 5 s).
func (s *Server) Serve(l net.Listener) error {
	s.loadManifest()
	go func() {
		t := time.NewTicker(2 * time.Second)
		defer t.Stop()
		for {
			select {
			case <-t.C:
				s.loadManifest()
			case <-s.stop:
				return
			}
		}
	}()
	for {
		c, err := l.Accept()
		if err != nil {
			select {
			case <-s.stop:
				return nil
			default:
				return err
			}
		}
		if int(atomic.LoadInt32(&s.conns)) >= s.Cfg.Limits.MaxConnections {
			_ = c.Close()
			continue
		}
		atomic.AddInt32(&s.conns, 1)
		s.wg.Add(1)
		go func() {
			defer s.wg.Done()
			defer atomic.AddInt32(&s.conns, -1)
			s.handle(c)
		}()
	}
}

// Stop ends the server: event streams get `event: stopping`, in-flight responses finish for at most 5 s.
func (s *Server) Stop(l net.Listener) {
	select {
	case <-s.stop:
		return
	default:
	}
	close(s.stop)
	_ = l.Close()
	s.cmu.Lock()
	for c, streaming := range s.active {
		if !streaming {
			_ = c.SetReadDeadline(time.Now())
		}
	}
	s.cmu.Unlock()
	done := make(chan struct{})
	go func() { s.wg.Wait(); close(done) }()
	select {
	case <-done:
	case <-time.After(5 * time.Second):
	}
}

func (s *Server) logf(method, target string, status, n int) {
	if s.Log == nil {
		return
	}
	if i := strings.Index(target, "?"); i >= 0 {
		target = target[:i]
	}
	fmt.Fprintf(s.Log, "%s %s %d %d\n", logText(method, 16), logText(target, 200), status, n)
}

// logText makes client-controlled text safe for a log that a terminal may show (sandbox.sanitizer.paths): every
// C0 control, DEL, C1 code point (also the single byte 0x9b) and invalid UTF-8 byte becomes `?`; the text is cut.
func logText(s string, max int) string {
	if len(s) > max {
		s = s[:max]
	}
	var b strings.Builder
	for i := 0; i < len(s); {
		r, n := utf8.DecodeRuneInString(s[i:])
		if r == utf8.RuneError && n <= 1 || r < 0x20 || (r >= 0x7f && r <= 0x9f) {
			b.WriteByte('?')
		} else {
			b.WriteString(s[i : i+n])
		}
		i += n
	}
	return b.String()
}

// openResolved opens the file that resolve() chose, without following a link and without blocking, and requires it
// to be that same regular file (m9: no swap between the check and the open).
func openResolved(p string, want os.FileInfo) (*os.File, os.FileInfo, error) {
	f, err := os.OpenFile(p, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
	if err != nil {
		return nil, nil, err
	}
	st, err := f.Stat()
	if err != nil || !st.Mode().IsRegular() || !os.SameFile(want, st) {
		f.Close()
		return nil, nil, os.ErrInvalid
	}
	return f, st, nil
}

type reqErr struct{ bad bool }

// readRequest reads one request head within the header budget.
func (s *Server) readRequest(r *bufio.Reader) (Request, bool, error) {
	var req Request
	budget := s.Cfg.Limits.MaxHeaderBytes
	line := func() (string, error) {
		var buf []byte
		for {
			chunk, err := r.ReadSlice('\n')
			buf = append(buf, chunk...)
			if len(buf) > budget {
				return "", errTooBig
			}
			if err == nil {
				break
			}
			if err != bufio.ErrBufferFull {
				return "", err
			}
		}
		budget -= len(buf)
		return strings.TrimRight(string(buf), "\r\n"), nil
	}
	first, err := line()
	if err != nil {
		return req, false, err
	}
	parts := strings.Split(first, " ")
	if len(parts) != 3 || !strings.HasPrefix(parts[2], "HTTP/1.") {
		return req, true, nil
	}
	req.Method, req.Target = parts[0], parts[1]
	for {
		l, err := line()
		if err != nil {
			return req, false, err
		}
		if l == "" {
			break
		}
		i := strings.Index(l, ":")
		if i <= 0 {
			return req, true, nil
		}
		k, v := l[:i], strings.TrimSpace(l[i+1:])
		req.Headers = append(req.Headers, [2]string{k, v})
		switch strings.ToLower(k) {
		case "transfer-encoding":
			req.Body = true
		case "content-length":
			if n, err := strconv.Atoi(v); err != nil || n > 0 {
				req.Body = true
			}
		}
	}
	return req, false, nil
}

var errTooBig = fmt.Errorf("header too large")

func (s *Server) handle(c net.Conn) {
	s.cmu.Lock()
	s.active[c] = false
	s.cmu.Unlock()
	defer func() {
		s.cmu.Lock()
		delete(s.active, c)
		s.cmu.Unlock()
		_ = c.Close()
	}()
	r := bufio.NewReaderSize(c, 4096)
	first := true
	for {
		to := s.Cfg.Limits.IdleTimeoutSeconds
		if first {
			to = s.Cfg.Limits.ReadHeaderTimeoutSeconds
		}
		_ = c.SetReadDeadline(time.Now().Add(time.Duration(to) * time.Second))
		first = false
		req, malformed, err := s.readRequest(r)
		if err != nil {
			if err == errTooBig {
				s.writeDecision(c, "GET", "-", s.Cfg.fail(400, "bad_request", ""), nil, true)
			}
			return
		}
		select {
		case <-s.stop:
			return
		default:
		}
		_ = c.SetReadDeadline(time.Time{})
		_ = c.SetWriteDeadline(time.Now().Add(30 * time.Second))
		if malformed {
			s.writeDecision(c, "GET", "-", s.Cfg.fail(400, "bad_request", ""), nil, true)
			return
		}
		keep := s.respond(c, req)
		if !keep {
			return
		}
	}
}

func (s *Server) writeDecision(c net.Conn, method, target string, d Decision, body []byte, closeConn bool) {
	var b []byte
	if body != nil {
		b = body
	} else if d.Body != nil {
		b, _ = json.Marshal(d.Body)
	}
	s.writeHead(c, d, len(b), closeConn)
	if method != "HEAD" {
		_, _ = c.Write(b)
	}
	s.logf(method, target, d.Status, len(b))
}

var statusText = map[int]string{200: "OK", 206: "Partial Content", 400: "Bad Request", 403: "Forbidden", 404: "Not Found", 405: "Method Not Allowed", 503: "Service Unavailable"}

func (s *Server) writeHead(c net.Conn, d Decision, n int, closeConn bool) {
	var b bytes.Buffer
	fmt.Fprintf(&b, "HTTP/1.1 %d %s\r\n", d.Status, statusText[d.Status])
	for _, k := range SortedKeys(d.Headers) {
		fmt.Fprintf(&b, "%s: %s\r\n", k, d.Headers[k])
	}
	fmt.Fprintf(&b, "Content-Type: %s\r\n", d.Type)
	if n >= 0 {
		fmt.Fprintf(&b, "Content-Length: %d\r\n", n)
	}
	if closeConn {
		b.WriteString("Connection: close\r\n")
	}
	b.WriteString("\r\n")
	_, _ = c.Write(b.Bytes())
}

// respond answers one request and reports whether the connection may be kept.
func (s *Server) respond(c net.Conn, req Request) bool {
	man := s.manifest()
	env := Env{Manifest: man, AllowedHosts: s.Hosts, OpenStreams: int(atomic.LoadInt32(&s.streams)), File: s.file}
	d := s.Cfg.Decide(req, env)
	keep := true
	for _, h := range req.Headers {
		if strings.EqualFold(h[0], "connection") && strings.EqualFold(strings.TrimSpace(h[1]), "close") {
			keep = false
		}
	}
	if d.Status != 200 && d.Status != 206 {
		if d.Status == 400 {
			keep = false
		}
		s.writeDecision(c, req.Method, req.Target, d, nil, !keep)
		return keep
	}
	v := d.View
	switch {
	case v == "" && d.Body != nil: // /health
		s.writeDecision(c, req.Method, req.Target, d, nil, !keep)
	case v == "index":
		var names []string
		for _, x := range man.Docs {
			names = append(names, x.Name)
		}
		s.writeDecision(c, req.Method, req.Target, d, []byte(IndexPage(names)), !keep)
	case strings.HasPrefix(v, "viewer:"):
		s.writeDecision(c, req.Method, req.Target, d, []byte(ViewerPage(v[7:], len(man.Docs) > 1)), !keep)
	case v == "asset":
		body := viewerCSS
		if strings.HasSuffix(strings.SplitN(req.Target, "?", 2)[0], ".js") {
			body = viewerJS
		}
		s.writeDecision(c, req.Method, req.Target, d, []byte(body), !keep)
	case strings.HasPrefix(v, "pdf:"):
		return s.sendPDF(c, req, d, man, v[4:], keep)
	case strings.HasPrefix(v, "events:"):
		s.stream(c, req, d, man, v[7:])
		return false
	}
	return keep
}

var singleRange = regexp.MustCompile(`^bytes=(\d*)-(\d*)$`)

func (s *Server) sendPDF(c net.Conn, req Request, d Decision, man Manifest, name string, keep bool) bool {
	doc, _ := man.find(name)
	p, fi := s.resolve(doc.PDF)
	var f *os.File
	var err error
	if p != "" {
		f, fi, err = openResolved(p, fi)
	}
	if p == "" || err != nil {
		s.writeDecision(c, req.Method, req.Target, s.Cfg.fail(404, "not_built", ""), nil, !keep)
		return keep
	}
	defer f.Close()
	size := fi.Size()
	start, end, status := int64(0), size-1, 200
	for _, h := range req.Headers {
		if !strings.EqualFold(h[0], "range") {
			continue
		}
		m := singleRange.FindStringSubmatch(h[1])
		if m == nil || h[1] == "bytes=-" {
			break
		}
		a, b := m[1], m[2]
		var lo, hi int64
		switch {
		case a == "": // suffix
			n, _ := strconv.ParseInt(b, 10, 64)
			if n <= 0 {
				continue
			}
			lo, hi = size-n, size-1
			if lo < 0 {
				lo = 0
			}
		default:
			lo, _ = strconv.ParseInt(a, 10, 64)
			hi = size - 1
			if b != "" {
				hi, _ = strconv.ParseInt(b, 10, 64)
			}
			if hi >= size {
				hi = size - 1
			}
		}
		if lo > hi || lo >= size {
			break // unsatisfiable: ignored, the whole file is sent
		}
		start, end, status = lo, hi, 206
	}
	d.Status = status
	d.Headers["Accept-Ranges"] = "bytes"
	if status == 206 {
		d.Headers["Content-Range"] = fmt.Sprintf("bytes %d-%d/%d", start, end, size)
	}
	n := end - start + 1
	if size == 0 {
		n = 0
	}
	_ = c.SetWriteDeadline(time.Now().Add(time.Duration(s.Cfg.Limits.WriteTimeoutSecondsPdf) * time.Second))
	s.writeHead(c, d, int(n), !keep)
	sent := 0
	if req.Method != "HEAD" {
		w, _ := io.Copy(c, io.NewSectionReader(f, start, n))
		sent = int(w)
	}
	s.logf(req.Method, req.Target, status, sent)
	return keep
}

func (s *Server) stream(c net.Conn, req Request, d Decision, man Manifest, name string) {
	doc, _ := man.find(name)
	atomic.AddInt32(&s.streams, 1)
	defer atomic.AddInt32(&s.streams, -1)
	s.cmu.Lock()
	s.active[c] = true
	s.cmu.Unlock()
	d.Headers["Cache-Control"] = "no-store"
	_ = c.SetWriteDeadline(time.Time{})
	s.writeHead(c, d, -1, true)
	s.logf(req.Method, req.Target, 200, 0)
	poll, keep := time.NewTicker(s.Poll), time.NewTicker(s.Keep)
	defer poll.Stop()
	defer keep.Stop()
	closed := make(chan struct{})
	go func() { // a client that closes ends the stream
		buf := make([]byte, 64)
		for {
			if _, err := c.Read(buf); err != nil {
				close(closed)
				return
			}
		}
	}()
	announced := s.revision(doc.PDF)
	last, stable := announced, 1
	write := func(text string) bool {
		_ = c.SetWriteDeadline(time.Now().Add(10 * time.Second))
		_, err := io.WriteString(c, text)
		return err == nil
	}
	for {
		select {
		case <-s.stop:
			write("event: stopping\ndata: \n\n")
			return
		case <-closed:
			return
		case <-keep.C:
			if !write(": keepalive\n\n") {
				return
			}
		case <-poll.C:
			cur := s.revision(doc.PDF)
			if cur == last {
				stable++
			} else {
				last, stable = cur, 1
			}
			if stable >= 2 && last != announced {
				announced = last
				if !write("event: revision\ndata: " + strconv.FormatUint(last, 10) + "\n\n") {
					return
				}
			}
		}
	}
}
