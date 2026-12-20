package main

import (
	"bytes"
	"fmt"
	"os/exec"
	"strconv"
	"strings"

	"github.com/projectious-work/aibox/internal/review"
	"github.com/projectious-work/aibox/internal/review/gitx"
)

const (
	maxBytesDefault = 5242880
	maxBytesMin     = 1024
	maxBytesMax     = 268435456
)

var diffFlags = flagSet{
	bare: map[string]bool{"--staged": true, "--side-by-side": true, "--stat": true},
	one:  map[string]bool{"--max-bytes": true, "--format": true},
	two:  map[string]bool{"--range": true, "--merge-base": true},
}

func cmdDiff(p process, args []string) int {
	pa, err := diffFlags.parse(args)
	if err != nil {
		return p.fail(formatOfArgs(args), err)
	}
	f := pa.fmt
	// Exactly one selector (RV-011).
	sel := review.Selector{Kind: "working"}
	selectors := 0
	for _, name := range pa.order {
		switch name {
		case "--staged":
			sel, selectors = review.Selector{Kind: "staged"}, selectors+1
		case "--range":
			v := pa.two["--range"]
			sel, selectors = review.Selector{Kind: "range", A: v[0], B: v[1]}, selectors+1
		case "--merge-base":
			v := pa.two["--merge-base"]
			sel, selectors = review.Selector{Kind: "merge-base", A: v[0], B: v[1]}, selectors+1
		}
	}
	if selectors > 1 {
		return p.fail(f, review.NewError("invalid_input", "only one of --staged, --range and --merge-base may be given"))
	}
	if len(pa.pos) > 0 {
		return p.fail(f, review.NewError("invalid_input", "a path must follow --; a positional argument is not accepted"))
	}
	maxBytes := int64(maxBytesDefault)
	if v, ok := pa.one["--max-bytes"]; ok {
		n, perr := strconv.ParseInt(v, 10, 64)
		if perr != nil || n < maxBytesMin || n > maxBytesMax {
			return p.fail(f, review.NewError("invalid_input", fmt.Sprintf("--max-bytes is a whole number from %d to %d", maxBytesMin, maxBytesMax)))
		}
		maxBytes = n
	}
	for _, ref := range []string{sel.A, sel.B} {
		if sel.Kind != "range" && sel.Kind != "merge-base" {
			break
		}
		if msg := review.RefProblem(ref); msg != "" {
			return p.fail(f, review.NewError("invalid_input", msg))
		}
	}
	ctx, cancel := p.ctx()
	defer cancel()
	r, err := p.repo(ctx, gitx.Git)
	if err != nil {
		return p.fail(f, err)
	}
	for _, ref := range []string{sel.A, sel.B} {
		if (sel.Kind == "range" || sel.Kind == "merge-base") && !r.VerifyCommit(ctx, ref) {
			return p.fail(f, review.NewError("invalid_input", "a ref does not resolve to a commit"))
		}
	}
	if err := p.filterNotice(ctx, r); err != nil {
		return p.fail(f, err)
	}

	paths := pa.after
	pager := "none"
	lessPath, lessOK := gitx.Lookup("less", p.toolPath())
	switch {
	case p.deltaPresent():
		pager = "delta"
	case lessOK:
		pager = "less"
	}
	sbs := pa.bare["--side-by-side"]
	if sbs && !p.deltaPresent() {
		p.notice("delta_absent", "delta is not installed; --side-by-side is ignored")
		sbs = false
	}
	summary, err := r.Summary(ctx, sel, paths)
	if err != nil {
		return p.fail(f, gitFailure("git diff", err))
	}
	tty := p.isTTY(1)
	color := tty && f == text && !pa.bare["--stat"]
	content, err := r.Content(ctx, sel, paths, color, maxBytes)
	if err != nil {
		return p.fail(f, gitFailure("git diff", err))
	}
	p.emit("review.diff", map[string]string{"kind": sel.Kind, "files": strconv.Itoa(summary.Totals.Files), "truncated": strconv.FormatBool(content.Truncated)})
	if f == jsonFormat {
		doc := object{{"schemaVersion", "aibox.review-diff/v1"}, {"selector", sel}, {"pager", pager}, {"truncated", content.Truncated}, {"files", summary.Files}, {"totals", summary.Totals}}
		p.printJSON(doc)
		return 0
	}
	if pa.bare["--stat"] {
		fmt.Fprint(p.stdout, summary.TextSummary())
		return 0
	}
	body := content.Stdout
	if content.Truncated {
		body = []byte(summary.TextSummary() + fmt.Sprintf("notice: diff_truncated: the diff is longer than %d bytes; the content is not shown (use --max-bytes or paths after --)\n", maxBytes))
	}
	if !tty || pager == "none" {
		_, _ = p.stdout.Write(body)
		return 0
	}
	argv := []string{"less", "-FRX"}
	path := lessPath
	if pager == "delta" {
		path = p.sys(deltaPath)
		argv = []string{"delta"}
		if gen := p.currentFile("gitconfig"); fileExists(gen) {
			argv = append(argv, "--config", gen)
		} else {
			argv = append(argv, "--no-gitconfig")
		}
		if sbs {
			argv = append(argv, "--features", "sbs")
		}
	}
	return p.runPager(path, argv[1:], body)
}

