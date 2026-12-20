package preview

import (
	"bytes"
	"context"
	"fmt"
	"io"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"syscall"
	"time"
	"unicode/utf8"
)

// ExitError carries an exit code and a message for standard error.
type ExitError struct {
	Code int
	Msg  string
}

func (e *ExitError) Error() string { return e.Msg }

var viewAliases = map[string]string{"md": "markdown", "rst": "markdown", "rich": "markdown", "ipynb": "json", "text": "code", "txt": "code", "img": "image"}

// ViewModes are the modes of `aibox-preview view` (viewers.view.modes).
var ViewModes = []string{"auto", "markdown", "json", "code", "pdf", "image"}

func envInt(get func(string) string, name string, def int) int {
	if n, err := strconv.Atoi(get(name)); err == nil && n > 0 {
		return n
	}
	return def
}

// View implements `aibox-preview view [MODE] FILE` (PV-110). Output is sanitized and goes through the pager.
func (r *Runner) View(args []string, stdout, stderr io.Writer) error {
	mode := "auto"
	if len(args) == 2 {
		mode, args = args[0], args[1:]
		if a, ok := viewAliases[mode]; ok {
			mode = a
		}
		if !contains(ViewModes, mode) {
			return &ExitError{2, "usage: aibox-preview view [auto|markdown|json|code|pdf|image] FILE"}
		}
	}
	if len(args) != 1 {
		return &ExitError{2, "usage: aibox-preview view [MODE] FILE"}
	}
	abs, err := filepath.Abs(args[0])
	if err != nil {
		return &ExitError{4, "file_not_found"}
	}
	if st, err := os.Stat(abs); err == nil && !st.Mode().IsRegular() { // a FIFO is not opened at all (m7)
		return &ExitError{4, "not_regular_file"}
	}
	head, fi, err := readHead(abs, r.C.Classification.TextProbeBytes+4096)
	if err != nil || fi == nil {
		return &ExitError{4, "file_not_found"}
	}
	if !fi.Mode().IsRegular() {
		return &ExitError{4, "not_regular_file"}
	}
	cls := r.C.Classify(abs, head, "file")
	if mode == "auto" {
		switch cls.Format {
		case "markdown", "rst":
			mode = "markdown"
		case "json", "ipynb":
			mode = "json"
		case "image":
			mode = "image"
		case "pdf":
			mode = "pdf"
		default:
			mode = "code"
		}
	}
	if mode == "pdf" {
		return r.Watch([]string{abs, "--once"}, stdout, stderr)
	}
	cache := OpenCache(CacheRoot(r.Getenv), r.Getenv("HOME"))
	root, dir := "", ""
	if cache.Available {
		root = cache.Root
		dir = filepath.Join(root, "tmp", fmt.Sprintf("view-%d", os.Getpid()))
		_ = os.MkdirAll(dir, 0o700)
		defer os.RemoveAll(dir)
	}
	filter := r.FilterAvailable()
	cols := envInt(r.Getenv, "COLUMNS", 100)
	lines := envInt(r.Getenv, "LINES", 30)
	bat := func(lang string) []string {
		a := []string{"bat", "--theme=ansi", "--paging=never", "--style=full", "--color=always"}
		if lang != "" {
			a = append(a, "--language="+lang)
		}
		return append(a, abs)
	}
	var chains [][]string
	switch mode {
	case "markdown":
		chains = [][]string{{"glow", "-s", "dark", "-w", strconv.Itoa(cols), abs}, bat("md")}
	case "json":
		chains = [][]string{bat("json")}
	case "code":
		chains = [][]string{bat("")}
	case "image":
		chains = [][]string{{"chafa", "--animate=off", "--colors=truecolor", fmt.Sprintf("--size=%dx%d", cols, lines), abs}}
	}
	const viewCap = 8 << 20
	var text string
	done := false
	for _, argv := range chains {
		if _, ok := r.LookPath(argv[0]); !ok {
			continue
		}
		out, oc, _ := r.runTool(argv, nil, root, dir, 30*time.Second, 30, viewCap, filter)
		if oc == "ok" && len(out) > 0 {
			text, done = Sanitize(out, "sgr"), true
			break
		}
	}
	if !done {
		if mode == "image" {
			text = Sanitize([]byte(fmt.Sprintf("%s\n%d bytes\n", filepath.Base(abs), fi.Size())), "data")
		} else {
			b, _, _ := readHead(abs, viewCap)
			text = Sanitize(b, "data")
		}
	}
	return r.page(text, stdout, stderr)
}

