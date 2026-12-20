package preview

import (
	"bytes"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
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
		for p, kind := range c.Entries {
			switch kind {
			case "dir":
				_ = os.MkdirAll(real(p), 0o755)
			case "file":
				_ = os.MkdirAll(filepath.Dir(real(p)), 0o755)
				body := ""
				if strings.HasSuffix(p, "/.git/config") {
					body = c.Config
				}
				_ = os.WriteFile(real(p), []byte(body), 0o644)
			case "link":
				_ = os.MkdirAll(filepath.Dir(real(p)), 0o755)
				if strings.HasSuffix(p, "/config") {
					_ = os.WriteFile(root+"/target", []byte(c.Config), 0o644)
					_ = os.Symlink(root+"/target", real(p))
				} else {
					_ = os.Symlink(root, real(p))
				}
			}
		}
		for p, kind := range c.Entries { // a .git file after the directories exist
			if kind == "file" && strings.HasSuffix(p, "/.git") {
				_ = os.WriteFile(real(p), []byte("gitdir: ../elsewhere\n"), 0o644)
			}
		}
		v := osView()
		if c.Owner == "other" {
			v.Uid = os.Geteuid() + 1
		}
		d := g.DecideGit(real(c.Dir), v)
		want := golden[c.ID]
		wantRun := want["decision"] == "run"
		reason, _ := want["reason"].(string)
		if d.Run != wantRun || (!wantRun && d.Reason != reason) {
			t.Errorf("%s: got run=%v reason=%q, golden %v", c.ID, d.Run, d.Reason, want)
		}
		if k, _ := want["key"].(string); k != "" && d.Key != k {
			t.Errorf("%s: key %q want %q", c.ID, d.Key, k)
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
	run("add", "a.txt")
	run("commit", "-q", "-m", "x")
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

// B1: every vector of a repository's own configuration is refused and no marker appears; the negative control
// (plain git status in the same repository) creates the marker, so the test would notice a missing protection.
func TestGitStatusRunsNothingThatTheRepositoryNames(t *testing.T) {
	git := gitOK(t)
	for _, vec := range []string{"fsmonitor", "filter", "include", "hookspath"} {
		t.Run(vec, func(t *testing.T) {
			dir, marker := markerRepo(t, vec)
			code, out, errs := runHelper(t, dir, "--short")
			if code != 5 || out != "" || !strings.Contains(errs, "git status not shown") {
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
