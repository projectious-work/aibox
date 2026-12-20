// Command aibox-preview is the safe renderer, the standalone viewer and the helper of the Yazi preview plugin of
// the Feature workspace/preview (workspace-preview@v3 PV-030 to PV-079, PV-110 to PV-113). It starts every
// renderer by execve with an argument vector under a scrubbed environment, resource limits and a socket filter,
// writes only below its cache root and opens no network connection.
package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"os/signal"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"sync/atomic"
	"syscall"

	"github.com/projectious-work/aibox/internal/preview"
	"github.com/projectious-work/aibox/internal/procctl"
)

// version is the featureVersion of the Feature workspace/preview (PV-012).
const version = "1.0.0"

const usage = `usage: aibox-preview render FILE [--width N] [--height N] [--page N] [--mode auto|image|text] [--format text|json]
       aibox-preview formats [--format text|json]
       aibox-preview check [--format text|json]
       aibox-preview view [MODE] FILE
       aibox-preview watch FILE [--page N] [--once]
       aibox-preview edit FILE
       aibox-preview tree PATH...
       aibox-preview git-status (--short [--with-branch] | --porcelain [--no-renames] | --branch-name | --prefix) [--color] [--ignored] [--all-untracked] DIR [-- PATH...]
       aibox-preview cache status|prune|clear [--format text|json]
       aibox-preview --version
`

func main() {
	os.Exit(run(os.Args, os.Stdout, os.Stderr))
}

func run(argv []string, stdout, stderr io.Writer) int {
	args := argv[1:]
	switch filepath.Base(argv[0]) {
	case "pdf-watch":
		args = append([]string{"watch"}, args...)
	case "open-in-editor":
		args = append([]string{"edit"}, args...)
	case "aibox-size-tree":
		args = append([]string{"tree"}, args...)
	}
	if len(args) == 0 {
		fmt.Fprint(stderr, usage)
		return 2
	}
	self, _ := os.Executable()
	r := preview.NewRunner(self)
	r.Stderr = stderr
	var err error
	switch args[0] {
	case "--version", "version":
		fmt.Fprintln(stdout, "aibox-preview "+version)
		return 0
	case "sandbox-exec":
		return sandboxExec(args[1:], stderr)
	case "render":
		stop, sig := watchSignals(r)
		defer stop()
		code := doRender(r, args[1:], stdout, stderr)
		if n := sig(); n != 0 {
			return 128 + n
		}
		return code
	case "git-status":
		stop, sig := watchSignals(r)
		defer stop()
		code := r.GitStatus(args[1:], stdout, stderr)
		if n := sig(); n != 0 {
			return 128 + n
		}
		return code
	case "formats":
		return doFormats(args[1:], stdout, stderr)
	case "check":
		return doCheck(r, args[1:], stdout, stderr)
	case "cache":
		return doCache(r, args[1:], stdout, stderr)
	case "view":
		// the temporary directory of a view is removed on SIGTERM, SIGHUP and SIGINT too, and the pager is stopped (F3)
		stop, sig := watchSignals(r)
		defer stop()
		err = r.View(args[1:], stdout, stderr)
		if n := sig(); n != 0 {
			return 128 + n
		}
	case "watch":
		stop, _ := watchSignals(r) // a signal ends the watch with 0 (PV-112); Watch removes its directory
		defer stop()
		err = r.Watch(args[1:], stdout, stderr)
	case "edit":
		err = r.Edit(args[1:])
	case "tree":
		err = r.Tree(args[1:], stdout, stderr)
	default:
		fmt.Fprint(stderr, usage)
		return 2
	}
	return finish(err, stderr)
}

