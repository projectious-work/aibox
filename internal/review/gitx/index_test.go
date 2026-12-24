package gitx_test

import (
	"bytes"
	"context"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/projectious-work/aibox/internal/review"
	"github.com/projectious-work/aibox/internal/review/gitx"
)

// indexRepo is a repository with a changed file, a touched text file and a touched binary file.
func indexRepo(t *testing.T) (gitx.Repo, string, func(...string)) {
	t.Helper()
	git, err := exec.LookPath("git")
	if err != nil {
		t.Skip("git is not installed")
	}
	root, home := t.TempDir(), t.TempDir()
	r := gitx.Repo{Git: git, Env: []string{"PATH=/usr/bin:/bin", "HOME=" + home, "GIT_CONFIG_NOSYSTEM=1", "GIT_OPTIONAL_LOCKS=0"}, Dir: root}
	do := func(args ...string) {
		t.Helper()
		cmd := exec.Command(git, append([]string{"-c", "user.name=a", "-c", "user.email=a@b"}, args...)...)
		cmd.Dir, cmd.Env = root, r.Env
		if out, err := cmd.CombinedOutput(); err != nil {
			t.Fatalf("git %v: %v\n%s", args, err, out)
		}
	}
	do("init", "-q")
	write(t, root, "changed", "one\n", time.Hour)
	write(t, root, "touched", "same\n", time.Hour)
	write(t, root, "touched.bin", "\x00\x01\x02", time.Hour)
	do("add", ".")
	do("commit", "-qm", "i")
	write(t, root, "changed", "two\n", 2*time.Hour)
	for _, name := range []string{"touched", "touched.bin"} {
		at := time.Now().Add(-2 * time.Hour)
		if err := os.Chtimes(filepath.Join(root, name), at, at); err != nil {
			t.Fatal(err)
		}
	}
	return r, root, do
}

func write(t *testing.T, root, name, content string, ago time.Duration) {
	t.Helper()
	p := filepath.Join(root, name)
	if err := os.WriteFile(p, []byte(content), 0o644); err != nil {
		t.Fatal(err)
	}
	at := time.Now().Add(-ago)
	if err := os.Chtimes(p, at, at); err != nil {
		t.Fatal(err)
	}
}

func read(t *testing.T, path string) []byte {
	t.Helper()
	b, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	return b
}

func onlyChanged(t *testing.T, r gitx.Repo) {
	t.Helper()
	sel := review.Selector{Kind: "worktree"}
	summary, err := r.Summary(context.Background(), sel, nil)
	if err != nil {
		t.Fatal(err)
	}
	if len(summary.Files) != 1 || summary.Files[0].Path != "changed" {
		t.Errorf("summary lists %+v, want only changed", summary.Files)
	}
	content, err := r.Content(context.Background(), sel, nil, false, 1<<20)
	if err != nil {
		t.Fatal(err)
	}
	if got := strings.Count(string(content.Stdout), "diff --git "); got != 1 {
		t.Errorf("%d files in the diff, want 1:\n%s", got, content.Stdout)
	}
}

// RV-018: a diff of a stat-dirty index writes neither .git/index nor the target of a link at that path.
func TestDiffLeavesIndexAndLinkTarget(t *testing.T) {
	for _, linked := range []bool{false, true} {
		r, root, _ := indexRepo(t)
		index := filepath.Join(root, ".git", "index")
		if linked {
			target := filepath.Join(t.TempDir(), "elsewhere")
			if err := os.Rename(index, target); err != nil {
				t.Fatal(err)
			}
			if err := os.Symlink(target, index); err != nil {
				t.Fatal(err)
			}
			index = target
		}
		before := read(t, index)
		onlyChanged(t, r)
		if !bytes.Equal(before, read(t, index)) {
			t.Errorf("linked=%v: the index was rewritten", linked)
		}
		if linked {
			if fi, err := os.Lstat(filepath.Join(root, ".git", "index")); err != nil || fi.Mode()&os.ModeSymlink == 0 {
				t.Errorf(".git/index is no longer the link: %v", err)
			}
		}
	}
}

// A change of the same size and file time as in the index is seen: the copy keeps the time of the index (racy git).
func TestDiffPrivateIndexSeesRacyChange(t *testing.T) {
	r, root, do := indexRepo(t)
	do("config", "core.trustctime", "false")
	do("config", "core.checkStat", "minimal")
	at := time.Now().Add(-time.Hour).Truncate(time.Second)
	file, index := filepath.Join(root, "changed"), filepath.Join(root, ".git", "index")
	for _, content := range []string{"aaa\n", "bbb\n"} {
		if err := os.WriteFile(file, []byte(content), 0o644); err != nil {
			t.Fatal(err)
		}
		if err := os.Chtimes(file, at, at); err != nil {
			t.Fatal(err)
		}
		if content == "aaa\n" {
			do("add", "changed")
			if err := os.Chtimes(index, at, at); err != nil {
				t.Fatal(err)
			}
		}
	}
	summary, err := r.Summary(context.Background(), review.Selector{Kind: "worktree"}, nil)
	if err != nil {
		t.Fatal(err)
	}
	if len(summary.Files) != 1 || summary.Files[0].Path != "changed" {
		t.Errorf("summary lists %+v, want the racy change of changed", summary.Files)
	}
}

// RV-129: an index beyond the bound, or a file that is no index, is not copied.
func TestDiffRefusesIndexBeyondBound(t *testing.T) {
	r, root, _ := indexRepo(t)
	index := filepath.Join(root, ".git", "index")
	target := filepath.Join(t.TempDir(), "large")
	if err := os.WriteFile(target, []byte("DIRC"), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := os.Truncate(target, 3<<30); err != nil { // sparse
		t.Fatal(err)
	}
	if err := os.Remove(index); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(target, index); err != nil {
		t.Fatal(err)
	}
	start := time.Now()
	_, err := r.Summary(context.Background(), review.Selector{Kind: "worktree"}, nil)
	var re *review.Error
	if !errors.As(err, &re) || re.Code != "bound_exceeded" {
		t.Errorf("sparse 3 GiB index: %v, want bound_exceeded", err)
	}
	if took := time.Since(start); took > time.Second {
		t.Errorf("the refusal took %s", took)
	}
	if err := os.WriteFile(target, []byte("not an index"), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := r.Summary(context.Background(), review.Selector{Kind: "worktree"}, nil); err == nil || !strings.Contains(err.Error(), "git index") {
		t.Errorf("a file that is no index: %v", err)
	}
}
