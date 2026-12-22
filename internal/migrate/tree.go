package migrate

import (
	"errors"
	"io"
	"io/fs"
	"os"
	"path"
	"strings"
	"syscall"
)

// tree is a directory below which every operation stays: the project root, or the migration state directory. All
// paths are relative, and an implementation never leaves the root (MG-084, MG-130). It is the write-side port of apply
// and rollback; the read-side port of the plan is SourceFS.
type tree interface {
	Lstat(rel string) (fs.FileInfo, error)
	ReadFile(rel string) ([]byte, error)
	Mkdir(rel string, mode fs.FileMode) error
	// CreateExcl creates a new regular file that must not exist (O_EXCL, no link followed) with mode 0600.
	CreateExcl(rel string) (*os.File, error)
	// OpenAppend opens a file for appending, creating it with mode 0600.
	OpenAppend(rel string) (*os.File, error)
	Truncate(rel string, size int64) error
	// Replace renames old over new, replacing an existing file.
	Replace(oldRel, newRel string) error
	// CreateNoReplace makes newRel appear with the content of oldRel and fails with fs.ErrExist if it exists; oldRel is gone
	// afterwards. caps lists the ways that the file system offers: rename_noreplace, link. The second result says that the
	// operation took two durable steps (link, then removal).
	CreateNoReplace(oldRel, newRel string, caps []string) (twoStep bool, err error)
	Remove(rel string) error
	Chmod(rel string, mode fs.FileMode) error
	SyncDir(rel string)
}

// ErrNoSafeCreate is returned where the file system offers neither a no-replace rename nor a hard link.
var ErrNoSafeCreate = errors.New("no safe create: neither a no-replace rename nor a hard link is available")

type osTree struct{ root *os.Root }

func openTree(dir string) (tree, error) {
	r, err := os.OpenRoot(dir)
	if err != nil {
		return nil, err
	}
	return &osTree{r}, nil
}

func (t *osTree) Lstat(rel string) (fs.FileInfo, error) { return t.root.Lstat(rel) }

func (t *osTree) ReadFile(rel string) ([]byte, error) {
	f, err := t.root.OpenFile(rel, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	fi, err := f.Stat()
	if err != nil {
		return nil, err
	}
	if !fi.Mode().IsRegular() {
		return nil, errors.New("not a regular file")
	}
	buf := make([]byte, 0, fi.Size()+1)
	tmp := make([]byte, 64<<10)
	for {
		n, err := f.Read(tmp)
		buf = append(buf, tmp[:n]...)
		if err != nil {
			if errors.Is(err, io.EOF) {
				return buf, nil
			}
			return nil, err
		}
	}
}

func (t *osTree) Mkdir(rel string, mode fs.FileMode) error { return t.root.Mkdir(rel, mode) }

func (t *osTree) CreateExcl(rel string) (*os.File, error) {
	return t.root.OpenFile(rel, os.O_WRONLY|os.O_CREATE|os.O_EXCL|syscall.O_NOFOLLOW, 0o600)
}

func (t *osTree) OpenAppend(rel string) (*os.File, error) {
	return t.root.OpenFile(rel, os.O_WRONLY|os.O_APPEND|os.O_CREATE|syscall.O_NOFOLLOW, 0o600)
}

func (t *osTree) Truncate(rel string, size int64) error {
	f, err := t.root.OpenFile(rel, os.O_WRONLY|syscall.O_NOFOLLOW, 0)
	if err != nil {
		return err
	}
	defer f.Close()
	if err := f.Truncate(size); err != nil {
		return err
	}
	return f.Sync()
}

func (t *osTree) Replace(oldRel, newRel string) error {
	if err := t.root.Rename(oldRel, newRel); err != nil {
		return err
	}
	t.SyncDir(path.Dir(newRel))
	return nil
}

func (t *osTree) Remove(rel string) error { return t.root.Remove(rel) }

func (t *osTree) Chmod(rel string, mode fs.FileMode) error { return t.root.Chmod(rel, mode) }

func (t *osTree) SyncDir(rel string) {
	d, err := t.root.OpenFile(rel, os.O_RDONLY|syscall.O_DIRECTORY, 0)
	if err != nil {
		return
	}
	d.Sync()
	d.Close()
}

// CreateNoReplace implements MG-084 and D16: a rename that fails if the path exists, else a hard link that fails if the
// path exists, else the apply stops before it activates the first output.
func (t *osTree) CreateNoReplace(oldRel, newRel string, caps []string) (bool, error) {
	if contains(caps, "rename_noreplace") {
		err := t.renameNoReplace(oldRel, newRel)
		switch {
		case err == nil:
			t.SyncDir(path.Dir(newRel))
			return false, nil
		case errors.Is(err, fs.ErrExist):
			return false, err
		case !errors.Is(err, errUnsupported) || !contains(caps, "link"):
			if errors.Is(err, errUnsupported) {
				return false, ErrNoSafeCreate
			}
			return false, err
		}
	}
	if contains(caps, "link") {
		if err := t.root.Link(oldRel, newRel); err != nil {
			return true, err
		}
		return true, nil // the caller journals a tick, then removes the temporary name with RemoveAfterLink
	}
	return false, ErrNoSafeCreate
}

// splitDir returns the directory and base name of a relative path.
func splitDir(rel string) (string, string) {
	d, b := path.Split(rel)
	d = strings.TrimSuffix(d, "/")
	if d == "" {
		d = "."
	}
	return d, b
}
