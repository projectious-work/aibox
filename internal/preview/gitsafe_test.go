package preview

import (
	"bytes"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strings"
	"testing"
	"time"
)

type fakeInfo struct {
	name string
	kind string
	uid  uint32
}

// The golden cases of fixtures/git/cases.json run through DecideGit with a file system described by the case.
func TestGitDecisionsEqualTheGoldens(t *testing.T) {
	var cases struct {
		Cases []struct {
			ID      string            `json:"id"`
			Dir     string            `json:"dir"`
			Entries map[string]string `json:"entries"`
			Owner   string            `json:"owner"`
			Foreign []string          `json:"foreign"`
			Files   map[string]string `json:"files"`
			Config  string            `json:"config"`
		} `json:"cases"`
	}
	readJSON(t, "fixtures/git/cases.json", &cases)
	var golden map[string]map[string]any
	readJSON(t, "fixtures/git/cases.golden.json", &golden)
	var g GitSafety
	if err := Load().RawSection("gitSafety", &g); err != nil {
		t.Fatal(err)
	}
	for _, c := range cases.Cases {
		// real directory tree with the same shape, so that lstat, ownership and reads are the product's own
		root := t.TempDir()
		real := func(p string) string { return filepath.Join(root, p) }
		// the text of a file: `files`, else (the configuration of the repository above the case directory) `config`
		body := func(p string) string {
			if s, ok := c.Files[p]; ok {
				if strings.HasSuffix(p, "/.git") || strings.HasSuffix(p, "/commondir") || strings.HasSuffix(p, "/gitdir") {
					s = strings.ReplaceAll(s, "/w/", root+"/w/") // absolute paths of the fixture name the temporary tree
				}
				return s
			}
			if strings.HasSuffix(p, "/.git/config") {
				return c.Config
			}
			return ""
		}
		paths := make([]string, 0, len(c.Entries))
		for p := range c.Entries {
			paths = append(paths, p)
		}
		sort.Strings(paths)
		for _, p := range paths { // directories and files first, links last (a link replaces what lies below it)
			if c.Entries[p] == "link" {
				continue
			}
			switch c.Entries[p] {
			case "dir":
				_ = os.MkdirAll(real(p), 0o755)
			case "file":
				_ = os.MkdirAll(filepath.Dir(real(p)), 0o755)
				_ = os.WriteFile(real(p), []byte(body(p)), 0o644)
			}
		}
		for _, p := range paths {
			if c.Entries[p] != "link" {
				continue
			}
			_ = os.RemoveAll(real(p))
			_ = os.MkdirAll(filepath.Dir(real(p)), 0o755)
			if strings.HasSuffix(p, "/config") {
				_ = os.WriteFile(root+"/target", []byte(c.Config), 0o644)
				_ = os.Symlink(root+"/target", real(p))
			} else if strings.HasSuffix(p, "/config.worktree") {
				_ = os.WriteFile(root+"/target", []byte("[core]\n"), 0o644)
				_ = os.Symlink(root+"/target", real(p))
			} else {
				_ = os.Symlink(root, real(p))
			}
		}
		v := osView()
		if c.Owner == "other" {
			v.Uid = os.Geteuid() + 1
		}
		foreign := map[string]bool{}
		for _, p := range c.Foreign {
			foreign[real(p)] = true
		}
		if len(foreign) > 0 {
			v.Foreign = func(p string) bool { return foreign[p] }
		}
		d := g.DecideGit(real(c.Dir), v)
		want := golden[c.ID]
		wantRun := want["decision"] == "run"
		reason, _ := want["reason"].(string)
		if d.Run != wantRun || (!wantRun && d.Reason != reason) {
			t.Errorf("%s: got run=%v reason=%q key=%q, golden %v", c.ID, d.Run, d.Reason, d.Key, want)
			continue
		}
		if k, _ := want["key"].(string); k != "" && d.Key != k {
			t.Errorf("%s: key %q want %q", c.ID, d.Key, k)
		}
		if wantRun {
			for member, got := range map[string]string{"gitDir": d.GitDir, "commonDir": d.CommonDir, "workTree": d.WorkTree} {
				if w, _ := want[member].(string); real(w) != got {
					t.Errorf("%s: %s %q want %q", c.ID, member, got, real(w))
				}
			}
		}
	}
}

