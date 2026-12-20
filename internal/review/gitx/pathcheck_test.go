package gitx

import (
	"os"
	"path/filepath"
	"testing"
)

func TestStrictWalk(t *testing.T) {
	root := t.TempDir()
	out := t.TempDir()
	must := func(err error) {
		t.Helper()
		if err != nil {
			t.Fatal(err)
		}
	}
	must(os.MkdirAll(filepath.Join(root, "refs", "aibox"), 0o755))
	if err := strictWalk(root, "refs/aibox/review/pr/7"); err != nil {
		t.Fatalf("absent tail is fine: %v", err)
	}
	must(os.Symlink(out, filepath.Join(root, "refs", "aibox", "review")))
	if err := strictWalk(root, "refs/aibox/review/pr/7"); err == nil {
		t.Fatal("a link in a parent is not refused")
	}
	must(os.Remove(filepath.Join(root, "refs", "aibox", "review")))
	must(os.MkdirAll(filepath.Join(root, "refs", "aibox", "review", "pr"), 0o755))
	must(os.Symlink(filepath.Join(out, "f"), filepath.Join(root, "refs", "aibox", "review", "pr", "7")))
	if err := strictWalk(root, "refs/aibox/review/pr/7"); err == nil {
		t.Fatal("a dangling link at the ref is not refused")
	}
}

func TestLenientCheck(t *testing.T) {
	root := t.TempDir()
	out := t.TempDir()
	real, _ := filepath.EvalSymlinks(root)
	must := func(err error) {
		t.Helper()
		if err != nil {
			t.Fatal(err)
		}
	}
	must(os.Mkdir(filepath.Join(root, "objects-real"), 0o755))
	must(os.Symlink(filepath.Join(root, "objects-real"), filepath.Join(root, "objects")))
	if err := lenientCheck(real, root, "objects", true); err != nil {
		t.Fatalf("a link inside the git directory stands: %v", err)
	}
	must(os.Remove(filepath.Join(root, "objects")))
	must(os.Symlink(out, filepath.Join(root, "objects")))
	if err := lenientCheck(real, root, "objects", true); err == nil {
		t.Fatal("a link that leaves the git directory is not refused")
	}
	if err := lenientCheck(real, root, "shallow", false); err != nil {
		t.Fatalf("an absent file is fine: %v", err)
	}
}