func (r *Runner) page(text string, stdout, stderr io.Writer) error {
	if r.Ctx != nil && r.Ctx.Err() != nil { // stopped by a signal: nothing is shown
		return nil
	}
	pager := r.Getenv("PAGER")
	if pager == "" {
		pager = "less"
	}
	fields := strings.Fields(pager)
	bin, ok := r.LookPath(fields[0])
	if !ok {
		if p, err := exec.LookPath(fields[0]); err == nil {
			bin, ok = p, true
		}
	}
	if !ok {
		_, err := io.WriteString(stdout, text)
		return err
	}
	argv := fields[1:]
	if filepath.Base(fields[0]) == "less" {
		argv = append(argv, "-R")
		var help bytes.Buffer
		h := exec.Command(bin, "--help")
		h.Stdout, h.Stdin = &help, nil
		_ = h.Run()
		if bytes.Contains(help.Bytes(), []byte("--mouse")) {
			argv = append(argv, "--mouse", "--wheel-lines=3")
		}
	}
	cmd := exec.Command(bin, argv...)
	cmd.Stdin = strings.NewReader(text)
	cmd.Stdout, cmd.Stderr = stdout, stderr
	if f, ok := stdout.(*os.File); ok {
		cmd.Stdout = f
	}
	if err := cmd.Start(); err != nil {
		_, werr := io.WriteString(stdout, text)
		return werr
	}
	// a signal of the helper ends the pager too (PV-234): `view` is a foreground command of the terminal
	stopped := make(chan struct{})
	if r.Ctx != nil {
		go func() {
			select {
			case <-r.Ctx.Done():
				_ = cmd.Process.Signal(syscall.SIGTERM)
			case <-stopped:
			}
		}()
	}
	err := cmd.Wait()
	close(stopped)
	if err != nil {
		if _, isExit := err.(*exec.ExitError); !isExit {
			_, werr := io.WriteString(stdout, text)
			return werr
		}
	}
	return nil
}

type watchSpec struct {
	tools []string
	argv  func(file, out string, page int) []string
}

func (r *Runner) watchFormats() map[string]watchSpec {
	return map[string]watchSpec{
		"pdf": {[]string{"mutool", "timg"}, func(f, o string, p int) []string {
			return []string{"mutool", "draw", "-q", "-r", "144", "-o", o, f, strconv.Itoa(p)}
		}},
		"svg": {[]string{"resvg", "timg"}, func(f, o string, p int) []string { return []string{"resvg", f, o} }},
		"eps": {[]string{"gs", "timg"}, func(f, o string, p int) []string {
			return []string{"gs", "-q", "-dSAFER", "-dNOPAUSE", "-dBATCH", "-dEPSCrop", "-sDEVICE=png16m", "-r150", "-sOutputFile=" + o, f}
		}},
	}
}