func gitOK(t *testing.T) string {
	t.Helper()
	p, err := exec.LookPath("git")
	if err != nil {
		t.Skip("git is not installed")
	}
	return p
}

// markerRepo builds a real repository whose configuration holds one vector that names `touch <marker>`.
func markerRepo(t *testing.T, vector string) (dir, marker string) {
	t.Helper()
	git := gitOK(t)
	dir = t.TempDir()
	marker = filepath.Join(t.TempDir(), "PWNED")
	run := func(args ...string) {
		c := exec.Command(git, args...)
		c.Dir = dir
		c.Env = []string{"PATH=" + os.Getenv("PATH"), "HOME=" + t.TempDir(), "GIT_CONFIG_NOSYSTEM=1", "GIT_AUTHOR_NAME=a", "GIT_AUTHOR_EMAIL=a@b", "GIT_COMMITTER_NAME=a", "GIT_COMMITTER_EMAIL=a@b"}
		if out, err := c.CombinedOutput(); err != nil {
			t.Fatalf("git %v: %v %s", args, err, out)
		}
	}
	run("init", "-q")
	os.WriteFile(filepath.Join(dir, "a.txt"), []byte("one\n"), 0o644)
	touched := filepath.Join(dir, "c.txt")
	os.WriteFile(touched, []byte("same\n"), 0o644)
	run("add", "a.txt", "c.txt")
	run("commit", "-q", "-m", "x")
	// Only the time of c.txt changes: plain git status then always refreshes and writes the index, which is what runs
	// the post-index-change hook. Without it the hook ran only when all files fell into one clock tick.
	past := time.Now().Add(-time.Hour)
	if err := os.Chtimes(touched, past, past); err != nil {
		t.Fatal(err)
	}
	os.WriteFile(filepath.Join(dir, "a.txt"), []byte("two\n"), 0o644) // stat-dirty, so that filters and fsmonitor are consulted
	os.WriteFile(filepath.Join(dir, "b.txt"), []byte("new\n"), 0o644)
	cmd := "touch " + marker
	switch vector {
	case "fsmonitor":
		run("config", "core.fsmonitor", cmd+";false")
	case "filter":
		run("config", "filter.x.clean", cmd+";cat")
		os.WriteFile(filepath.Join(dir, ".gitattributes"), []byte("a.txt filter=x\n"), 0o644)
	case "include":
		os.WriteFile(filepath.Join(dir, ".git", "evil"), []byte("[core]\n\tfsmonitor = "+cmd+";false\n"), 0o644)
		run("config", "include.path", "evil")
	case "hook":
		os.MkdirAll(filepath.Join(dir, "hk"), 0o755)
		os.WriteFile(filepath.Join(dir, "hk", "post-index-change"), []byte("#!/bin/sh\n"+cmd+"\n"), 0o755)
		run("config", "core.hooksPath", filepath.Join(dir, "hk"))
	case "hookspath":
		os.MkdirAll(filepath.Join(dir, "hk"), 0o755)
		os.WriteFile(filepath.Join(dir, "hk", "fsmonitor-watchman"), []byte("#!/bin/sh\n"+cmd+"\n"), 0o755)
		run("config", "core.hooksPath", filepath.Join(dir, "hk"))
		run("config", "core.fsmonitor", filepath.Join(dir, "hk", "fsmonitor-watchman"))
	case "clean":
	default:
		t.Fatal("unknown vector " + vector)
	}
	return dir, marker
}

