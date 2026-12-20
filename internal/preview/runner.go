package preview

import (
	"bytes"
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"

	"github.com/projectious-work/aibox/internal/procctl"
)

// ErrInterrupted is returned where a signal ended the render (PV-234).
var ErrInterrupted = errors.New("interrupted")

// Options of a render.
type Options struct {
	Width, Height, Page int
	Mode                string
}

// RefusedError is returned for a path that cannot be rendered (exit 4).
type RefusedError struct {
	ID     string // file_not_found or not_regular_file
	Result *Result
}

func (e *RefusedError) Error() string { return e.ID }

// Runner renders files. All its dependencies are explicit so that tests can drive it.
type Runner struct {
	C      *Contract
	Getenv func(string) string
	Self   string // executable that provides `sandbox-exec`
	Now    func() time.Time
	Stderr io.Writer
	// Ctx ends the run on a signal (PV-234); nil: never.
	Ctx context.Context

	filterChecked bool
	filterOK      bool
}

// NewRunner returns a runner for the process environment.
func NewRunner(self string) *Runner {
	return &Runner{C: Load(), Getenv: os.Getenv, Self: self, Now: time.Now, Stderr: os.Stderr}
}

// FilterAvailable reports whether the socket filter can be installed (probed once, in a child process).
func (r *Runner) FilterAvailable() bool {
	if r.filterChecked {
		return r.filterOK
	}
	r.filterChecked = true
	if r.Self == "" {
		return false
	}
	cmd := exec.Command(r.Self, "sandbox-exec", "--probe")
	cmd.Env = SeamEnv("SECCOMP", Seam("SECCOMP"))
	r.filterOK = cmd.Run() == nil
	return r.filterOK
}

// PathList is the PATH of renderers.
func (r *Runner) pathList() string {
	if s := Seam("PATH"); s != "" {
		return s
	}
	return "/usr/local/bin:/usr/bin:/bin"
}

// LookPath finds a tool on the renderer PATH.
func (r *Runner) LookPath(tool string) (string, bool) {
	for _, d := range strings.Split(r.pathList(), ":") {
		if d == "" {
			continue
		}
		p := filepath.Join(d, tool)
		if fi, err := os.Stat(p); err == nil && fi.Mode().IsRegular() && fi.Mode()&0o111 != 0 {
			return p, true
		}
	}
	return "", false
}

func (r *Runner) env(root, renderDir string) []string {
	home, tmp := root+"/home", renderDir
	if root == "" {
		home, tmp = "/nonexistent", "/nonexistent"
	}
	return []string{"PATH=" + r.pathList(), "LANG=C.UTF-8", "LC_ALL=C.UTF-8", "HOME=" + home, "TMPDIR=" + tmp,
		"XDG_CACHE_HOME=" + home + "/.cache", "XDG_CONFIG_HOME=" + home + "/.config", "GIT_OPTIONAL_LOCKS=0"}
}

type capWriter struct {
	mu    sync.Mutex
	buf   bytes.Buffer
	limit int
	over  bool
	kill  func()
}

func (w *capWriter) setKill(f func()) { w.mu.Lock(); w.kill = f; w.mu.Unlock() }

func (w *capWriter) Write(p []byte) (int, error) {
	w.mu.Lock()
	defer w.mu.Unlock()
	if w.buf.Len()+len(p) > w.limit {
		w.over = true
		room := w.limit - w.buf.Len()
		if room > 0 {
			w.buf.Write(p[:room])
		}
		if w.kill != nil {
			w.kill()
		}
		return len(p), nil
	}
	return w.buf.Write(p)
}