// Watch implements `aibox-preview watch FILE [--page N] [--once]` (PV-111, PV-112).
func (r *Runner) Watch(args []string, stdout, stderr io.Writer) error {
	page, once := 1, false
	var file string
	for i := 0; i < len(args); i++ {
		switch a := args[i]; {
		case a == "--once":
			once = true
		case a == "--page" && i+1 < len(args):
			n, err := strconv.Atoi(args[i+1])
			if err != nil || n < 1 || n > r.C.Limits.MaxPage {
				return &ExitError{2, "usage: --page N with N from 1 to 100000"}
			}
			page = n
			i++
		case strings.HasPrefix(a, "-"):
			return &ExitError{2, "usage: aibox-preview watch FILE [--page N] [--once]"}
		case file == "":
			file = a
		default:
			return &ExitError{2, "usage: aibox-preview watch FILE [--page N] [--once]"}
		}
	}
	if file == "" {
		return &ExitError{2, "usage: aibox-preview watch FILE [--page N] [--once]"}
	}
	abs, _ := filepath.Abs(file)
	fi, err := os.Stat(abs)
	if err != nil {
		return &ExitError{4, "file_not_found"}
	}
	if !fi.Mode().IsRegular() {
		return &ExitError{4, "not_regular_file"}
	}
	head, _, _ := readHead(abs, 4096)
	cls := r.C.Classify(abs, head, "file")
	spec, ok := r.watchFormats()[cls.Format]
	if !ok {
		return &ExitError{2, "watch renders PDF, SVG and EPS files only"}
	}
	var missing []string
	for _, t := range spec.tools {
		if _, ok := r.LookPath(t); !ok {
			missing = append(missing, fmt.Sprintf("%s (Feature %s)", t, *r.C.ToolFeatures[t]))
		}
	}
	if len(missing) > 0 {
		return &ExitError{3, "missing tools: " + strings.Join(missing, ", ") + "; select these Features in the definition"}
	}
	cache := OpenCache(CacheRoot(r.Getenv), r.Getenv("HOME"))
	root, dir := "", ""
	if cache.Available {
		root = cache.Root
		dir = filepath.Join(root, "tmp", fmt.Sprintf("watch-%d", os.Getpid()))
	} else {
		d, err := os.MkdirTemp("", "aibox-watch-")
		if err != nil {
			return &ExitError{1, "cache_unavailable"}
		}
		dir = d
	}
	_ = os.MkdirAll(dir, 0o700)
	cleanup := func() { _ = os.RemoveAll(dir) }
	defer cleanup()
	sig := make(chan os.Signal, 1)
	signal.Notify(sig, syscall.SIGINT, syscall.SIGTERM, syscall.SIGHUP)
	defer signal.Stop(sig)
	// a signal during a render stops the renderer at once (m4, PV-234), not after its time limit
	parent := r.Ctx
	if parent == nil {
		parent = context.Background()
	}
	ctx, cancelCtx := context.WithCancel(parent)
	defer cancelCtx()
	go func() {
		select {
		case <-sig:
			cancelCtx()
		case <-ctx.Done():
		}
	}()
	prevCtx := r.Ctx
	r.Ctx = ctx
	defer func() { r.Ctx = prevCtx }()
	filter := r.FilterAvailable()
	out := filepath.Join(dir, "frame.png")
	render := func() bool {
		_ = os.MkdirAll(dir, 0o700) // another render may have pruned an old directory below tmp/ (cache pruning)
		_ = os.Remove(out)
		_, oc, _ := r.runTool(spec.argv(abs, out, page), nil, root, dir, 20*time.Second, 20, 1<<20, filter)
		if oc != "ok" {
			return false
		}
		if _, err := os.Stat(out); err != nil {
			return false
		}
		_, oc, _ = r.runTool([]string{"timg", "--clear", out}, nil, root, dir, 20*time.Second, 20, 0, filter, stdout)
		return oc == "ok"
	}
	if !render() && ctx.Err() == nil {
		fmt.Fprintln(stderr, "waiting for a readable file...")
	}
	if ctx.Err() != nil {
		return nil
	}
	if once {
		return nil
	}
	poll := 250 * time.Millisecond
	if Seam("CLOCK") != "" {
		poll = 5 * time.Millisecond
	}
	type sigT struct {
		m    int64
		size int64
	}
	cur := func() (sigT, bool) {
		fi, err := os.Stat(abs)
		if err != nil {
			return sigT{}, false
		}
		return sigT{fi.ModTime().UnixNano(), fi.Size()}, true
	}
	rendered, _ := cur()
	last, stable := rendered, 0
	for {
		select {
		case <-ctx.Done():
			return nil
		case <-time.After(poll):
		}
		now, ok := cur()
		if !ok {
			continue
		}
		if now != last {
			last, stable = now, 0
			continue
		}
		stable++
		if stable >= 2 && now != rendered {
			rendered = now
			if !render() {
				fmt.Fprintln(stderr, "waiting for a readable file...")
			}
		}
	}
}

