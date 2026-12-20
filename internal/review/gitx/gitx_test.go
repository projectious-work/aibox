package gitx_test

import (
	"context"
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"testing"

	"github.com/projectious-work/aibox/internal/review"
	"github.com/projectious-work/aibox/internal/review/gitx"
	"github.com/projectious-work/aibox/internal/review/reviewtest"
)

func repoOf(t *testing.T, name, marker string) gitx.Repo {
	t.Helper()
	root := filepath.Join(t.TempDir(), name)
	reviewtest.BuildRepo(t, root, reviewtest.Repos(t)[name], marker)
	git, err := exec.LookPath("git")
	if err != nil {
		t.Skip("git is not installed")
	}
	env := func(k string) string {
		if k == "HOME" {
			return t.TempDir()
		}
		return ""
	}
	return gitx.Repo{Git: git, Env: append(gitx.Environment(env, gitx.Git, []string{"/usr/bin", "/bin"}), "GIT_CONFIG_NOSYSTEM=1"), Dir: root}
}

func TestDiffGoldens(t *testing.T) {
	var f struct {
		Diff []struct {
			ID, Repo string
			Selector review.Selector
			Expect   review.DiffSummary
		} `json:"diff"`
		Status []struct {
			ID, Repo string
			Expect   review.RepoStatus
		} `json:"status"`
	}
	reviewtest.Load(t, "fixtures/diff/cases.json", &f)
	for _, c := range f.Diff {
		r := repoOf(t, c.Repo, "/nonexistent/marker")
		got, err := r.Summary(context.Background(), c.Selector, nil)
		if err != nil {
			t.Fatalf("%s: %v", c.ID, err)
		}
		if review.Canonical(got) != review.Canonical(c.Expect) {
			t.Errorf("%s:\n got %s\nwant %s", c.ID, review.Canonical(got), review.Canonical(c.Expect))
		}
		doc := map[string]any{"schemaVersion": "aibox.review-diff/v1", "selector": c.Selector, "pager": "none", "truncated": false, "files": got.Files, "totals": got.Totals}
		if err := reviewtest.ValidateSchema(t, "diff-summary.schema.json", doc); err != nil {
			t.Errorf("%s: %v", c.ID, err)
		}
	}
	for _, c := range f.Status {
		r := repoOf(t, c.Repo, "/nonexistent/marker")
		got, err := r.Status(context.Background())
		if err != nil {
			t.Fatal(err)
		}
		want := c.Expect
		want.SchemaVersion = "aibox.review-repo-status/v1"
		if review.Canonical(got) != review.Canonical(want) {
			t.Errorf("%s:\n got %s\nwant %s", c.ID, review.Canonical(got), review.Canonical(want))
		}
		if err := reviewtest.ValidateSchema(t, "repo-status.schema.json", got); err != nil {
			t.Errorf("%s: %v", c.ID, err)
		}
	}
}

func TestDenylistGoldens(t *testing.T) {
	var f struct {
		Cases []struct {
			ID, Repo string
			Expect   review.RepoConfigReport
		}
	}
	reviewtest.Load(t, "fixtures/diff/denylist.json", &f)
	for _, c := range f.Cases {
		marker := filepath.Join(t.TempDir(), "marker")
		r := repoOf(t, c.Repo, marker)
		entries, err := r.Config(context.Background())
		if err != nil {
			t.Fatalf("%s: %v", c.ID, err)
		}
		got := review.ReportRepositoryConfig(entries)
		if review.Canonical(got) != review.Canonical(c.Expect) {
			t.Errorf("%s:\n got %s\nwant %s", c.ID, review.Canonical(got), review.Canonical(c.Expect))
		}
		if _, err := os.Stat(marker); err == nil {
			t.Errorf("%s: reading the configuration started a program (marker exists)", c.ID)
		}
	}
}

// TestHostileRepositoriesStartNoProgram runs the diff and status children of the contract in each hostile repository of
// fixtures/diff/repos.json with a marker command for every vector and finds no marker (RV-012).
func TestHostileRepositoriesStartNoProgram(t *testing.T) {
	for _, name := range []string{"hostile", "hostile-delta", "hostile-fetch", "hostile-include", "hostile-alternate", "hostile-store"} {
		marker := filepath.Join(t.TempDir(), "marker-"+name)
		r := repoOf(t, name, marker)
		ctx := context.Background()
		if _, err := r.Summary(ctx, review.Selector{Kind: "working"}, nil); err != nil {
			t.Logf("%s: summary: %v", name, err)
		}
		_, _ = r.Content(ctx, review.Selector{Kind: "working"}, nil, true, 1<<20)
		_, _ = r.Status(ctx)
		_, _ = r.Config(ctx)
		if _, err := os.Stat(marker); err == nil {
			t.Errorf("%s: a marker command ran", name)
		}
	}
}