func runHelper(t *testing.T, dir string, args ...string) (code int, out, errs string) {
	t.Helper()
	r := NewRunner("")
	r.Getenv = func(k string) string {
		if k == "HOME" {
			return t.TempDir()
		}
		return os.Getenv(k)
	}
	var so, se bytes.Buffer
	code = r.GitStatus(append(args, dir), &so, &se)
	return code, so.String(), se.String()
}

// B1: every vector of a repository's own configuration that names a program is refused or neutralized and no marker
// appears; the negative control (plain git status in the same repository) creates the marker, so the test would
// notice a missing protection. Version 3 (F8): core.fsmonitor and core.hooksPath may stand in the configuration
// because the command line of the helper overrides them for the call: the status is shown, the marker is not made.
func TestGitStatusRunsNothingThatTheRepositoryNames(t *testing.T) {
	git := gitOK(t)
	for _, vec := range []string{"fsmonitor", "filter", "include", "hookspath", "hook"} {
		t.Run(vec, func(t *testing.T) {
			dir, marker := markerRepo(t, vec)
			code, out, errs := runHelper(t, dir, "--short")
			if vec == "fsmonitor" || vec == "hookspath" || vec == "hook" { // allowed, overridden by -c: the override always wins
				if code != 0 || !strings.Contains(out, " M a.txt") {
					t.Fatalf("an overridden key refused the repository: code %d out %q err %q", code, out, errs)
				}
			} else if code != 5 || out != "" || !strings.Contains(errs, "git status not shown") {
				t.Fatalf("code %d out %q err %q", code, out, errs)
			}
			if _, err := os.Stat(marker); err == nil {
				t.Fatal("a program named by the repository ran")
			}
			// negative control: without the protection the same repository runs its program
			c := exec.Command(git, "status", "--short")
			c.Dir = dir
			c.Env = []string{"PATH=" + os.Getenv("PATH"), "HOME=" + t.TempDir()}
			_ = c.Run()
			if _, err := os.Stat(marker); err != nil {
				t.Fatalf("negative control: the vector %s does not fire in plain git status (%v); the test proves nothing", vec, err)
			}
		})
	}
}

// X2: the environment of the caller never reaches git. GIT_CONFIG_COUNT entries are read after `-c` and would win
// over core.fsmonitor=false; plain git with the same environment runs the marker (negative control).
func TestGitDoesNotInheritTheEnvironmentOfTheCaller(t *testing.T) {
	git := gitOK(t)
	dir, marker := markerRepo(t, "clean")
	inject := []string{"GIT_CONFIG_COUNT=1", "GIT_CONFIG_KEY_0=core.fsmonitor", "GIT_CONFIG_VALUE_0=touch " + marker + ";false"}
	for _, e := range inject {
		k, v, _ := strings.Cut(e, "=")
		t.Setenv(k, v)
	}
	r := NewRunner("")
	r.Getenv = func(k string) string {
		if k == "HOME" {
			return t.TempDir()
		}
		return os.Getenv(k)
	}
	var so, se bytes.Buffer
	if code := r.GitStatus([]string{"--short", dir}, &so, &se); code != 0 || !strings.Contains(so.String(), " M a.txt") {
		t.Fatalf("code %d out %q err %q", code, so.String(), se.String())
	}
	if _, err := os.Stat(marker); err == nil {
		t.Fatal("a GIT_CONFIG_COUNT entry of the caller reached git and ran its program")
	}
	c := exec.Command(git, "status", "--short")
	c.Dir = dir
	c.Env = append([]string{"PATH=" + os.Getenv("PATH"), "HOME=" + t.TempDir()}, inject...)
	_ = c.Run()
	if _, err := os.Stat(marker); err != nil {
		t.Fatalf("negative control: plain git does not run the injected program (%v); the test proves nothing", err)
	}
}