// watchSignals makes SIGTERM, SIGHUP and SIGINT end the run of the children (PV-234): the context of the runner ends,
// the children are stopped, the render directory is removed and the exit code is 128 plus the signal. It also makes
// this process the subreaper of every orphaned descendant of its children.
func watchSignals(r *preview.Runner) (stop func(), got func() int) {
	procctl.SetSubreaper()
	procctl.MarkBaseline()
	ctx, cancel := context.WithCancel(context.Background())
	r.Ctx = ctx
	ch := make(chan os.Signal, 1)
	signal.Notify(ch, syscall.SIGTERM, syscall.SIGHUP, syscall.SIGINT)
	var n atomic.Int32
	go func() {
		select {
		case s := <-ch:
			n.Store(int32(s.(syscall.Signal)))
			cancel()
		case <-ctx.Done():
		}
	}()
	return func() { signal.Stop(ch); cancel() }, func() int { return int(n.Load()) }
}

func finish(err error, stderr io.Writer) int {
	if err == nil {
		return 0
	}
	var ee *preview.ExitError
	if errors.As(err, &ee) {
		fmt.Fprintln(stderr, "aibox-preview: "+preview.SanitizePath(ee.Msg))
		return ee.Code
	}
	fmt.Fprintln(stderr, "aibox-preview: internal failure")
	return 1
}

// flags splits arguments into positionals and known value flags.
func flags(args []string, valued []string) (pos []string, vals map[string]string, ok bool) {
	vals = map[string]string{}
	for i := 0; i < len(args); i++ {
		a := args[i]
		if strings.HasPrefix(a, "--") {
			name := strings.TrimPrefix(a, "--")
			if eq := strings.IndexByte(name, '='); eq >= 0 {
				vals[name[:eq]] = name[eq+1:]
				name = name[:eq]
			} else if i+1 < len(args) {
				vals[name] = args[i+1]
				i++
			} else {
				return nil, nil, false
			}
			found := false
			for _, v := range valued {
				found = found || v == name
			}
			if !found {
				return nil, nil, false
			}
			continue
		}
		pos = append(pos, a)
	}
	return pos, vals, true
}

func doRender(r *preview.Runner, args []string, stdout, stderr io.Writer) int {
	pos, v, ok := flags(args, []string{"width", "height", "page", "mode", "format"})
	if !ok || len(pos) != 1 {
		fmt.Fprint(stderr, usage)
		return 2
	}
	o := preview.Options{}
	num := func(name string, max int) (int, bool) {
		s, has := v[name]
		if !has {
			return 0, true
		}
		n, err := strconv.Atoi(s)
		return n, err == nil && n >= 1 && n <= max
	}
	var good1, good2, good3 bool
	o.Width, good1 = num("width", 1000)
	o.Height, good2 = num("height", 1000)
	o.Page, good3 = num("page", 100000)
	o.Mode = v["mode"]
	if !good1 || !good2 || !good3 || (o.Mode != "" && o.Mode != "auto" && o.Mode != "image" && o.Mode != "text") {
		fmt.Fprintln(stderr, "aibox-preview: usage")
		return 2
	}
	format := v["format"]
	if format != "" && format != "text" && format != "json" {
		fmt.Fprintln(stderr, "aibox-preview: usage")
		return 2
	}
	res, text, err := r.Render(pos[0], o)
	var re *preview.RefusedError
	if errors.As(err, &re) {
		if re.Result != nil && format == "json" {
			printJSON(stdout, re.Result)
		}
		fmt.Fprintln(stderr, "aibox-preview: "+re.ID)
		return 4
	}
	if err != nil {
		return finish(err, stderr)
	}
	if format == "json" {
		printJSON(stdout, res)
		return 0
	}
	if res.Output.Kind == "image" {
		fmt.Fprintln(stdout, preview.SanitizePath(res.Output.Path))
	} else {
		io.WriteString(stdout, text)
	}
	return 0
}

func printJSON(w io.Writer, v any) {
	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	enc.SetIndent("", "  ")
	_ = enc.Encode(v)
	_, _ = w.Write(preview.EscapeJSONControls(buf.Bytes()))
}

