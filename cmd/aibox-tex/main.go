// Command aibox-tex builds, watches and previews the LaTeX documents of a project (workspace-preview@v3).
package main

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"strconv"
	"strings"
	"sync/atomic"
	"syscall"
	"time"

	"github.com/projectious-work/aibox/internal/preview"
	"github.com/projectious-work/aibox/internal/procctl"
	"github.com/projectious-work/aibox/internal/tex"
)

const usage = "usage: aibox-tex list|build|watch|clean|check|logs|preview [--project DIR] [--format text|json] ...\n"

type opts struct {
	project, port   string
	json, all, deep bool
	timeout, tail   int
	hosts, names    []string
}

func parse(args []string) (*opts, error) {
	o := &opts{timeout: 600, tail: 200, port: "8765"}
	for i := 0; i < len(args); i++ {
		a := args[i]
		val := func() (string, error) {
			if i+1 >= len(args) {
				return "", fmt.Errorf("%s needs a value", a)
			}
			i++
			return args[i], nil
		}
		var err error
		var v string
		switch a {
		case "--format":
			if v, err = val(); err == nil {
				switch v {
				case "json":
					o.json = true
				case "text":
					o.json = false
				default:
					err = fmt.Errorf("--format must be text or json")
				}
			}
		case "--all":
			o.all = true
		case "--deep":
			o.deep = true
		case "--project":
			o.project, err = val()
		case "--port":
			o.port, err = val()
		case "--allowed-host":
			if v, err = val(); err == nil {
				o.hosts = append(o.hosts, v)
			}
		case "--timeout":
			if v, err = val(); err == nil {
				o.timeout, err = strconv.Atoi(v)
			}
		case "--tail":
			if v, err = val(); err == nil {
				o.tail, err = strconv.Atoi(v)
			}
		default:
			if strings.HasPrefix(a, "-") {
				return nil, fmt.Errorf("unknown option %s", a)
			}
			o.names = append(o.names, a)
		}
		if err != nil {
			return nil, err
		}
	}
	return o, nil
}

func main() { os.Exit(run(os.Args)) }

func run(argv []string) int {
	name := filepath.Base(argv[0])
	args := argv[1:]
	switch name {
	case "aibox-latex-build":
		args = append([]string{"build"}, args...)
	case "aibox-latex-watch", "pdf-watch":
		args = append([]string{"watch"}, args...)
	}
	if len(args) == 0 {
		fmt.Fprint(os.Stderr, usage)
		return 2
	}
	if args[0] == "--version" {
		fmt.Println("aibox-tex 1.0.0")
		return 0
	}
	cmd := args[0]
	if cmd == "--help" || cmd == "-h" || (len(args) > 1 && (args[1] == "--help" || args[1] == "-h")) {
		fmt.Print(helpText(cmd))
		return 0
	}
	o, err := parse(args[1:])
	if err != nil {
		fmt.Fprintln(os.Stderr, "aibox-tex:", preview.SanitizePath(err.Error())) // the option text is the caller's: no control byte reaches the terminal (PV-232)
		return 2
	}
	switch cmd {
	case "list", "build", "watch", "clean", "check", "logs", "preview":
	default:
		fmt.Fprint(os.Stderr, usage)
		return 2
	}
	if o.tail < 1 || o.tail > 5000 {
		fmt.Fprintln(os.Stderr, "aibox-tex: --tail must be 1..5000")
		return 2
	}
	if o.timeout < 10 || o.timeout > 3600 {
		fmt.Fprintln(os.Stderr, "aibox-tex: --timeout must be 10..3600")
		return 2
	}
	cwd, _ := os.Getwd()
	proj, err := tex.Locate(o.project, cwd, os.Getenv("AIBOX_WORKSPACE"))
	if err != nil {
		fmt.Fprintln(os.Stderr, "aibox-tex: project_not_found")
		if o.json {
			e := tex.ErrProjectMissing
			emit(tex.Result{SchemaVersion: "aibox.tex-result/v1", Command: cmd, Status: "config_invalid", Exit: 4, Documents: []tex.ResultDocument{}, Findings: []tex.Finding{}, MissingTools: []tex.MissingTool{}, Error: &e})
		}
		return 4
	}
	r := tex.NewRunner(proj)
	r.Timeout = time.Duration(o.timeout) * time.Second
	// SIGTERM, SIGHUP and SIGINT stop the engine tree (PV-234); a build then exits 143, 129 or 130, a watch 0.
	procctl.SetSubreaper()
	procctl.MarkBaseline()
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	sigc := make(chan os.Signal, 1)
	signal.Notify(sigc, syscall.SIGINT, syscall.SIGTERM, syscall.SIGHUP)
	defer signal.Stop(sigc)
	var gotSig atomic.Int32
	go func() {
		select {
		case s := <-sigc:
			gotSig.Store(int32(s.(syscall.Signal)))
			cancel()
		case <-ctx.Done():
		}
	}()
	finish := func(res tex.Result) int {
		if n := gotSig.Load(); n != 0 && cmd == "build" {
			return 128 + int(n)
		}
		if o.json {
			emit(res)
		} else {
			human(res)
		}
		return res.Exit
	}
	switch cmd {
	case "list":
		return finish(r.List())
	case "build":
		return finish(r.Build(ctx, o.names))
	case "clean":
		if !o.all && len(o.names) == 0 {
			fmt.Fprintln(os.Stderr, "aibox-tex clean: give document names or --all")
			return 2
		}
		return finish(r.Clean(o.names, o.all, o.deep))
	case "check":
		res, lines := r.Check(exposureErrors())
		if !o.json {
			for _, l := range lines {
				fmt.Println(l)
			}
		}
		return finish(res)
	case "logs":
		if len(o.names) != 1 {
			fmt.Fprintln(os.Stderr, "aibox-tex logs NAME [--tail N]")
			return 2
		}
		text, ok := r.Logs(o.names[0], o.tail)
		if !ok {
			fmt.Fprintln(os.Stderr, "aibox-tex: unknown_document")
			return 4
		}
		fmt.Print(text)
		return 0
	case "watch":
		if !r.V.OK {
			return finish(r.List())
		}
		if r.V.Engine == "tectonic" {
			fmt.Fprintln(os.Stderr, "aibox-tex watch: watch requires a latexmk engine")
			return 2
		}
		name := ""
		switch {
		case len(o.names) == 1:
			name = o.names[0]
		case len(o.names) == 0 && len(r.V.Documents) == 1:
			name = r.V.Documents[0].Name
		default:
			fmt.Fprintln(os.Stderr, "aibox-tex watch: name one document")
			return 2
		}
		found := false
		for _, d := range r.V.Documents {
			found = found || d.Name == name
		}
		if !found {
			fmt.Fprintln(os.Stderr, "aibox-tex: unknown_document")
			return 4
		}
		return r.Watch(name, func(res tex.Result) {
			if o.json {
				emit(res)
				return
			}
			for _, d := range res.Documents {
				ms := int64(0)
				if d.DurationMs != nil {
					ms = *d.DurationMs
				}
				fmt.Printf("%s: %s (%d ms)\n", d.Name, d.Status, ms)
			}
		})
	case "preview":
		if !r.V.OK {
			return finish(r.List())
		}
		port, perr := strconv.Atoi(o.port)
		if perr != nil || port < 1 || port > 65535 {
			fmt.Fprintln(os.Stderr, "aibox-tex preview: --port must be 1..65535")
			return 2
		}
		if r.Prepare() != nil {
			fmt.Fprintln(os.Stderr, "aibox-tex: cache_unavailable") // the finding of `build` (PV-238), not a silent exit
			return 1
		}
		_ = r.WriteManifest()
		a := r.PreviewArgs(port, o.hosts)
		bin, err := exec.LookPath(a[0])
		if err != nil {
			fmt.Fprintln(os.Stderr, "aibox-tex: aibox-pdf-server is missing (Feature workspace/preview)")
			return 3
		}
		c := exec.CommandContext(ctx, bin, a[1:]...)
		c.Stdout, c.Stderr = os.Stdout, os.Stderr
		c.Cancel = func() error { return c.Process.Signal(syscall.SIGTERM) }
		fmt.Fprintf(os.Stderr, "preview: http://127.0.0.1:%d/\n", port)
		if err := c.Run(); err != nil {
			if ee, ok := err.(*exec.ExitError); ok {
				return ee.ExitCode()
			}
			return 1
		}
		return 0
	}
	return 2
}