// runTool starts a renderer under the sandbox and returns its stdout. outcome is one of "ok", "fail", "timeout".
func (r *Runner) runTool(argv []string, stdin []byte, root, renderDir string, timeout time.Duration, cpuSeconds int, limit int, filter bool, sink ...io.Writer) (out []byte, outcome string, truncated bool) {
	bin, ok := r.LookPath(argv[0])
	if !ok {
		return nil, "fail", false
	}
	args := []string{"sandbox-exec", "--cpu", strconv.Itoa(cpuSeconds)}
	if !filter {
		args = append(args, "--no-filter")
	}
	args = append(args, "--", bin)
	args = append(args, argv[1:]...)
	cmd := exec.Command(r.Self, args...)
	cmd.Env = r.env(root, renderDir)
	if v := Seam("SECCOMP"); v != "" {
		cmd.Env = append(cmd.Env, SeamEnv("SECCOMP", v)...)
	}
	if renderDir != "" {
		cmd.Dir = renderDir
	} else {
		cmd.Dir = "/"
	}
	if stdin != nil {
		cmd.Stdin = bytes.NewReader(stdin)
	}
	w := &capWriter{limit: limit}
	cmd.Stdout = w
	if len(sink) > 0 && sink[0] != nil {
		cmd.Stdout = sink[0]
	}
	cmd.Stderr = io.Discard
	o := procctl.RunLimited(cmd, procctl.Limit{Timeout: timeout, KillAfter: time.Second, Ctx: r.Ctx, Session: true, Pipes: time.Second,
		OnStart: func(pid int) { w.setKill(func() { _ = syscall.Kill(-pid, syscall.SIGKILL) }) }})
	switch {
	case o.StartErr != nil:
		return nil, "fail", false
	case o.TimedOut:
		return nil, "timeout", false
	case w.over:
		return w.buf.Bytes(), "ok", true
	case o.Err != nil || o.Interrupted:
		return nil, "fail", false
	}
	return w.buf.Bytes(), "ok", false
}

func readHead(path string, n int) ([]byte, os.FileInfo, error) {
	f, err := os.OpenFile(path, os.O_RDONLY|syscall.O_NONBLOCK, 0)
	if err != nil {
		return nil, nil, err
	}
	defer f.Close()
	fi, err := f.Stat()
	if err != nil {
		return nil, nil, err
	}
	if !fi.Mode().IsRegular() {
		return nil, fi, nil
	}
	buf := make([]byte, n)
	m, err := io.ReadFull(f, buf)
	if err != nil && !errors.Is(err, io.EOF) && !errors.Is(err, io.ErrUnexpectedEOF) {
		return nil, fi, err
	}
	return buf[:m], fi, nil
}

