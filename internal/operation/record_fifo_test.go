//go:build linux || darwin

package operation

import (
	"os"
	"path/filepath"
	"syscall"
	"testing"
	"time"
)

// F17: a FIFO in the record store must not block the reader, and a file that is
// not a valid record is counted so that doctor can say that the store was not read whole.
func TestListDoesNotBlockOnAFIFOAndCountsDamagedFiles(t *testing.T) {
	directory := filepath.Join(t.TempDir(), "operations")
	if err := os.Mkdir(directory, 0o700); err != nil {
		t.Fatal(err)
	}
	store, err := OpenOperationRecordStore(directory)
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	if err := store.Save(recordFixture(t)); err != nil {
		t.Fatal(err)
	}
	if err := syscall.Mkfifo(filepath.Join(directory, "fifo-1.json"), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(directory, "damaged-1.json"), []byte("{"), 0o600); err != nil {
		t.Fatal(err)
	}
	type answer struct {
		records []OperationRecord
		damaged int
		err     error
	}
	done := make(chan answer, 1)
	go func() {
		records, damaged, err := store.ListDamaged()
		done <- answer{records, damaged, err}
	}()
	select {
	case a := <-done:
		if a.err != nil || len(a.records) != 1 || a.damaged != 2 {
			t.Fatalf("%+v", a)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("the store blocked on a FIFO")
	}
}
