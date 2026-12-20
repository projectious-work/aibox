//go:build unix

package doctor

import (
	"errors"
	"io"
	"io/fs"
	"os"
	"path"
	"path/filepath"
	"strings"
	"syscall"
)

// Bounds of the files read per run (limits.projectFiles).
const (
	MaxFileBytes = 1 << 20
	MaxFiles     = 256
)

// OSProject reads a project directory without leaving it: links are followed
// only while the resolved target stays inside the root, only regular files
// are opened (without blocking and without following a final link), and the
// number and size of the files are bounded.
type OSProject struct {
	root  string
	reads int
}

// NewOSProject returns the reader of a canonical project root.
func NewOSProject(canonicalRoot string) *OSProject { return &OSProject{root: canonicalRoot} }

func (p *OSProject) resolve(rel string) (string, error) {
	rel = path.Clean(rel)
	if rel == ".." || strings.HasPrefix(rel, "../") || path.IsAbs(rel) {
		return "", ErrEscape
	}
	full := filepath.Join(p.root, filepath.FromSlash(rel))
	real, err := filepath.EvalSymlinks(full)
	if err != nil {
		// A dangling link or a missing component: the link target is not inside the project we can see.
		if errors.Is(err, fs.ErrNotExist) {
			if _, lerr := os.Lstat(full); lerr == nil {
				return "", ErrEscape // a link whose target does not exist cannot be shown to stay inside
			}
			return "", ErrNotExist
		}
		return "", err
	}
	if real != p.root && !strings.HasPrefix(real, p.root+string(filepath.Separator)) {
		return "", ErrEscape
	}
	return real, nil
}

// Stat implements Project.
func (p *OSProject) Stat(rel string) (Kind, error) {
	real, err := p.resolve(rel)
	if err != nil {
		return KindNone, err
	}
	info, err := os.Lstat(real)
	if err != nil {
		return KindNone, ErrNotExist
	}
	switch {
	case info.IsDir():
		return KindDir, nil
	case info.Mode().IsRegular():
		return KindFile, nil
	}
	return KindOther, nil
}

// Lexists implements Project.
func (p *OSProject) Lexists(rel string) bool {
	_, err := os.Lstat(filepath.Join(p.root, filepath.FromSlash(path.Clean(rel))))
	return err == nil
}

// Read implements Project.
func (p *OSProject) Read(rel string) ([]byte, error) {
	real, err := p.resolve(rel)
	if err != nil {
		return nil, err
	}
	if p.reads >= MaxFiles {
		return nil, ErrBudget
	}
	p.reads++
	info, err := os.Lstat(real)
	if err != nil {
		return nil, ErrNotExist
	}
	if !info.Mode().IsRegular() {
		return nil, ErrNotRegular
	}
	file, err := os.OpenFile(real, os.O_RDONLY|syscall.O_NONBLOCK|syscall.O_NOFOLLOW|syscall.O_CLOEXEC, 0)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	if st, err := file.Stat(); err != nil || !st.Mode().IsRegular() {
		return nil, ErrNotRegular
	}
	data, err := io.ReadAll(io.LimitReader(file, MaxFileBytes+1))
	if err != nil {
		return nil, err
	}
	if len(data) > MaxFileBytes {
		return nil, ErrTooLarge
	}
	return data, nil
}
