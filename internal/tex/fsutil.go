package tex

import (
	"bytes"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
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
				return "", ErrCacheUnavailable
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

// WriteAtomic writes data to path through a temporary name in the same directory and renames it.
func WriteAtomic(path string, data []byte, mode os.FileMode) error {
	tmp := filepath.Join(filepath.Dir(path), "."+filepath.Base(path)+".tmp")
	if err := os.WriteFile(tmp, data, mode); err != nil {
		return err
	}
	_ = os.Chmod(tmp, mode)
	if err := os.Rename(tmp, path); err != nil {
		_ = os.Remove(tmp)
		return err
	}
	return nil
}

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
	f, err := os.Open(path)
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