// Render renders a file or directory (PV-033 to PV-062). The text is the sanitized text of text and card kinds.
func (r *Runner) Render(path string, o Options) (Result, string, error) {
	start := r.Now()
	abs, err := filepath.Abs(path)
	if err != nil {
		return Result{}, "", &RefusedError{ID: "file_not_found"}
	}
	fi, err := os.Stat(abs)
	if err != nil {
		if errors.Is(err, syscall.ELOOP) {
			return r.refused(abs)
		}
		return Result{}, "", &RefusedError{ID: "file_not_found"}
	}
	kind := "file"
	switch {
	case fi.IsDir():
		kind = "directory"
	case !fi.Mode().IsRegular():
		return r.refused(abs)
	}
	var head []byte
	size := fi.Size()
	if kind == "file" {
		var hfi os.FileInfo
		head, hfi, err = readHead(abs, r.C.Classification.TextProbeBytes+4096)
		if err != nil {
			return Result{}, "", &RefusedError{ID: "file_not_found"}
		}
		if hfi != nil && !hfi.Mode().IsRegular() {
			return r.refused(abs)
		}
		size = hfi.Size()
		fi = hfi
	}
	if o.Width <= 0 {
		o.Width = 80
	}
	if o.Height <= 0 {
		o.Height = 24
	}
	if o.Page <= 0 {
		o.Page = 1
	}
	if o.Mode == "" {
		o.Mode = "auto"
	}
	cls := r.C.Classify(abs, head, kind)
	row := r.C.FormatByID(cls.Format)
	fs := map[[2]string]Finding{}
	add := func(id, tool string) {
		f := Finding{ID: id, Tool: tool}
		if id == "tool_missing" {
			f.Feature = r.C.ToolFeatures[tool]
		}
		fs[[2]string{id, tool}] = f
	}
	for _, f := range cls.Findings {
		add(f, "")
	}
	cache := OpenCache(CacheRoot(r.Getenv), r.Getenv("HOME"))
	if !cache.Available {
		add("cache_unavailable", "")
	} else {
		cache.Prune(r.C.Sandbox.Cache.Bounds.MaxBytes, r.C.Sandbox.Cache.Bounds.MaxEntries, r.Now())
	}
	filter := r.FilterAvailable()
	if !filter {
		add("sandbox_network_filter_unavailable", "")
	}
	mtime := fi.ModTime().UnixNano()
	key := CacheKey(abs, size, mtime, row.ID, o.Mode, o.Page, o.Width, o.Height)
	root, renderDir := "", ""
	renderID := NewRenderID()
	if cache.Available {
		root = cache.Root
		renderDir = filepath.Join(root, "tmp", renderID)
		// exclusive: an existing directory is an error, never shared (sandbox.renderId)
		if os.Mkdir(renderDir, 0o700) != nil || os.Mkdir(filepath.Join(renderDir, "empty"), 0o700) != nil {
			cache.Available = false
			root, renderDir = "", ""
			add("cache_unavailable", "")
		} else {
			defer os.RemoveAll(renderDir)
		}
	}
	ctx := FillContext{Path: abs, Cols: o.Width, Rows: o.Height, Page: o.Page, Key: key, RenderID: renderID, CacheRoot: root, SQL: r.C.SQLiteSchemaQuery}
	if root == "" {
		ctx.CacheRoot = "/nonexistent"
	}

	// A cached image entry answers without a renderer.
	if cache.Available {
		if res, ok := r.cachedImage(cache, key, abs, row, cls); ok {
			res.Timing = &Timing{ElapsedMs: r.Now().Sub(start).Milliseconds()}
			return res, "", nil
		}
	}

	var chain []Step
	for _, s := range row.Chain {
		if len(s.Modes) > 0 && !contains(s.Modes, o.Mode) {
			continue
		}
		chain = append(chain, s)
	}
	tooLarge := row.Bounds.MaxInputBytes > 0 && size > row.Bounds.MaxInputBytes
	if tooLarge {
		add("input_too_large", "")
	}
	res := Result{SchemaVersion: "aibox.preview-result/v1", Path: abs, Format: row.ID, Previewer: row.Previewer}
	var text string
	status, level := "", 0
	timeout := time.Duration(row.Bounds.TimeoutSeconds) * time.Second
	if timeout == 0 {
		timeout = 10 * time.Second
	}
	for i, st := range chain {
		if r.Ctx != nil && r.Ctx.Err() != nil {
			return Result{}, "", ErrInterrupted
		}
		b := st.Builtin
		if tooLarge && b != "text-head" && b != "card" {
			continue
		}
		if tooLarge && b == "text-head" && !row.TextLike {
			continue
		}
		switch b {
		case "yazi-dir":
			t, trunc := r.listDir(abs, row)
			if trunc {
				add("output_truncated", "")
			}
			status, text = "rendered", t
			res.Output = Output{Kind: "text", MediaType: "text/plain"}
		case "image-native":
			if o.Mode == "text" {
				continue
			}
			hd := head
			if len(hd) < PixelHeadBytes {
				if more, _, err := readHead(abs, PixelHeadBytes); err == nil {
					hd = more
				}
			}
			if px, ok := imagePixels(hd, cls.Extension); !ok || px > uint64(r.C.Limits.MaxPixels) {
				add("pixel_limit", "")
				continue
			}
			status = "rendered"
			res.Output = Output{Kind: "image", MediaType: "image/*", Path: abs, Bytes: &size}
		case "text-head":
			t, trunc := r.textHead(abs, row)
			if trunc {
				add("output_truncated", "")
			}
			status, text = "fallback", t
			res.Output = Output{Kind: "text", MediaType: "text/plain"}
		case "card":
			status, text = "card", r.card(abs, row, size, fs)
			res.Output = Output{Kind: "card", MediaType: "text/plain"}
		default:
			if st.Output == "png-file" && !cache.Available {
				continue // image kinds are the card without a cache (PV-056)
			}
			var missing []string
			for _, t := range append([]string{st.Tool}, pipeTool(st)...) {
				if _, ok := r.LookPath(t); !ok {
					missing = append(missing, t)
				}
			}
			if len(missing) > 0 {
				for _, t := range missing {
					add("tool_missing", t)
				}
				continue
			}
			argv := ctx.Fill(st.Argv)
			capBytes := row.Bounds.MaxOutputBytes
			var out []byte
			var oc string
			var trunc bool
			if st.Pipe != nil {
				out1, oc1, _ := r.runTool(argv, nil, root, renderDir, timeout, row.Bounds.TimeoutSeconds, 8<<20, filter)
				if oc1 != "ok" {
					out, oc = nil, oc1
				} else {
					out, oc, trunc = r.runTool(ctx.Fill(st.Pipe.Argv), out1, root, renderDir, timeout, row.Bounds.TimeoutSeconds, capBytes, filter)
				}
			} else {
				limit := capBytes
				if st.Output == "png-file" {
					limit = 1 << 20
				}
				out, oc, trunc = r.runTool(argv, nil, root, renderDir, timeout, row.Bounds.TimeoutSeconds, limit, filter)
			}
			if oc == "timeout" {
				add("timeout", st.Tool)
				continue
			}
			if oc != "ok" {
				add("tool_failed", st.Tool)
				continue
			}
			if st.Output == "png-file" {
				src := filepath.Join(renderDir, "out.png")
				png := ctx.CacheRoot + "/e/" + key + ".png"
				pfi, err := os.Lstat(src)
				if err != nil || !pfi.Mode().IsRegular() || pfi.Size() == 0 || pfi.Size() > r.C.Sandbox.OutputCaps.ImageBytes {
					add("tool_failed", st.Tool)
					continue
				}
				_ = os.Chmod(src, 0o600)
				// published by rename: a reader never sees a partial entry; parallel renders of one file all succeed
				if os.Rename(src, png) != nil {
					add("tool_failed", st.Tool)
					continue
				}
				sz := pfi.Size()
				res.Output = Output{Kind: "image", MediaType: "image/png", Path: png, Bytes: &sz}
			} else {
				class := st.Sanitize
				if st.Pipe != nil {
					class = st.Pipe.Sanitize
				}
				if class == "" {
					class = "data"
				}
				t, ct := CapText(Sanitize(out, class), row.Bounds.MaxLines, row.Bounds.MaxOutputBytes, r.C.Sandbox.OutputCaps.Columns)
				if trunc || ct {
					add("output_truncated", "")
				}
				text = t
				res.Output = Output{Kind: "text", MediaType: "text/plain"}
			}
			tool := st.Tool
			res.Tool = &tool
			if st.Pipe != nil {
				res.Argv = [][]string{argv, ctx.Fill(st.Pipe.Argv)}
			} else {
				res.Argv = argv
			}
			status = "rendered"
		}
		level = i
		break
	}
	if status != "card" {
		if level == 0 {
			status = "rendered"
		} else {
			status = "fallback"
		}
	}
	res.Status, res.FallbackLevel = status, level
	if res.Output.Kind == "text" || res.Output.Kind == "card" {
		res.Output.Text = text
	}
	res.Findings = SortFindings(fs)
	if res.Output.Kind == "card" || res.Output.Kind == "text" {
		// the card shows the findings of the final list
		if res.Output.Kind == "card" {
			res.Output.Text = r.card(abs, row, size, fs)
		}
	}
	if res.Output.Kind == "image" && res.Output.Path != abs && cache.Available {
		r.storeImage(cache, key, res)
	}
	res.Timing = &Timing{ElapsedMs: r.Now().Sub(start).Milliseconds()}
	return res, res.Output.Text, nil
}

