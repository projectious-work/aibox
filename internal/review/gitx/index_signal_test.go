package gitx

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"testing"
	"time"
)

// RV-127: the context that SIGINT, SIGTERM and SIGHUP cancel ends the copy of a large index between two blocks.
func TestCopyIndexEndsWhenCancelled(t *testing.T) {
	dir := t.TempDir()
	from, to := filepath.Join(dir, "index"), filepath.Join(dir, "copy")
	if err := os.WriteFile(from, []byte("DIRC"), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := os.Truncate(from, IndexBound); err != nil { // sparse
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	go func() {
		for { // cancel once the copy has begun
			if fi, err := os.Stat(to); err == nil && fi.Size() > indexBlock {
				cancel()
				return
			}
			time.Sleep(time.Millisecond)
		}
	}()
	start := time.Now()
	err := copyIndex(ctx, from, to)
	if !errors.Is(err, context.Canceled) {
		t.Fatalf("copyIndex: %v, want the cancelled context", err)
	}
	fi, err := os.Stat(to)
	if err != nil {
		t.Fatal(err)
	}
	if fi.Size() >= IndexBound || time.Since(start) > 2*time.Second {
		t.Errorf("copied %d bytes in %s after a cancel", fi.Size(), time.Since(start))
	}
}