func doFormats(args []string, stdout, stderr io.Writer) int {
	pos, v, ok := flags(args, []string{"format"})
	if !ok || len(pos) != 0 {
		fmt.Fprint(stderr, usage)
		return 2
	}
	c := preview.Load()
	if v["format"] == "json" {
		type row struct {
			ID         string   `json:"id"`
			Previewer  string   `json:"previewer"`
			Extensions []string `json:"extensions"`
			Chain      []string `json:"chain"`
		}
		out := []row{}
		for _, f := range c.Formats {
			chain := []string{}
			for _, s := range f.Chain {
				if s.Tool != "" {
					chain = append(chain, s.Tool)
				} else {
					chain = append(chain, s.Builtin)
				}
			}
			exts := f.Extensions
			if exts == nil {
				exts = []string{}
			}
			out = append(out, row{f.ID, f.Previewer, exts, chain})
		}
		printJSON(stdout, out)
		return 0
	}
	for _, f := range c.Formats {
		var chain []string
		for _, s := range f.Chain {
			if s.Tool != "" {
				chain = append(chain, s.Tool)
			} else {
				chain = append(chain, s.Builtin)
			}
		}
		fmt.Fprintf(stdout, "%-12s %-14s %-40s %s\n", f.ID, f.Previewer, strings.Join(f.Extensions, ","), strings.Join(chain, " > "))
	}
	return 0
}

func doCheck(r *preview.Runner, args []string, stdout, stderr io.Writer) int {
	pos, v, ok := flags(args, []string{"format"})
	if !ok || len(pos) != 0 {
		fmt.Fprint(stderr, usage)
		return 2
	}
	type missing struct {
		Tool    string  `json:"tool"`
		Feature *string `json:"feature"`
	}
	type fr struct {
		ID           string    `json:"id"`
		Availability string    `json:"availability"`
		MissingTools []missing `json:"missingTools"`
	}
	type finding struct {
		ID string `json:"id"`
	}
	formats := []fr{}
	for _, f := range r.C.Formats {
		seen := map[string]bool{}
		var tools []string
		for _, s := range f.Chain {
			if s.Tool != "" && !seen[s.Tool] {
				seen[s.Tool] = true
				tools = append(tools, s.Tool)
			}
			if s.Pipe != nil && !seen[s.Pipe.Tool] {
				seen[s.Pipe.Tool] = true
				tools = append(tools, s.Pipe.Tool)
			}
		}
		m := []missing{}
		for _, t := range tools {
			if _, ok := r.LookPath(t); !ok {
				m = append(m, missing{t, r.C.ToolFeatures[t]})
			}
		}
		av := "degraded"
		switch {
		case len(m) == 0:
			av = "full"
		case len(m) == len(tools):
			av = "text-only"
		}
		formats = append(formats, fr{f.ID, av, m})
	}
	filter := r.FilterAvailable()
	findings := []finding{}
	if !filter {
		findings = append(findings, finding{"sandbox_network_filter_unavailable"})
	}
	if _, ok := r.LookPath("vim"); !ok {
		findings = append(findings, finding{"vim_absent"})
	}
	if _, ok := r.LookPath("yazi"); !ok {
		findings = append(findings, finding{"yazi_absent"})
	}
	sortFindings(findings, func(f finding) string { return f.ID })
	if v["format"] == "json" {
		printJSON(stdout, map[string]any{"schemaVersion": "aibox.preview-check/v1", "sandbox": map[string]bool{"networkFilter": filter}, "formats": formats, "findings": findings})
		return 0
	}
	fmt.Fprintf(stdout, "socket filter: %v\n", filter)
	for _, f := range formats {
		line := fmt.Sprintf("%-12s %s", f.ID, f.Availability)
		for _, m := range f.MissingTools {
			feat := "none"
			if m.Feature != nil {
				feat = *m.Feature
			}
			line += fmt.Sprintf("  missing %s (Feature %s)", m.Tool, feat)
		}
		fmt.Fprintln(stdout, line)
	}
	for _, f := range findings {
		fmt.Fprintln(stdout, "finding: "+f.ID)
	}
	return 0
}

func sortFindings[T any](s []T, key func(T) string) {
	for i := 1; i < len(s); i++ {
		for j := i; j > 0 && key(s[j]) < key(s[j-1]); j-- {
			s[j], s[j-1] = s[j-1], s[j]
		}
	}
}