func emit(res tex.Result) {
	b, _ := json.Marshal(res)
	fmt.Println(string(b))
}

func human(res tex.Result) {
	if res.Error != nil {
		fmt.Printf("%s: %s\n", res.Command, *res.Error)
	}
	for _, d := range res.Documents {
		fmt.Printf("%s: %s (%s)\n", d.Name, d.Status, d.PDF)
	}
	for _, m := range res.MissingTools {
		f := "no Feature"
		if m.Feature != nil {
			f = "Feature " + *m.Feature
		}
		fmt.Printf("missing tool %s (%s)\n", m.Tool, f)
	}
	for _, f := range res.Findings {
		fmt.Printf("finding: %s\n", f.ID)
	}
}

// exposureErrors are the exposure findings of class error in the contract (`findings`): they make `check` print
// `preview exposure: not read-only loopback` (PV-187). Warnings and notices do not.
func exposureErrors() map[string]bool {
	var classes map[string][]string
	out := map[string]bool{}
	if preview.Load().RawSection("findings", &classes) != nil {
		return out
	}
	for id, v := range classes {
		if strings.HasPrefix(id, "preview_") && len(v) > 0 && v[0] == "error" {
			out[id] = true
		}
	}
	return out
}

// helpText prints the synopsis of a command, or of all of them.
func helpText(cmd string) string {
	syn := map[string]string{
		"list":    "list [--project DIR] [--format text|json]",
		"build":   "build [NAME...] [--project DIR] [--timeout SECONDS] [--format text|json]",
		"watch":   "watch [NAME] [--project DIR] [--timeout SECONDS] [--format text|json]",
		"clean":   "clean [NAME...|--all] [--deep] [--project DIR] [--format text|json]",
		"check":   "check [--project DIR] [--format text|json]",
		"logs":    "logs NAME [--tail N] [--project DIR]",
		"preview": "preview [--port N] [--allowed-host HOST]... [--project DIR]",
	}
	if s, ok := syn[cmd]; ok {
		return "usage: aibox-tex " + s + "\n"
	}
	var b strings.Builder
	b.WriteString("usage: aibox-tex COMMAND ...\n")
	for _, c := range []string{"list", "build", "watch", "clean", "check", "logs", "preview"} {
		b.WriteString("  " + syn[c] + "\n")
	}
	b.WriteString("  --version\n")
	return b.String()
}
