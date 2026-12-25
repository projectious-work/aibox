package handover

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"syscall"

	"github.com/projectious-work/aibox/internal/project"
)

const (
	// MaxFileBytes is the limit of each file of a handover.
	MaxFileBytes = 16 << 20
	// MaxPolicyBytes is the limit of the policy file.
	MaxPolicyBytes = 1 << 20
)

// ReadFiles reads a handover directory. It accepts only the files of the
// contract, all of them regular files, and follows no link inside it.
func ReadFiles(directory string) (Files, error) {
	var files Files
	// Opening a pipe would block, so look at the path first.
	if info, err := os.Stat(directory); err != nil || !info.IsDir() {
		return files, refuse(CodeInvalid, "The handover directory cannot be read.")
	}
	root, err := os.OpenRoot(directory)
	if err != nil {
		return files, refuse(CodeInvalid, "The handover directory cannot be read.")
	}
	defer func() { _ = root.Close() }()
	contents := map[string]*[]byte{ResultFile: &files.Result, TargetFile: &files.Target,
		ProvenanceFile: &files.Provenance, EnvelopeFile: &files.Envelope}
	listing, err := root.Open(".")
	if err != nil {
		return files, refuse(CodeInvalid, "The handover directory cannot be read.")
	}
	// One entry more than allowed is enough to refuse a huge directory.
	entries, err := listing.ReadDir(len(contents) + 1)
	_ = listing.Close()
	if err != nil && !errors.Is(err, io.EOF) {
		return files, refuse(CodeInvalid, "The handover directory cannot be read.")
	}
	for _, entry := range entries {
		target, known := contents[entry.Name()]
		if !known {
			return Files{}, refuse(CodeInvalid, "The handover directory has a file that does not belong to a handover.")
		}
		if *target, err = readRegular(func(flags int) (*os.File, error) { return root.OpenFile(entry.Name(), flags, 0) },
			func() (os.FileInfo, error) { return root.Lstat(entry.Name()) }, MaxFileBytes, nil); err != nil {
			return Files{}, refuse(CodeInvalid, "%s is not a readable regular file of at most 16 MiB.", entry.Name())
		}
	}
	for _, name := range []string{ResultFile, TargetFile, ProvenanceFile} {
		if *contents[name] == nil {
			return Files{}, refuse(CodeInvalid, "%s is missing in the handover directory.", name)
		}
	}
	return files, nil
}

// ReadPolicy reads the policy file. Its integrity decides about trust, so it
// must belong to the user or root, nobody else may write it, and it must not
// come from the handover.
func ReadPolicy(path, directory string) ([]byte, error) {
	resolved, err := filepath.EvalSymlinks(path)
	if err != nil {
		return nil, invalidPolicy("the file cannot be read")
	}
	inside := project.Holds(directory, path) || project.Holds(directory, resolved)
	if real, err := filepath.EvalSymlinks(directory); err == nil {
		inside = inside || project.Holds(real, resolved)
	}
	if inside {
		return nil, invalidPolicy("it lies inside the handover directory")
	}
	contents, err := readRegular(func(flags int) (*os.File, error) { return os.OpenFile(resolved, flags, 0) },
		func() (os.FileInfo, error) { return os.Lstat(resolved) }, MaxPolicyBytes, onlyWritableByOwner)
	if err != nil {
		return nil, invalidPolicy("it must be a readable regular file of at most 1 MiB that belongs to you or root and that nobody else can write")
	}
	return contents, nil
}

func onlyWritableByOwner(info os.FileInfo) error {
	stat, ok := info.Sys().(*syscall.Stat_t)
	if !ok || stat.Uid != 0 && int(stat.Uid) != os.Geteuid() || info.Mode().Perm()&0o022 != 0 {
		return errors.New("somebody else controls the file")
	}
	return nil
}

// readRegular reads a regular file once. It never blocks on a pipe, and it
// refuses a file that was exchanged between the look and the opening.
func readRegular(open func(flags int) (*os.File, error), look func() (os.FileInfo, error), limit int64, accept func(os.FileInfo) error) ([]byte, error) {
	seen, err := look()
	if err != nil {
		return nil, err
	}
	if !seen.Mode().IsRegular() {
		return nil, errors.New("not a regular file")
	}
	file, err := open(os.O_RDONLY | syscall.O_NONBLOCK | syscall.O_NOFOLLOW)
	if err != nil {
		return nil, err
	}
	defer func() { _ = file.Close() }()
	info, err := file.Stat()
	if err != nil {
		return nil, err
	}
	if !os.SameFile(seen, info) || info.Size() > limit {
		return nil, errors.New("the file changed or is too large")
	}
	if accept != nil {
		if err := accept(info); err != nil {
			return nil, err
		}
	}
	contents, err := io.ReadAll(io.LimitReader(file, limit+1))
	if err == nil && int64(len(contents)) > limit {
		err = errors.New("the file is too large")
	}
	return contents, err
}

// InputDigest binds a verification to the exact bytes that it read: SHA-256
// over the lines that sha256sum prints for the files of the handover, in the
// order below, and for the policy under the name "policy".
func InputDigest(files Files, policy []byte) string {
	sum := sha256.New()
	for _, file := range []struct {
		name     string
		contents []byte
	}{{ResultFile, files.Result}, {TargetFile, files.Target}, {ProvenanceFile, files.Provenance},
		{EnvelopeFile, files.Envelope}, {"policy", policy}} {
		if file.contents != nil {
			fmt.Fprintf(sum, "%s  %s\n", digest(file.contents), file.name)
		}
	}
	return "sha256:" + hex.EncodeToString(sum.Sum(nil))
}
