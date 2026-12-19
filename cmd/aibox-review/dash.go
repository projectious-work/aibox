package main

import (
	"bufio"
	"context"
	"fmt"
	"io"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"strings"
	"syscall"

	"github.com/projectious-work/aibox/internal/review"
	"github.com/projectious-work/aibox/internal/review/gitx"
)

// refusedDashFlags are the gh-dash flags that name a configuration file or write a debug log into the work tree
// (boundary.dash.preconditions).
func refusedDashArg(a string) bool {
	name, _, _ := strings.Cut(a, "=")
	switch name {
	case "--debug", "-d", "--config", "-c", "--cfg", "--configfile":
		return true
	}
	return false
}

func splitPassthrough(args []string) ([]string, error) {
	if len(args) == 0 {
		return nil, nil
	}
	if args[0] != "--" {
		return nil, usageErr("the arguments of the tool follow --")
	}
	return args[1:], nil
}

// dashRefusal records a refusal of the launch in the review log and returns the error (RV-043).
func (p process) dashRefusal(reason string, cats []string, err *review.Error) int {
	p.emit("review.dash_refused", map[string]string{"reason": reason, "tool": "gh-dash", "categories": categoriesField(cats)})
	return p.fail(text, err)
}

func cmdDash(p process, args []string) int {
	passthrough, err := splitPassthrough(args)
	if err != nil {
		return p.fail(text, err)
	}
	for _, a := range passthrough {
		if refusedDashArg(a) {
			return p.fail(text, usageErr("gh-dash is not started with %s: it writes a debug log into the work tree or names another configuration file", truncate(strings.SplitN(a, "=", 2)[0])))
		}
	}
	dashBin := p.sys(ghDashPath)
	if !gitx.IsExecutable(dashBin) {
		return p.fail(text, review.NewError("tool_missing", "gh-dash is not installed (the Feature workspace/review installs it)"))
	}
	ctx, cancel := p.ctx()
	defer cancel()
	var repo *gitx.Repo
	host := "unknown"
	if git, ok := gitx.Lookup("git", p.toolPath()); ok {
		r := gitx.Repo{Git: git, Env: gitx.Environment(p.getenv, gitx.Git, p.toolPath()), Dir: p.cwd}
		if r.IsRepo(ctx) {
			repo = &r
			if u := r.RemoteURL(ctx, "origin"); u != "" {
				host = hostOfRemote(u)
			}
		}
	}
	report := review.BuildCredentialReport(p.credentialState(ctx, repo))
	cats := report.CategoryNames()
	if len(cats) == 0 {
		return p.dashRefusal("no_credential", cats, review.NewError("no_credential",
			"no known credential category is visible; use the web fallback (aibox-review web --pr NUMBER), or deliver a credential by a recipe of credential-transfer"))
	}
	answer, reason := p.askAcknowledgement(review.DashPromptText(cats, host))
	if reason != "" {
		return p.dashRefusal(reason, cats, review.NewError("write_not_authorized",
			"gh-dash was not started: the acknowledgement was not given ("+reason+"); use the web fallback: aibox-review web --pr NUMBER"))
	}
	_ = answer
	p.emit("review.dash_acknowledged", map[string]string{"host": host, "categories": categoriesField(cats), "tool": "gh-dash"})
	if _, err := p.render(true); err != nil {
		// a failed render does not stop the launch: gh-dash then starts with its own defaults
		_ = err
	}
	config := p.currentFile("gh-dash.yml")
	if native := p.nativePaths()["gh-dash"]; fileExists(native) {
		config = native
	}
	env := dashEnvironment(p.environ(), p.deltaPresent())
	return p.runChild(dashBin, append([]string{"--config", config}, passthrough...), env)
}

// dashEnvironment is boundary.dash.child: the caller's environment minus BROWSER and GH_DASH_CONFIG, plus GH_PAGER=delta
// where delta is present and GH_NO_UPDATE_NOTIFIER=1.
func dashEnvironment(environ []string, delta bool) []string {
	var env []string
	for _, e := range environ {
		name, _, _ := strings.Cut(e, "=")
		switch name {
		case "BROWSER", "GH_DASH_CONFIG", "GH_NO_UPDATE_NOTIFIER":
			continue
		case "GH_PAGER":
			if delta {
				continue
			}
		}
		env = append(env, e)
	}
	if delta {
		env = append(env, "GH_PAGER=delta")
	}
	return append(env, "GH_NO_UPDATE_NOTIFIER=1")
}