// runPager starts the pager itself with the allowlisted environment and writes the output into its standard input
// (RV-013). The pager never receives a command line from the environment.
func (p process) runPager(path string, args []string, body []byte) int {
	cmd := exec.Command(path, args...)
	cmd.Env = gitx.Environment(p.getenv, gitx.Pager, p.toolPath())
	cmd.Stdin = bytes.NewReader(body)
	cmd.Stdout, cmd.Stderr = p.stdout, p.stderr
	// RV-127: the pager shares the terminal; Ctrl-C reaches it from the terminal, so aibox-review ignores SIGINT and waits
	if err := cmd.Start(); err != nil {
		_, _ = p.stdout.Write(body)
		return 0
	}
	p.sig.setForeground(cmd.Process)
	err := cmd.Wait()
	p.sig.setForeground(nil)
	if err != nil {
		if _, ok := err.(*exec.ExitError); ok {
			return 0 // the user left the pager; the diff was shown
		}
		_, _ = p.stdout.Write(body)
	}
	return 0
}

func formatOfArgs(args []string) format {
	for i, a := range args {
		if a == "--" {
			break
		}
		if (a == "--format" && i+1 < len(args) && args[i+1] == "json") || a == "--format=json" {
			return jsonFormat
		}
	}
	return text
}

func cmdStatus(p process, args []string) int {
	pa, err := (flagSet{one: map[string]bool{"--format": true}}).parse(args)
	if err != nil {
		return p.fail(formatOfArgs(args), err)
	}
	if len(pa.pos) > 0 || pa.hasDD {
		return p.fail(pa.fmt, usageErr("status takes no argument"))
	}
	ctx, cancel := p.ctx()
	defer cancel()
	r, err := p.repo(ctx, gitx.Git)
	if err != nil {
		return p.fail(pa.fmt, err)
	}
	if err := p.filterNotice(ctx, r); err != nil {
		return p.fail(pa.fmt, err)
	}
	st, err := r.Status(ctx)
	if err != nil {
		return p.fail(pa.fmt, gitFailure("git status", err))
	}
	if pa.fmt == jsonFormat {
		p.printJSON(st)
		return 0
	}
	var b strings.Builder
	fmt.Fprintf(&b, "operation: %s\n", st.InProgress)
	fmt.Fprintf(&b, "staged: %d\nunstaged: %d\nuntracked: %d\n", st.Staged, st.Unstaged, st.Untracked)
	for _, c := range st.Conflicts {
		fmt.Fprintf(&b, "conflict: %s %s\n", c.Code, review.StripControl(c.Path))
	}
	fmt.Fprint(p.stdout, b.String())
	return 0
}
