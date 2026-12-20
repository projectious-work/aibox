//go:build linux

package migrate

import (
	"errors"
	"io/fs"
	"os"
	"syscall"
	"unsafe"
)

const renameNoReplaceFlag = 1 // RENAME_NOREPLACE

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
	op, err := syscall.BytePtrFromString(oldBase)
	if err != nil {
		return err
	}
	np, err := syscall.BytePtrFromString(newBase)
	if err != nil {
		return err
	}
	fd := d.Fd()
	_, _, e := syscall.Syscall6(syscall.SYS_RENAMEAT2, fd, uintptr(unsafe.Pointer(op)), fd, uintptr(unsafe.Pointer(np)), renameNoReplaceFlag, 0)
	runtimeKeepAlive(op, np)
	switch e {
	case 0:
		return nil
	case syscall.EEXIST:
		return fs.ErrExist
	case syscall.ENOSYS, syscall.EINVAL, syscall.ENOTSUP:
		return errUnsupported
	}
	return e
}

func runtimeKeepAlive(_ ...*byte) {}

// probeCreate reports the ways to create a file without replacing one that the file system below dir offers, without
// changing anything: both calls name files that do not exist.
func probeCreate(dir string) []string {
	var caps []string
	fd, err := syscall.Open(dir, syscall.O_RDONLY|syscall.O_DIRECTORY|syscall.O_CLOEXEC, 0)
	if err != nil {
		return nil
	}
	defer syscall.Close(fd)
	a, _ := syscall.BytePtrFromString(".aibox-probe-a")
	b, _ := syscall.BytePtrFromString(".aibox-probe-b")
	_, _, e := syscall.Syscall6(syscall.SYS_RENAMEAT2, uintptr(fd), uintptr(unsafe.Pointer(a)), uintptr(fd), uintptr(unsafe.Pointer(b)), renameNoReplaceFlag, 0)
	if e == syscall.ENOENT {
		caps = append(caps, "rename_noreplace")
	}
	if err := syscall.Link(dir+"/.aibox-probe-a", dir+"/.aibox-probe-b"); err == syscall.ENOENT {
		caps = append(caps, "link")
	}
	return caps
}