func TestGitStatusShowsACleanRepository(t *testing.T) {
	dir, _ := markerRepo(t, "clean")
	code, out, errs := runHelper(t, dir, "--short", "--with-branch")
	if code != 0 || !strings.Contains(out, "## ") || !strings.Contains(out, " M a.txt") || !strings.Contains(out, "?? b.txt") {
		t.Fatalf("code %d out %q err %q", code, out, errs)
	}
	code, out, _ = runHelper(t, dir, "--porcelain", "--no-renames", "--ignored")
	if code != 0 || !strings.Contains(out, " M a.txt") {
		t.Fatalf("porcelain %d %q", code, out)
	}
	if code, out, _ = runHelper(t, dir, "--branch-name"); code != 0 || strings.TrimSpace(out) == "" {
		t.Fatalf("branch %d %q", code, out)
	}
	sub := filepath.Join(dir, "sub")
	os.Mkdir(sub, 0o755)
	if code, out, _ = runHelper(t, sub, "--prefix"); code != 0 || strings.TrimSpace(out) != "sub/" {
		t.Fatalf("prefix %d %q", code, out)
	}
}

func TestGitStatusOfANonRepositoryIsSilent(t *testing.T) {
	code, out, errs := runHelper(t, t.TempDir(), "--short")
	if code != 1 || out != "" || errs != "" {
		t.Fatalf("%d %q %q", code, out, errs)
	}
}

// The environment of the git child is the allowlist (gitSafety.environment): no GIT_* variable of the caller.
func TestGitEnvironmentIsTheAllowlist(t *testing.T) {
	d := GitDecision{GitDir: "/w/r/.git", WorkTree: "/w/r"}
	env := gitEnv(func(k string) string {
		return map[string]string{"HOME": "/h", "GIT_SSH_COMMAND": "evil", "LANG": "C"}[k]
	}, d, "/usr/bin")
	got := strings.Join(env, "\n")
	for _, want := range []string{"GIT_NO_LAZY_FETCH=1", "GIT_NO_REPLACE_OBJECTS=1", "GIT_OPTIONAL_LOCKS=0", "GIT_DIR=/w/r/.git", "GIT_WORK_TREE=/w/r", "HOME=/h"} {
		if !strings.Contains(got, want) {
			t.Errorf("missing %s in %s", want, got)
		}
	}
	if strings.Contains(got, "GIT_SSH_COMMAND") {
		t.Error("a GIT_ variable of the caller reached git")
	}
}

// gitIn runs git for a test and fails on an error.
func gitIn(t *testing.T, dir string, args ...string) string {
	t.Helper()
	c := exec.Command(gitOK(t), args...)
	c.Dir = dir
	c.Env = []string{"PATH=" + os.Getenv("PATH"), "HOME=" + t.TempDir(), "GIT_CONFIG_NOSYSTEM=1", "GIT_AUTHOR_NAME=a", "GIT_AUTHOR_EMAIL=a@b",
		"GIT_COMMITTER_NAME=a", "GIT_COMMITTER_EMAIL=a@b", "GIT_ALLOW_PROTOCOL=file"}
	out, err := c.CombinedOutput()
	if err != nil {
		t.Fatalf("git %v: %v %s", args, err, out)
	}
	return string(out)
}

// sourceRepo is a repository with one commit that others clone or add as a submodule.
func sourceRepo(t *testing.T, filter bool) string {
	dir := t.TempDir()
	gitIn(t, dir, "init", "-q")
	if filter { // the source of a partial clone; its own configuration is not the one that the helper checks
		gitIn(t, dir, "config", "uploadpack.allowFilter", "true")
	}
	_ = os.WriteFile(filepath.Join(dir, "a.txt"), []byte("one\n"), 0o644)
	_ = os.MkdirAll(filepath.Join(dir, "d"), 0o755)
	_ = os.WriteFile(filepath.Join(dir, "d", "x.txt"), []byte("x\n"), 0o644)
	gitIn(t, dir, "add", ".")
	gitIn(t, dir, "commit", "-q", "-m", "x")
	return dir
}

func dirty(t *testing.T, dir string) {
	t.Helper()
	if err := os.WriteFile(filepath.Join(dir, "a.txt"), []byte("two\n"), 0o644); err != nil {
		t.Fatal(err)
	}
}