func (r *Runner) refused(abs string) (Result, string, error) {
	res := Result{SchemaVersion: "aibox.preview-result/v1", Path: abs, Format: "binary", Status: "refused", Previewer: "aibox-preview",
		Output: Output{Kind: "card", MediaType: "text/plain"}, Findings: []Finding{{ID: "not_regular_file"}}}
	return res, "", &RefusedError{ID: "not_regular_file", Result: &res}
}

func (r *Runner) textHead(abs string, row *Format) (string, bool) {
	b, _, err := readHead(abs, row.Bounds.MaxOutputBytes+1)
	if err != nil {
		return "", false
	}
	cut := len(b) > row.Bounds.MaxOutputBytes
	t, ct := CapText(Sanitize(b, "data"), row.Bounds.MaxLines, row.Bounds.MaxOutputBytes, r.C.Sandbox.OutputCaps.Columns)
	return t, cut || ct
}

func (r *Runner) listDir(abs string, row *Format) (string, bool) {
	des, err := os.ReadDir(abs)
	if err != nil {
		return "", false
	}
	var names []string
	for _, de := range des {
		n := de.Name()
		if de.IsDir() {
			n += "/"
		}
		names = append(names, n)
	}
	sort.Strings(names)
	t, trunc := CapText(Sanitize([]byte(strings.Join(names, "\n")), "data"), row.Bounds.MaxLines, row.Bounds.MaxOutputBytes, r.C.Sandbox.OutputCaps.Columns)
	return t, trunc
}

