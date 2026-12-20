package tex

import (
	"bytes"
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"syscall"
	"time"
)

// ErrOutsideCache marks a path that leaves the cache directory or crosses a symbolic link.
var ErrOutsideCache = errors.New("clean_outside_cache")

// ErrCacheUnavailable marks a cache directory that cannot be used.
var ErrCacheUnavailable = errors.New("cache_unavailable")

// Safe resolves rel below workspace and fails where a component is a symbolic link (PV-131).
func Safe(workspace, rel string) (string, error) {
	cur := workspace
	for _, part := range strings.Split(rel, "/") {
		if part == "" || part == "." {
			continue
		}
		if part == ".." {
			return "", ErrOutsideCache
		}
		cur = filepath.Join(cur, part)
		fi, err := os.Lstat(cur)
		if err != nil {
			if os.IsNotExist(err) {
				continue
			}
			return "", ErrCacheUnavailable
		}
		if fi.Mode()&os.ModeSymlink != 0 {
			return "", ErrOutsideCache
		}
	}
	return filepath.Join(workspace, rel), nil
}

// EnsureDir creates rel below workspace with the mode, refusing symbolic links.
func EnsureDir(workspace, rel string, mode os.FileMode) (string, error) {
	p, err := Safe(workspace, rel)
	if err != nil {
		return "", ErrCacheUnavailable
	}
	cur := workspace
	for _, part := range strings.Split(rel, "/") {
		if part == "" || part == "." {
			continue
		}
		cur = filepath.Join(cur, part)
		fi, err := os.Lstat(cur)
		if os.IsNotExist(err) {
			if err := os.Mkdir(cur, mode); err != nil {
				if !errors.Is(err, os.ErrExist) { // another process may have made it between the Lstat and the Mkdir (M1)
					return "", ErrCacheUnavailable
				}
				fi, err = os.Lstat(cur)
				if err != nil || !fi.IsDir() {
					return "", ErrCacheUnavailable
				}
				continue
			}
			_ = os.Chmod(cur, mode)
			continue
		}
		if err != nil || !fi.IsDir() {
			return "", ErrCacheUnavailable
		}
	}
	return p, nil
}

// WriteAtomic writes data to path through an exclusively created temporary file with a random name in the same
// directory and renames it over path (PV-236): a symbolic link that an attacker planted at a fixed temporary name
// is never followed, and a link at path itself is replaced, not written through.
func WriteAtomic(path string, data []byte, mode os.FileMode) error {
	var f *os.File
	var tmp string
	for i := 0; i < 8; i++ {
		var b [8]byte
		if _, err := rand.Read(b[:]); err != nil {
			return err
		}
		tmp = filepath.Join(filepath.Dir(path), "."+filepath.Base(path)+"."+hex.EncodeToString(b[:])+".tmp")
		var err error
		f, err = os.OpenFile(tmp, os.O_WRONLY|os.O_CREATE|os.O_EXCL|syscall.O_NOFOLLOW, mode)
		if err == nil {
			break
		}
		if !errors.Is(err, os.ErrExist) {
			return err
		}
		f = nil
	}
	if f == nil {
		return errors.New("no free temporary name")
	}
	if _, err := f.Write(data); err != nil {
		f.Close()
		_ = os.Remove(tmp)
		return err
	}
	if err := f.Chmod(mode); err != nil {
		f.Close()
		_ = os.Remove(tmp)
		return err
	}
	if err := f.Close(); err != nil {
		_ = os.Remove(tmp)
		return err
	}
	if err := os.Rename(tmp, path); err != nil {
		_ = os.Remove(tmp)
		return err
	}
	return nil
}

// ErrNotRegular marks a path that is not a regular file or is larger than the bound.
var ErrNotRegular = errors.New("not a regular file or too large")

