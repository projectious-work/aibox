//go:build linux || darwin

package process

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"runtime"
	"syscall"

	"github.com/projectious-work/aibox/internal/project"
)

const maxExecutableBytes = 128 * 1024 * 1024

// ExecutableIdentity binds one resolved operator-configured program to the
// bytes inspected before execution. Re-resolve it after acquiring the lock;
// a policy grant cannot rely on a stale identity returned here.
type ExecutableIdentity struct {
	Path   string
	Digest string
}

// ResolveExecutable accepts only an operator-supplied absolute path outside
// the project. It resolves links, checks ownership and writable ancestors,
// verifies executable permission and hashes the opened regular file. The
// caller, not project configuration, supplies configuredPath.
func ResolveExecutable(configuredPath, projectRoot string) (ExecutableIdentity, error) {
	if !filepath.IsAbs(configuredPath) {
		return ExecutableIdentity{}, errors.New("operator executable path must be absolute")
	}
	root, err := project.CanonicalRoot(projectRoot)
	if err != nil {
		return ExecutableIdentity{}, err
	}
	resolved, err := filepath.EvalSymlinks(configuredPath)
	if err != nil {
		return ExecutableIdentity{}, fmt.Errorf("resolve operator executable: %w", err)
	}
	resolved = project.OnDiskSpelling(filepath.Clean(resolved))
	if relative, err := filepath.Rel(root, resolved); err == nil && relative != ".." && relative != "." && !hasParentPrefix(relative) {
		return ExecutableIdentity{}, errors.New("operator executable is inside the project")
	}
	operator := account{euid: uint32(os.Geteuid()), macOS: runtime.GOOS == "darwin"}
	if err := operator.examineAncestors(resolved, lstatFacts); err != nil {
		return ExecutableIdentity{}, err
	}
	// The file may have been replaced since the path was resolved: a link is
	// not followed, and a FIFO does not hold the open.
	file, err := os.OpenFile(resolved, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
	if err != nil {
		return ExecutableIdentity{}, fmt.Errorf("open operator executable: %w", err)
	}
	defer file.Close()
	info, err := file.Stat()
	if err != nil {
		return ExecutableIdentity{}, err
	}
	facts, err := factsOf(info)
	if err != nil || !operator.trustsFile(facts) {
		return ExecutableIdentity{}, errors.New("operator executable is not a trusted executable file")
	}
	if info.Size() > maxExecutableBytes {
		return ExecutableIdentity{}, errors.New("operator executable exceeds identity limit")
	}
	hash := sha256.New()
	read, err := io.Copy(hash, io.LimitReader(file, maxExecutableBytes+1))
	if err != nil || read > maxExecutableBytes {
		return ExecutableIdentity{}, errors.New("operator executable cannot be hashed within limit")
	}
	// The directories are examined again and the name compared last, so that a
	// directory or file exchanged during the hashing is not accepted.
	if err := operator.examineAncestors(resolved, lstatFacts); err != nil {
		return ExecutableIdentity{}, err
	}
	current, err := os.Lstat(resolved)
	if err != nil || !os.SameFile(info, current) {
		return ExecutableIdentity{}, errors.New("operator executable changed during resolution")
	}
	return ExecutableIdentity{Path: resolved, Digest: "sha256:" + hex.EncodeToString(hash.Sum(nil))}, nil
}

func hasParentPrefix(relative string) bool {
	return len(relative) >= 3 && relative[:3] == ".."+string(filepath.Separator)
}

// adminGroup is the group of the administrator accounts of macOS.
const adminGroup = 80

// pathFacts is what the trust rules of OPC-082 and OPC-083 read of a file or
// directory.
type pathFacts struct {
	mode     os.FileMode
	uid, gid uint32
}

func factsOf(info os.FileInfo) (pathFacts, error) {
	stat, ok := info.Sys().(*syscall.Stat_t)
	if !ok {
		return pathFacts{}, errors.New("operator executable has no owner")
	}
	return pathFacts{mode: info.Mode(), uid: stat.Uid, gid: stat.Gid}, nil
}

// lstatFacts does not follow links: the resolved path holds none, so a link
// there was put in after it was resolved.
func lstatFacts(path string) (pathFacts, error) {
	info, err := os.Lstat(path)
	if err != nil {
		return pathFacts{}, err
	}
	return factsOf(info)
}

// account is who runs aibox, and on which system.
type account struct {
	euid  uint32
	macOS bool
}

func (a account) ownerIsTrusted(uid uint32) bool { return uid == 0 || uid == a.euid }

// trustsFile is OPC-082. It has no exception for any group.
func (a account) trustsFile(f pathFacts) bool {
	return f.mode.IsRegular() && f.mode.Perm()&0o111 != 0 && f.mode.Perm()&0o022 == 0 && a.ownerIsTrusted(f.uid)
}

// trustsDirectory is OPC-083 for one directory on the resolved path.
func (a account) trustsDirectory(f pathFacts) bool {
	switch {
	case !f.mode.IsDir():
		return false
	case f.mode.Perm()&0o022 == 0:
		return true
	case f.mode&os.ModeSticky != 0 && f.uid == 0:
		return true
	}
	// /Applications and the Homebrew folders of macOS belong to the group of
	// the administrators, who can become root without aibox's help.
	return a.macOS && f.mode.Perm()&0o002 == 0 && a.ownerIsTrusted(f.uid) && f.gid == adminGroup
}

// examineAncestors applies OPC-083 from the directory of path up to the root.
func (a account) examineAncestors(path string, look func(string) (pathFacts, error)) error {
	for directory := filepath.Dir(path); ; directory = filepath.Dir(directory) {
		facts, err := look(directory)
		if err != nil {
			return err
		}
		if !a.trustsDirectory(facts) {
			return fmt.Errorf("operator executable lies below %s, which is not a directory that only trusted accounts can write", directory)
		}
		if directory == filepath.Dir(directory) {
			return nil
		}
	}
}
