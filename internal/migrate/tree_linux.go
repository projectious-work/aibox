//go:build linux

package migrate

import (
	"errors"
	"io/fs"
	"os"
	"syscall"

	"golang.org/x/sys/unix"
)

var errUnsupported = errors.New("operation not supported by this file system")

// renameNoReplace is renameat2(2) with RENAME_NOREPLACE between two names of the same directory.
func (t *osTree) renameNoReplace(oldRel, newRel string) error {
	dir, oldBase := splitDir(oldRel)
	ndir, newBase := splitDir(newRel)
	if dir != ndir {
		return errUnsupported
	}
	d, err := t.root.OpenFile(dir, os.O_RDONLY|syscall.O_DIRECTORY, 0)
	if err != nil {
		return err
	}
	defer d.Close()
	fd := int(d.Fd())
	err = unix.Renameat2(fd, oldBase, fd, newBase, unix.RENAME_NOREPLACE)
	switch {
	case err == nil:
		return nil
	case errors.Is(err, syscall.EEXIST):
		return fs.ErrExist
	case errors.Is(err, syscall.ENOSYS), errors.Is(err, syscall.EINVAL), errors.Is(err, syscall.ENOTSUP):
		return errUnsupported
	}
	return err
}

// probeCreate reports the ways to create a file without replacing one that the file system below dir offers, without
// changing anything: both calls name files that do not exist.
func probeCreate(dir string) []string {
	var caps []string
	fd, err := syscall.Open(dir, syscall.O_RDONLY|syscall.O_DIRECTORY|syscall.O_CLOEXEC, 0)
	if err != nil {
		return nil
	}
	defer syscall.Close(fd)
	if err := unix.Renameat2(fd, ".aibox-probe-a", fd, ".aibox-probe-b", unix.RENAME_NOREPLACE); errors.Is(err, syscall.ENOENT) {
		caps = append(caps, "rename_noreplace")
	}
	if err := syscall.Link(dir+"/.aibox-probe-a", dir+"/.aibox-probe-b"); err == syscall.ENOENT {
		caps = append(caps, "link")
	}
	return caps
}