// OpenRegular opens path without following a symbolic link and without blocking on a FIFO, and returns it only
// where it is a regular file (PV-236).
func OpenRegular(path string) (*os.File, os.FileInfo, error) {
	f, err := os.OpenFile(path, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
	if err != nil {
		return nil, nil, err
	}
	fi, err := f.Stat()
	if err != nil || !fi.Mode().IsRegular() {
		f.Close()
		return nil, nil, ErrNotRegular
	}
	return f, fi, nil
}

// ReadRegular reads a regular file of at most max bytes (OpenRegular rules).
func ReadRegular(path string, max int64) ([]byte, error) {
	f, fi, err := OpenRegular(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	if fi.Size() > max {
		return nil, ErrNotRegular
	}
	b, err := io.ReadAll(io.LimitReader(f, max+1))
	if err != nil || int64(len(b)) > max {
		return nil, ErrNotRegular
	}
	return b, nil
}

// maxPDFBytes bounds the stage PDF that is read for publication.
const maxPDFBytes = 512 << 20

// logBuffer keeps the first headMax and the last tailMax bytes of a stream (latex.files.logs.overflow).
type logBuffer struct {
	head, tail []byte
	total      int
}

const (
	headMax = 1 << 20
	tailMax = 3 << 20
)

func (b *logBuffer) Write(p []byte) (int, error) {
	n := len(p)
	b.total += n
	if len(b.head) < headMax {
		room := headMax - len(b.head)
		if room > len(p) {
			room = len(p)
		}
		b.head = append(b.head, p[:room]...)
		p = p[room:]
	}
	if len(p) > 0 {
		b.tail = append(b.tail, p...)
		if len(b.tail) > 2*tailMax {
			b.tail = append([]byte(nil), b.tail[len(b.tail)-tailMax:]...)
		}
	}
	return n, nil
}

func (b *logBuffer) Bytes() []byte {
	if len(b.tail) == 0 {
		return b.head
	}
	tail := b.tail
	if len(tail) > tailMax {
		tail = tail[len(tail)-tailMax:]
	}
	if b.total <= headMax+tailMax {
		return append(append([]byte(nil), b.head...), b.tail...)
	}
	return append(append(append([]byte(nil), b.head...), []byte("\n[... truncated ...]\n")...), tail...)
}

// capFile reads a file and applies the log cap.
func capFile(path string) ([]byte, error) {
	f, _, err := OpenRegular(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	var b logBuffer
	if _, err := io.Copy(&b, io.LimitReader(f, 64<<20)); err != nil {
		return nil, err
	}
	return b.Bytes(), nil
}

// isPDF reports whether data begins with %PDF- and holds %%EOF in its last 1024 bytes (latex.publish.success).
func isPDF(data []byte) bool {
	if !bytes.HasPrefix(data, []byte("%PDF-")) {
		return false
	}
	tail := data
	if len(tail) > 1024 {
		tail = tail[len(tail)-1024:]
	}
	return bytes.Contains(tail, []byte("%%EOF"))
}

func lastLines(data []byte, n int) string {
	lines := strings.Split(strings.TrimRight(string(data), "\n"), "\n")
	if len(lines) > n {
		lines = lines[len(lines)-n:]
	}
	return fmt.Sprintf("%s\n", strings.Join(lines, "\n"))
}

// ErrLockWait is returned by LockDocument when the lock was not obtained within the wait.
var ErrLockWait = errors.New("lock not obtained within the wait")

// lockNoticeAfter is the wait after which one line says that the lock is held by another process.
const lockNoticeAfter = 2 * time.Second

// LockDocument takes the lock of one document (an exclusive flock on <state>/<name>.lock) and returns its release;
// two builds of one document are serialized (PV-236, latex.lock). It waits at most `wait` (0: one try) and gives up
// where ctx ends; notice, if not nil, is called once when the wait passes two seconds.
func LockDocument(ctx context.Context, path string, wait time.Duration, notice func()) (release func(), err error) {
	f, err := os.OpenFile(path, os.O_RDWR|os.O_CREATE|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0o600)
	if err != nil {
		return nil, err
	}
	start := time.Now()
	noticed := false
	for {
		if err := syscall.Flock(int(f.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err == nil {
			return func() { _ = syscall.Flock(int(f.Fd()), syscall.LOCK_UN); f.Close() }, nil
		}
		el := time.Since(start)
		if el >= wait {
			f.Close()
			return nil, ErrLockWait
		}
		if !noticed && notice != nil && el >= lockNoticeAfter {
			noticed = true
			notice()
		}
		step := 50 * time.Millisecond
		if rest := wait - el; rest < step {
			step = rest
		}
		select {
		case <-ctx.Done():
			f.Close()
			return nil, ctx.Err()
		case <-time.After(step):
		}
	}
}