// F8: the repositories that people really have show their status: clones, linked worktrees, submodule directories,
// sparse checkouts and the configuration that tools write.
func TestGitStatusOfOrdinaryRepositories(t *testing.T) {
	gitOK(t)
	src := sourceRepo(t, true)
	show := func(t *testing.T, dir string) {
		t.Helper()
		dirty(t, dir)
		code, out, errs := runHelper(t, dir, "--short")
		if code != 0 || !strings.Contains(out, " M a.txt") {
			t.Fatalf("not shown: code %d out %q err %q", code, out, errs)
		}
		if code, out, errs = runHelper(t, dir, "--porcelain", "--no-renames"); code != 0 || !strings.Contains(out, " M a.txt") {
			t.Fatalf("porcelain: code %d out %q err %q", code, out, errs)
		}
		if code, out, _ = runHelper(t, dir, "--branch-name"); code != 0 || strings.TrimSpace(out) == "" {
			t.Fatalf("branch-name: code %d out %q", code, out)
		}
	}
	t.Run("shallow clone", func(t *testing.T) {
		d := filepath.Join(t.TempDir(), "c")
		gitIn(t, t.TempDir(), "clone", "-q", "--depth", "1", "file://"+src, d)
		show(t, d)
	})
	t.Run("partial clone", func(t *testing.T) {
		d := filepath.Join(t.TempDir(), "c")
		gitIn(t, t.TempDir(), "clone", "-q", "--filter=blob:none", "file://"+src, d)
		show(t, d)
	})
	t.Run("linked worktree", func(t *testing.T) {
		main := sourceRepo(t, false)
		wt := filepath.Join(t.TempDir(), "wt")
		gitIn(t, main, "worktree", "add", "-q", wt, "-b", "other")
		show(t, wt)
		sub := filepath.Join(wt, "d")
		if code, out, _ := runHelper(t, sub, "--prefix"); code != 0 || strings.TrimSpace(out) != "d/" {
			t.Fatalf("prefix in a worktree: %d %q", code, out)
		}
		show(t, main) // the main checkout of a repository that has a worktree
	})
	t.Run("submodule directory", func(t *testing.T) {
		super := sourceRepo(t, false)
		gitIn(t, super, "-c", "protocol.file.allow=always", "submodule", "add", "-q", "file://"+src, "sub")
		gitIn(t, super, "commit", "-q", "-m", "sub")
		show(t, filepath.Join(super, "sub"))
		show(t, super)
	})
	t.Run("sparse checkout", func(t *testing.T) {
		d := filepath.Join(t.TempDir(), "c")
		gitIn(t, t.TempDir(), "clone", "-q", "file://"+src, d)
		gitIn(t, d, "sparse-checkout", "init", "--cone")
		gitIn(t, d, "sparse-checkout", "set", "d")
		if _, err := os.Stat(filepath.Join(d, ".git", "config.worktree")); err != nil {
			t.Fatalf("git wrote no config.worktree: the test would prove nothing (%v)", err)
		}
		dirty(t, d)
		code, out, errs := runHelper(t, d, "--short")
		if code != 0 { // a.txt is outside the cone: the status is shown (clean or not), what matters is that it is not refused
			t.Fatalf("a sparse checkout was refused: code %d out %q err %q", code, out, errs)
		}
	})
	t.Run("keys that tools write", func(t *testing.T) {
		d := filepath.Join(t.TempDir(), "c")
		gitIn(t, t.TempDir(), "clone", "-q", "file://"+src, d)
		for _, kv := range [][2]string{{"pull.rebase", "true"}, {"fetch.prune", "true"}, {"remote.origin.prune", "true"}, {"remote.origin.gh-resolved", "base"},
			{"branch.master.vscode-merge-base", "origin/master"}, {"lfs.repositoryformatversion", "0"}, {"lfs.https://x.invalid/info/lfs.access", "basic"},
			{"commit.gpgsign", "false"}, {"user.signingkey", "ABCD"}, {"gc.auto", "0"}, {"rerere.enabled", "true"}, {"core.editor", "vi"},
			{"core.hooksPath", ".husky"}, {"user.name", "x y"}} {
			gitIn(t, d, "config", "--local", kv[0], kv[1])
		}
		show(t, d)
	})
	t.Run("a linked worktree whose common configuration names a filter", func(t *testing.T) {
		main := sourceRepo(t, false)
		wt := filepath.Join(t.TempDir(), "wt")
		gitIn(t, main, "worktree", "add", "-q", wt, "-b", "other")
		marker := filepath.Join(t.TempDir(), "PWNED")
		gitIn(t, main, "config", "filter.x.clean", "touch "+marker+";cat")
		_ = os.WriteFile(filepath.Join(wt, ".gitattributes"), []byte("a.txt filter=x\n"), 0o644)
		dirty(t, wt)
		code, out, errs := runHelper(t, wt, "--short")
		if code != 5 || out != "" || !strings.Contains(errs, "repository_config_unsafe") {
			t.Fatalf("code %d out %q err %q", code, out, errs)
		}
		if _, err := os.Stat(marker); err == nil {
			t.Fatal("the filter of the common configuration ran")
		}
		c := exec.Command(gitOK(t), "status", "--short")
		c.Dir = wt
		c.Env = []string{"PATH=" + os.Getenv("PATH"), "HOME=" + t.TempDir()}
		_ = c.Run()
		if _, err := os.Stat(marker); err != nil {
			t.Fatalf("negative control: plain git does not run the filter in the worktree (%v)", err)
		}
	})
}