func doCache(r *preview.Runner, args []string, stdout, stderr io.Writer) int {
	pos, v, ok := flags(args, []string{"format"})
	if !ok || len(pos) != 1 {
		fmt.Fprint(stderr, usage)
		return 2
	}
	cache := preview.OpenCache(preview.CacheRoot(r.Getenv), r.Getenv("HOME"))
	if !cache.Available {
		fmt.Fprintln(stderr, "aibox-preview: cache_unavailable")
		return 1
	}
	switch pos[0] {
	case "status":
	case "prune":
		cache.Prune(r.C.Sandbox.Cache.Bounds.MaxBytes, r.C.Sandbox.Cache.Bounds.MaxEntries, r.Now())
	case "clear":
		if err := cache.Clear(); err != nil {
			fmt.Fprintln(stderr, "aibox-preview: internal failure")
			return 1
		}
		// nothing is re-created: everything below the root is gone (PV-057)
		if v["format"] == "json" {
			printJSON(stdout, map[string]any{"entries": 0, "bytes": 0})
		} else {
			fmt.Fprintf(stdout, "entries: 0\nbytes: 0\n")
		}
		return 0
	default:
		fmt.Fprint(stderr, usage)
		return 2
	}
	n, b := cache.Status()
	if v["format"] == "json" {
		printJSON(stdout, map[string]any{"entries": n, "bytes": b})
	} else {
		fmt.Fprintf(stdout, "entries: %d\nbytes: %d\n", n, b)
	}
	return 0
}

// sandboxExec is the internal re-exec of PV-054: it applies the resource limits, installs the socket filter and
// then execve's the renderer.
func sandboxExec(args []string, stderr io.Writer) int {
	// no_new_privs and the seccomp filter belong to the thread that installs them and execve keeps them only from the calling thread: the
	// goroutine stays on one OS thread from the prctl to the exec, or the renderer would sometimes start without its filter.
	runtime.LockOSThread()
	cpu, filter, probe := 10, true, false
	i := 0
loop:
	for ; i < len(args); i++ {
		switch args[i] {
		case "--probe":
			probe = true
		case "--no-filter":
			filter = false
		case "--cpu":
			i++
			if i < len(args) {
				cpu, _ = strconv.Atoi(args[i])
			}
		case "--":
			i++
			break loop
		default:
			break loop
		}
	}
	if probe {
		if preview.InstallSocketFilter() != nil {
			return 1
		}
		return 0
	}
	if i >= len(args) {
		return 2
	}
	if cpu < 1 {
		cpu = 10
	}
	// a limit that cannot be set is an error: the renderer does not start without its limits (m8)
	for _, l := range []struct {
		res int
		v   uint64
	}{{syscall.RLIMIT_AS, 2 << 30}, {syscall.RLIMIT_CPU, uint64(cpu)}, {syscall.RLIMIT_FSIZE, 64 << 20}, {syscall.RLIMIT_NOFILE, 256}, {syscall.RLIMIT_CORE, 0}} {
		if err := setLimit(l.res, l.v); err != nil {
			fmt.Fprintln(stderr, "aibox-preview: cannot set a resource limit")
			return 125
		}
	}
	if filter {
		if err := preview.InstallSocketFilter(); err != nil {
			fmt.Fprintln(stderr, "aibox-preview: sandbox_network_filter_unavailable")
			return 125
		}
	}
	err := syscall.Exec(args[i], args[i:], rendererEnv(os.Environ()))
	fmt.Fprintln(stderr, "aibox-preview: exec failed: "+err.Error())
	return 127
}

func setLimit(res int, v uint64) error {
	return syscall.Setrlimit(res, &syscall.Rlimit{Cur: v, Max: v})
}

// rendererEnv drops the test seams that the sandbox stage received: a renderer holds exactly the variables of
// sandbox.environment.set (PV-051).
func rendererEnv(env []string) []string {
	out := make([]string, 0, len(env))
	for _, kv := range env {
		if strings.HasPrefix(kv, "PV_TEST_") {
			continue
		}
		out = append(out, kv)
	}
	return out
}