// Edit implements `aibox-preview edit FILE` (PV-076): it replaces the process.
func (r *Runner) Edit(args []string) error {
	if len(args) != 1 {
		return &ExitError{2, "usage: aibox-preview edit FILE"}
	}
	real, err := filepath.EvalSymlinks(args[0])
	if err != nil {
		real, _ = filepath.Abs(args[0])
	} else {
		real, _ = filepath.Abs(real)
	}
	editor := strings.Fields(r.Getenv("EDITOR"))
	if len(editor) == 0 {
		editor = []string{"vim"}
	}
	var argv []string
	if r.Getenv("TMUX") != "" {
		if _, ok := r.LookPath("tmux"); ok {
			argv = append([]string{"tmux", "display-popup", "-E", "-w", "100%", "-h", "100%", "-d", escapeTmuxFormat(filepath.Dir(real))}, editor...)
			argv = append(argv, real)
		}
	}
	if argv == nil {
		argv = append(append([]string{}, editor...), real)
	}
	bin, ok := r.LookPath(argv[0])
	if !ok {
		p, err := exec.LookPath(argv[0])
		if err != nil {
			return &ExitError{1, "editor not found: " + SanitizePath(argv[0])}
		}
		bin = p
	}
	return syscall.Exec(bin, argv, os.Environ())
}

// Tree implements `aibox-preview tree PATH...` (PV-077); a port of the v0 aibox-size-tree table.
func (r *Runner) Tree(args []string, stdout, stderr io.Writer) error {
	if len(args) == 0 {
		return &ExitError{2, "usage: aibox-preview tree PATH..."}
	}
	const maxRows = 20000
	type row struct {
		tree, mode, links, owner, group, mod, size string
		depth                                      int
	}
	count := 0
	var collect func(path, prefix string, depth int, branch string) (int64, []row)
	collect = func(path, prefix string, depth int, branch string) (int64, []row) {
		fi, err := os.Lstat(path)
		if err != nil {
			fmt.Fprintf(stderr, "aibox-preview: %s: ERROR\n", SanitizePath(path))
			return 0, nil
		}
		label := branch + filepath.Base(path)
		isDir := fi.IsDir()
		if isDir {
			label += "/"
		}
		own := blocks(fi)
		mk := func(total int64) row {
			return row{prefix + label, fi.Mode().String(), linksOf(fi), uidName(fi), gidName(fi), fi.ModTime().Format("2006-01-02 15:04"), humanSize(total), depth}
		}
		if !isDir {
			count++
			return own, []row{mk(own)}
		}
		des, err := os.ReadDir(path)
		if err != nil {
			fmt.Fprintf(stderr, "aibox-preview: %s: ERROR\n", SanitizePath(path))
		}
		sort.SliceStable(des, func(i, j int) bool {
			di, dj := des[i].IsDir(), des[j].IsDir()
			if di != dj {
				return di
			}
			return strings.ToLower(des[i].Name()) < strings.ToLower(des[j].Name())
		})
		total := own
		self := len(des)
		_ = self
		desc := prefix
		if branch != "" {
			if branch == "└── " {
				desc += "    "
			} else {
				desc += "│   "
			}
		}
		count++
		idx := count
		var nested []row
		for i, de := range des {
			if count > maxRows { // one more than printed, so that the last line `... truncated` is known to be needed
				break
			}
			b := "├── "
			if i == len(des)-1 {
				b = "└── "
			}
			t, rows := collect(filepath.Join(path, de.Name()), desc, depth+1, b)
			total += t
			nested = append(nested, rows...)
		}
		_ = idx
		return total, append([]row{mk(total)}, nested...)
	}
	var groups [][]row
	for _, p := range args {
		count = 0
		_, rows := collect(p, "", 0, "")
		groups = append(groups, rows)
	}
	w := map[string]int{"tree": 4, "mode": 4, "links": 5, "owner": 5, "group": 5}
	total := 0
	for _, g := range groups {
		for _, x := range g {
			total++
			for k, v := range map[string]string{"tree": x.tree, "mode": x.mode, "links": x.links, "owner": x.owner, "group": x.group} {
				if n := runeLen(v); n > w[k] {
					w[k] = n
				}
			}
		}
	}
	fmt.Fprintf(stdout, "%s  %s  %s  %s  %s  %-16s  SIZE\n", padR("TREE", w["tree"]), padR("MODE", w["mode"]), padL("LINKS", w["links"]), padR("OWNER", w["owner"]), padR("GROUP", w["group"]), "MODIFIED")
	printed := 0
	for gi, g := range groups {
		if gi > 0 {
			fmt.Fprintln(stdout)
		}
		for _, x := range g {
			if printed >= maxRows {
				fmt.Fprintln(stdout, "... truncated")
				return nil
			}
			printed++
			fmt.Fprintf(stdout, "%s  %s  %s  %s  %s  %-16s  %s\n", padR(Sanitize([]byte(x.tree), "data"), w["tree"]), padR(x.mode, w["mode"]), padL(x.links, w["links"]),
				padR(x.owner, w["owner"]), padR(x.group, w["group"]), x.mod, padL(x.size, 6))
		}
	}
	return nil
}