// F19: what git parses is what the helper reads: a quote in a value on a header line and a value continued over
// two lines do not refuse a repository; the same bytes are read by git (comparison with `git config --list`).
func TestParseConfigKeysAgreesWithGit(t *testing.T) {
	git := gitOK(t)
	frag := []string{"[core]\n", "[remote \"origin\"]\n", "[Filter \"x\"]\n", "[a.b]\n", "[core] bare = false\n", "\tkey = v\n", "\tclean = \"a b\"\n",
		"\tx = a \\\n", "  cont\n", "# c \\\n", ";c\n", "\tflag\n", "[x \"y\\\"z\"]\n", "\tq = \"unterminated\n", "\te = a\\qb\n", "\tv = a # c\n",
		"[ core ]\n", "[core \"s\"] k = v\n", "\n", "\tname=val\n", "\ty = \"x\\\"y\"\n", "[core\n", "\tz = \\\n[filter \"q\"] clean = c\n", "\tw = a\tb  c\n",
		"\tk2 = \\\\\n", "[sec \"a b\"]\n", "\tK-1 = 1\n", "\t1bad = 1\n", "x = 1\n"}
	seed := uint64(7)
	next := func(n int) int {
		seed = seed*6364136223846793005 + 1442695040888963407
		return int((seed >> 33) % uint64(n))
	}
	dir := t.TempDir()
	for i := 0; i < 600; i++ {
		var sb strings.Builder
		for j, n := 0, 1+next(7); j < n; j++ {
			sb.WriteString(frag[next(len(frag))])
		}
		text := sb.String()
		f := filepath.Join(dir, "c")
		_ = os.WriteFile(f, []byte(text), 0o644)
		out, err := exec.Command(git, "config", "-f", f, "--list", "--name-only", "-z").Output()
		keys, ok := ParseConfigKeys(text)
		if err != nil || !ok {
			continue // git refuses it, or we are stricter (a key before a header): the safe side
		}
		var want []string
		for _, k := range strings.Split(string(out), "\x00") {
			if k != "" {
				want = append(want, k)
			}
		}
		var got []string
		for _, k := range keys {
			got = append(got, k.Full())
		}
		if strings.Join(got, "\n") != strings.Join(want, "\n") {
			t.Fatalf("config %q: git reads %q, the parser reads %q", text, want, got)
		}
	}
}
