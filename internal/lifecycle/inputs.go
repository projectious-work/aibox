package lifecycle

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"io"
	"os"
	"path/filepath"

	"github.com/projectious-work/aibox/internal/project"
)

// inputSet.limits.
const (
	maxInputFiles      = 512
	maxInputFileBytes  = 32 * 1024 * 1024
	maxInputTotalBytes = 128 * 1024 * 1024
)

// inputs reads each input file of one computation once, so that the
// classification and the input digest come from the same bytes (LC-070).
type inputs struct {
	// canonical is the canonical project root.
	canonical string
	data      map[string][]byte // by resolved path
	total     int64
}

func newInputs(canonical string) *inputs {
	return &inputs{canonical: canonical, data: map[string][]byte{}}
}

// read returns the bytes of a regular file inside the root, of at most limit
// bytes; a second read of the same file returns the first bytes.
func (in *inputs) read(abs string, limit int64) ([]byte, error) {
	real, err := project.ConfinedRegularFile(in.canonical, abs)
	if err != nil {
		return nil, err
	}
	if data, ok := in.data[real]; ok {
		if int64(len(data)) > limit {
			return nil, errors.New("over bound")
		}
		return data, nil
	}
	before, err := os.Stat(real)
	if err != nil {
		return nil, err
	}
	file, err := os.Open(real)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	opened, err := file.Stat()
	if err != nil || !os.SameFile(before, opened) || !opened.Mode().IsRegular() {
		return nil, errors.New("the file changed during the read")
	}
	data, err := io.ReadAll(io.LimitReader(file, limit+1))
	if err != nil {
		return nil, err
	}
	if int64(len(data)) > limit {
		return nil, errors.New("over bound")
	}
	in.total += int64(len(data))
	if len(in.data) >= maxInputFiles || in.total > maxInputTotalBytes {
		return nil, errors.New("over the bounds of the input set")
	}
	in.data[real] = data
	return data, nil
}

// sum is the digest of the bytes of one input file, named relative to the root.
func (in *inputs) sum(relative string) (project.FileSum, error) {
	data, err := in.read(filepath.Join(in.canonical, filepath.FromSlash(relative)), maxInputFileBytes)
	if err != nil {
		return project.FileSum{}, err
	}
	sum := sha256.Sum256(data)
	return project.FileSum{Digest: "sha256:" + hex.EncodeToString(sum[:]), Size: int64(len(data))}, nil
}