// askAcknowledgement shows the prompt on the terminal device and reads the answer from it (RV-043): stdin and stderr must
// be terminals and the answer is exactly yes followed by a line end. The reason is "" where the answer was given.
func (p process) askAcknowledgement(prompt string) (string, string) {
	if file := p.seams.answerFile(); file != "" {
		r, err := openAnswer(file)
		if err != nil || r == nil {
			return "", "eof"
		}
		if c, ok := r.(io.Closer); ok {
			defer c.Close()
		}
		fmt.Fprint(p.stderr, prompt)
		line, ok := readLine(r)
		fmt.Fprintln(p.stderr)
		return judge(line, ok)
	}
	if !p.isTTY(0) || !p.isTTY(2) {
		return "", "no_tty"
	}
	tty, err := p.openTTY()
	if err != nil {
		return "", "no_tty"
	}
	defer tty.Close()
	fmt.Fprint(tty, prompt)
	line, ok := readLine(tty)
	return judge(line, ok)
}

func readLine(r io.Reader) (string, bool) {
	br := bufio.NewReaderSize(r, 256)
	line, err := br.ReadString('\n')
	if err != nil && line == "" {
		return "", false
	}
	return line, err == nil
}

func judge(line string, complete bool) (string, string) {
	if line == "" && !complete {
		return "", "eof"
	}
	if line == "yes\n" || line == "yes\r\n" {
		return "yes", ""
	}
	if !complete {
		return "", "eof"
	}
	return "", "answer_not_yes"
}

// runChild starts a child on the caller's terminal, waits for it and returns its exit code.
func (p process) runChild(path string, args, env []string) int {
	cmd := exec.Command(path, args...)
	cmd.Env = env
	cmd.Dir = p.cwd
	cmd.Stdin, cmd.Stdout, cmd.Stderr = p.stdin, p.stdout, p.stderr
	signals := make(chan os.Signal, 4)
	signal.Notify(signals, syscall.SIGINT, syscall.SIGTERM, syscall.SIGHUP)
	defer signal.Stop(signals)
	if err := cmd.Start(); err != nil {
		return p.fail(text, review.NewError("tool_missing", "the tool could not be started"))
	}
	done := make(chan struct{})
	go func() {
		for {
			select {
			case s := <-signals:
				_ = cmd.Process.Signal(s)
			case <-done:
				return
			}
		}
	}()
	err := cmd.Wait()
	close(done)
	if err == nil {
		return 0
	}
	if ee, ok := err.(*exec.ExitError); ok {
		return ee.ExitCode()
	}
	return 1
}

func cmdLazygit(p process, args []string) int {
	passthrough, err := splitPassthrough(args)
	if err != nil {
		return p.fail(text, err)
	}
	bin, ok := gitx.Lookup("lazygit", p.toolPath())
	if !ok {
		return p.fail(text, review.NewError("tool_missing", "lazygit is not installed (the Feature git-ui/lazygit installs it)"))
	}
	_, _ = p.render(true)
	env := p.environ()
	set := false
	for _, e := range env {
		if strings.HasPrefix(e, "LG_CONFIG_FILE=") && len(e) > len("LG_CONFIG_FILE=") {
			set = true
		}
	}
	if !set {
		var out []string
		for _, e := range env {
			if !strings.HasPrefix(e, "LG_CONFIG_FILE=") {
				out = append(out, e)
			}
		}
		env = out
		// RV-126: the list is made after the render and names only the files that exist now; where neither does the variable
		// stays unset (lazygit 0.66.2 exits 1 for a missing file, a directory or a dangling link).
		if v := LGConfigValue(p.home(), p.configHome()); v != "" {
			env = append(env, "LG_CONFIG_FILE="+v)
		}
	}
	return p.runChild(bin, passthrough, env)
}

// LGConfigValue is the value of LG_CONFIG_FILE that the profile hook exports (RV-087, RV-126): the generated file first, the
// native path last, each only where it is a regular file or a link to one when the call is made; "" where neither is.
func LGConfigValue(home, configHome string) string {
	var list []string
	for _, f := range []string{filepath.Join(home, ".config", "aibox", "review", "current", "lazygit.yml"), filepath.Join(configHome, "lazygit", "config.yml")} {
		if fi, err := os.Stat(f); err == nil && fi.Mode().IsRegular() {
			list = append(list, f)
		}
	}
	return strings.Join(list, ",")
}

var _ = context.Background