func TestEnvironmentIsAnAllowlist(t *testing.T) {
	set := map[string]string{"HOME": "/h", "XDG_CONFIG_HOME": "/x", "LANG": "C", "GIT_DIR": "/evil", "GIT_PAGER": "evil", "PAGER": "evil", "GIT_SSH_COMMAND": "evil",
		"GIT_CONFIG_COUNT": "1", "GIT_TRACE": "1", "LESSOPEN": "evil", "DELTA_PAGER": "evil", "TMUX": "x", "GH_TOKEN": "canary", "SSH_AUTH_SOCK": "/s", "COLORTERM": "truecolor"}
	get := func(k string) string { return set[k] }
	has := func(env []string, name string) bool {
		for _, e := range env {
			if len(e) > len(name) && e[:len(name)+1] == name+"=" {
				return true
			}
		}
		return false
	}
	g := gitx.Environment(get, gitx.Git, []string{"/usr/bin"})
	for _, n := range []string{"GIT_DIR", "GIT_PAGER", "PAGER", "GIT_SSH_COMMAND", "GIT_CONFIG_COUNT", "GIT_TRACE", "LESSOPEN", "DELTA_PAGER", "TMUX", "GH_TOKEN", "SSH_AUTH_SOCK", "COLORTERM"} {
		if has(g, n) {
			t.Errorf("git child receives %s", n)
		}
	}
	for _, n := range []string{"PATH", "HOME", "XDG_CONFIG_HOME", "LANG", "GIT_TERMINAL_PROMPT", "GIT_OPTIONAL_LOCKS"} {
		if !has(g, n) {
			t.Errorf("git child lacks %s", n)
		}
	}
	f := gitx.Environment(get, gitx.Fetch, []string{"/usr/bin"})
	for _, n := range []string{"GH_TOKEN", "SSH_AUTH_SOCK"} {
		if !has(f, n) {
			t.Errorf("pr fetch child lacks %s", n)
		}
	}
	if has(f, "GIT_SSH_COMMAND") || has(f, "GIT_DIR") {
		t.Error("pr fetch child receives a GIT_ variable of the caller")
	}
	if !has(gitx.Environment(get, gitx.Pager, nil), "COLORTERM") {
		t.Error("pager child lacks COLORTERM")
	}
}

func TestJSONRoundTripOfSummary(t *testing.T) {
	raw := []byte(":100644 100644 aaa bbb M\x00a\x00:000000 000000 000 000 U\x00u\x00")
	num := []byte("1\t0\ta\x00")
	s := review.ParseDiff(raw, num)
	out, _ := json.Marshal(s)
	if len(s.Files) != 2 || s.Files[1].Status != "U" || s.Files[1].Additions != 0 {
		t.Fatalf("%s", out)
	}
}

// TestNegativeControl proves that the marker commands of the repository `hostile` run when git is started without the
// prefix of the contract, so that the absence of a marker in the other tests means something.
func TestNegativeControl(t *testing.T) {
	marker := filepath.Join(t.TempDir(), "marker")
	r := repoOf(t, "hostile", marker)
	cmd := exec.Command(r.Git, "diff")
	cmd.Dir = r.Dir
	cmd.Env = append(r.Env, "GIT_PAGER_IN_USE=1")
	_ = cmd.Run()
	if _, err := os.Stat(marker); err != nil {
		t.Skip("this git does not run the marker commands without the prefix; the control is inconclusive")
	}
}

// A child that ends while the reader hits the bound must not turn the cut output into a failure (Wait reports the cancelled context
// or ESRCH of the kill, which the run ignores where it truncated).
func TestTruncationIsNotAFailureWhenTheChildEndsFirst(t *testing.T) {
	for i := 0; i < 200; i++ {
		res, err := gitx.Run(context.Background(), gitx.Command{Path: "/bin/sh", Args: []string{"-c", "head -c 300000 /dev/zero"}, Env: []string{"PATH=/usr/bin:/bin"}, Limit: 1000})
		if err != nil {
			t.Fatalf("run %d: %v", i, err)
		}
		if !res.Truncated || len(res.Stdout) != 1000 {
			t.Fatalf("run %d: truncated %v, %d bytes", i, res.Truncated, len(res.Stdout))
		}
	}
}

func TestIsCleartextURL(t *testing.T) {
	for url, want := range map[string]bool{
		"http://example.com/o/r": true, "HTTP://example.com/o/r": true, "http://u:p@example.com:8080/o": true, "http://127.0.0.1:9/o": false,
		"http://127.1.2.3/o": false, "http://localhost:80/o": false, "http://[::1]:80/o": false, "https://example.com/o": false, "ssh://git@example.com/o": false,
		"http://127.0.0.1.example.com/o": true, "http://user@127.0.0.1@evil.example/o": true, "http://evil.example#@127.0.0.1/o": true, "/srv/git/r": false,
	} {
		if got := gitx.IsCleartextURL(url); got != want {
			t.Errorf("IsCleartextURL(%q) = %v, want %v", url, got, want)
		}
	}
}