func runeLen(s string) int { return len([]rune(s)) }
func padR(s string, n int) string {
	if d := n - runeLen(s); d > 0 {
		return s + strings.Repeat(" ", d)
	}
	return s
}
func padL(s string, n int) string {
	if d := n - runeLen(s); d > 0 {
		return strings.Repeat(" ", d) + s
	}
	return s
}

func humanSize(v int64) string {
	units := []string{"B", "K", "M", "G", "T", "P"}
	a := float64(v)
	for i, u := range units {
		if a < 1024 || i == len(units)-1 {
			if u == "B" || a >= 10 {
				return fmt.Sprintf("%.0f%s", a, u)
			}
			return fmt.Sprintf("%.1f%s", a, u)
		}
		a /= 1024
	}
	return ""
}

// escapeTmuxFormat doubles every `#` of a value that tmux expands as a format (display-popup -d): `#(cmd)` in a
// directory name would otherwise run cmd (hz-tmux-format-dir).
func escapeTmuxFormat(s string) string {
	// a run of `#` before `[` is a style, which tmux keeps as it is (doubling it would change the directory); every
	// other `#` is doubled
	var b strings.Builder
	for i := 0; i < len(s); {
		if s[i] != '#' {
			b.WriteByte(s[i])
			i++
			continue
		}
		j := i
		for j < len(s) && s[j] == '#' {
			j++
		}
		if j < len(s) && s[j] == '[' {
			b.WriteString(s[i:j])
		} else {
			b.WriteString(strings.Repeat("#", 2*(j-i)))
		}
		i = j
	}
	return b.String()
}

// SanitizePath is the text form of a path that a file system controls (sandbox.sanitizer.paths): class data, cut at
// 1024 bytes.
func SanitizePath(p string) string {
	t := Sanitize([]byte(p), "data")
	if len(t) > 1024 {
		t = t[:1024]
		for len(t) > 0 && !utf8.ValidString(t) {
			t = t[:len(t)-1]
		}
	}
	return t
}

// EscapeJSONControls rewrites the code points that encoding/json leaves raw (DEL and the C1 range) as \u00XX
// escapes, so that a JSON path is exact and cannot act as a control sequence on a terminal (sandbox.sanitizer.paths).
func EscapeJSONControls(b []byte) []byte {
	var out bytes.Buffer
	for len(b) > 0 {
		r, n := utf8.DecodeRune(b)
		if r >= 0x7f && r <= 0x9f && n > 0 && r != utf8.RuneError {
			fmt.Fprintf(&out, "\\u%04x", r)
		} else {
			out.Write(b[:n])
		}
		b = b[n:]
	}
	return out.Bytes()
}
