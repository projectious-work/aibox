package doctor

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"syscall"
	"testing"
	"time"
)

func canonical(t *testing.T) string {
	t.Helper()
	dir, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	return dir
}

// m14: a link to a sibling directory whose name starts with the name of the root leaves the project.
func TestLinkToASiblingWithTheSamePrefixLeavesTheProject(t *testing.T) {
	parent := canonical(t)
	root, sibling := filepath.Join(parent, "p"), filepath.Join(parent, "p-x")
	for _, d := range []string{root, sibling} {
		if err := os.Mkdir(d, 0o755); err != nil {
			t.Fatal(err)
		}
	}
	if err := os.WriteFile(filepath.Join(sibling, "secret"), []byte("x"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(sibling, filepath.Join(root, "link")); err != nil {
		t.Fatal(err)
	}
	p := NewOSProject(root)
	if _, err := p.Stat("link/secret"); !errors.Is(err, ErrEscape) {
		t.Fatalf("Stat: %v", err)
	}
	if _, err := p.Read("link/secret"); !errors.Is(err, ErrEscape) {
		t.Fatalf("Read: %v", err)
	}
}

// F13: a dangling link is its own answer, not "leaves the project" and not a file that exists.
func TestDanglingLink(t *testing.T) {
	root := canonical(t)
	if err := os.Symlink("nowhere", filepath.Join(root, "dangling")); err != nil {
		t.Fatal(err)
	}
	if _, err := NewOSProject(root).Stat("dangling"); !errors.Is(err, ErrDangling) {
		t.Fatalf("%v", err)
	}
	if _, err := NewOSProject(root).Stat("absent"); !errors.Is(err, ErrNotExist) {
		t.Fatalf("%v", err)
	}
}

// m13: the bound is 256 distinct files; a file read again is not a new file.
func TestFileBudgetCountsDistinctFiles(t *testing.T) {
	const budget = 256 // the contract's bound, not the constant of the product
	root := canonical(t)
	for i := 0; i < budget+1; i++ {
		if err := os.WriteFile(filepath.Join(root, fmt.Sprintf("f%03d", i)), []byte("x"), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	p := NewOSProject(root)
	for i := 0; i < budget; i++ {
		if _, err := p.Read(fmt.Sprintf("f%03d", i)); err != nil {
			t.Fatalf("file %d: %v", i, err)
		}
	}
	for i := 0; i < 3*budget; i++ {
		if _, err := p.Read("f000"); err != nil {
			t.Fatalf("a file read again was counted (%d): %v", i, err)
		}
	}
	if _, err := p.Read(fmt.Sprintf("f%03d", budget)); !errors.Is(err, ErrBudget) {
		t.Fatalf("the 257th file: %v", err)
	}
}

func TestFileOverTheBoundIsTooLarge(t *testing.T) {
	root := canonical(t)
	if err := os.WriteFile(filepath.Join(root, "big"), make([]byte, MaxFileBytes+1), 0o644); err != nil {
		t.Fatal(err)
	}
	if _, err := NewOSProject(root).Read("big"); !errors.Is(err, ErrTooLarge) {
		t.Fatalf("%v", err)
	}
}

// F17: a FIFO is never opened for reading by the project reader.
func TestFIFOIsNotOpened(t *testing.T) {
	root := canonical(t)
	if err := syscall.Mkfifo(filepath.Join(root, "fifo"), 0o644); err != nil {
		t.Fatal(err)
	}
	done := make(chan error, 1)
	go func() { _, err := NewOSProject(root).Read("fifo"); done <- err }()
	select {
	case err := <-done:
		if !errors.Is(err, ErrNotRegular) {
			t.Fatalf("%v", err)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("the reader blocked on a FIFO")
	}
}