// card builds the metadata card (PV-039): sanitized file name, format label, size, finding ids; no content is read.
func (r *Runner) card(abs string, row *Format, size int64, fs map[[2]string]Finding) string {
	var ids []string
	for _, f := range SortFindings(fs) {
		ids = append(ids, f.ID)
	}
	name := Sanitize([]byte(filepath.Base(abs)), "data")
	t, _ := CapText(fmt.Sprintf("%s\n%s, %d bytes\nfindings: %s\n", name, row.Label, size, strings.Join(ids, ", ")), 20, 4096, 200)
	return t
}

func (r *Runner) storeImage(c *Cache, key string, res Result) {
	res.Timing = nil
	b, err := json.Marshal(res)
	if err != nil {
		return
	}
	// a temporary name of its own (exclusive create), so that two writers of one key do not share a file
	f, err := os.CreateTemp(filepath.Join(c.Root, "e"), "."+key+".json.tmp-*")
	if err != nil {
		return
	}
	tmp := f.Name()
	_, werr := f.Write(b)
	if cerr := f.Close(); werr != nil || cerr != nil || os.Chmod(tmp, 0o600) != nil ||
		os.Rename(tmp, filepath.Join(c.Root, "e", key+".json")) != nil {
		_ = os.Remove(tmp)
	}
}

func (r *Runner) cachedImage(c *Cache, key, abs string, row *Format, cls Classification) (Result, bool) {
	b, err := os.ReadFile(filepath.Join(c.Root, "e", key+".json"))
	if err != nil {
		return Result{}, false
	}
	var res Result
	if json.Unmarshal(b, &res) != nil || res.Path != abs || res.Output.Kind != "image" {
		return Result{}, false
	}
	if fi, err := os.Stat(res.Output.Path); err != nil || !fi.Mode().IsRegular() {
		return Result{}, false
	}
	now := r.Now()
	_ = os.Chtimes(res.Output.Path, now, now)
	return res, true
}

// NewRenderID returns 32 lowercase hexadecimal characters from the system random source (sandbox.renderId).
func NewRenderID() string {
	var b [16]byte
	if _, err := rand.Read(b[:]); err != nil {
		panic("no system random source: " + err.Error())
	}
	return hex.EncodeToString(b[:])
}
