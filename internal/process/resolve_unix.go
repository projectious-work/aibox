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
	"slices"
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
	// Script is set where the program begins with `#!`.
	Script *Script
}

// ResolveExecutable accepts only an operator-supplied absolute path outside
// the project. It resolves links, checks ownership and writable ancestors,
// verifies executable permission and hashes the opened regular file. The
// caller, not project configuration, supplies configuredPath. search applies
// to a program that begins with `#!`, whose interpreter is examined too.
func ResolveExecutable(configuredPath, projectRoot string, search Search) (ExecutableIdentity, error) {
	if !filepath.IsAbs(configuredPath) {
		return ExecutableIdentity{}, errors.New("operator executable path must be absolute")
	}
	root, err := project.CanonicalRoot(projectRoot)
	if err != nil {
		return ExecutableIdentity{}, err
	}
	operator := account{euid: uint32(os.Geteuid()), macOS: runtime.GOOS == "darwin", hasAccount: hostHasAccount}
	found, err := operator.examine(hostFiles, configuredPath, root)
	if err != nil {
		return ExecutableIdentity{}, fmt.Errorf("resolve operator executable: %w", err)
	}
	resolved := project.OnDiskSpelling(found.resolved)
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
		return ExecutableIdentity{}, &Refused{Path: resolved, Reason: operator.fileReason(facts)}
	}
	if refused := shim(configuredPath, resolved); refused != nil {
		return ExecutableIdentity{}, refused
	}
	script, err := operator.scriptOf(configuredPath, root, file, search)
	if err != nil {
		return ExecutableIdentity{}, err
	}
	if info.Size() > maxExecutableBytes {
		return ExecutableIdentity{}, &Refused{Path: resolved, Reason: "is larger than the 128 MiB that aibox hashes"}
	}
	hash := sha256.New()
	read, err := io.Copy(hash, io.LimitReader(file, maxExecutableBytes+1))
	if err != nil || read > maxExecutableBytes {
		return ExecutableIdentity{}, errors.New("operator executable cannot be hashed within limit")
	}
	// The way is walked and examined again and the name compared last, so that
	// a link, directory or file exchanged during the hashing is not accepted.
	again, err := operator.examine(hostFiles, configuredPath, root)
	if err != nil {
		return ExecutableIdentity{}, fmt.Errorf("resolve operator executable: %w", err)
	}
	scriptAgain, err := operator.scriptOf(configuredPath, root, file, search)
	if err != nil {
		return ExecutableIdentity{}, err
	}
	current, err := os.Lstat(resolved)
	if err != nil || !os.SameFile(info, current) || again.resolved != found.resolved || !slices.Equal(again.links, found.links) ||
		(script == nil) != (scriptAgain == nil) || (script != nil && *script != *scriptAgain) {
		return ExecutableIdentity{}, errors.New("operator executable changed during resolution")
	}
	return ExecutableIdentity{Path: resolved, Digest: "sha256:" + hex.EncodeToString(hash.Sum(nil)), Script: script}, nil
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
	// hasAccount answers OPC-089; without it every other ID has an account.
	hasAccount func(uint32) bool
}

// fileReason is what OPC-082 misses of a file that trustsFile does not accept.
func (a account) fileReason(f pathFacts) string {
	switch {
	case !f.mode.IsRegular():
		return "is not a regular file"
	case f.mode.Perm()&0o111 == 0:
		return "is not executable"
	case f.mode.Perm()&0o022 != 0:
		return "is a file that others than its owner can write; `chmod go-w` on it removes that right"
	}
	return "is a file of another account than yours or root, which can exchange what it holds"
}

// ownerIsTrusted is OPC-089: root, the user, or a number without account, as
// an archive that root unpacked leaves it.
func (a account) ownerIsTrusted(uid uint32) bool {
	return uid == 0 || uid == a.euid || a.hasAccount != nil && !a.hasAccount(uid)
}

// trustsFile is OPC-082. It has no exception for any group.
func (a account) trustsFile(f pathFacts) bool {
	return f.mode.IsRegular() && f.mode.Perm()&0o111 != 0 && f.mode.Perm()&0o022 == 0 && a.ownerIsTrusted(f.uid)
}

// distrusts is OPC-083 for one directory on the way: why the directory is not
// trusted, or "".
func (a account) distrusts(f pathFacts) string {
	switch {
	case !f.mode.IsDir():
		return "is not a directory"
	case !a.ownerIsTrusted(f.uid):
		return "is a directory of another account than yours or root, which can exchange what it holds"
	case f.mode.Perm()&0o022 == 0:
		return ""
	case f.mode&os.ModeSticky != 0 && f.uid == 0:
		return ""
	}
	// /Applications and the Homebrew folders of macOS belong to the group of
	// the administrators, who can become root without aibox's help.
	if a.macOS && f.mode.Perm()&0o002 == 0 && f.gid == adminGroup {
		return ""
	}
	return "is a directory that others than its owner can write; `chmod go-w` on it removes that right"
}
