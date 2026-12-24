package gitx

import (
	"context"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"syscall"

	"github.com/projectious-work/aibox/internal/review"
)

// indexCopyParent is where the private copy of the index is made. It is fixed: TMPDIR of the caller may lie in the work tree.
const indexCopyParent = "/tmp"

// IndexBound is the largest index that is copied. An entry takes about 62 bytes and its path, so that 512 MiB holds more than
// four million files, above the index of the largest work trees that are in use; .git/index may be a link to any file.
const IndexBound = 512 << 20

// indexBlock is what is copied between two looks at the context, so that a signal ends the copy at once (RV-127).
const indexBlock = 1 << 20

// withPrivateIndex returns r with GIT_INDEX_FILE set to a copy of the index, and the function that removes the copy (RV-018).
// git diff refreshes the stat data of the index it reads and, where .git/index is a symbolic link, rewrites the target of the
// link, whatever GIT_OPTIONAL_LOCKS says; with the copy it refreshes the copy. The copy keeps the modification time of the
// index, because git compares that time with the files to find a change within the same instant (racy git).
func (r Repo) withPrivateIndex(ctx context.Context) (Repo, func(), error) {
	gitDir, err := r.GitDir(ctx)
	if err != nil {
		return r, nil, err
	}
	dir, err := os.MkdirTemp(indexCopyParent, "aibox-review-index-")
	if err != nil {
		return r, nil, err
	}
	remove := func() { _ = os.RemoveAll(dir) }
	copied := filepath.Join(dir, "index")
	if err := copyIndex(ctx, filepath.Join(gitDir, "index"), copied); err != nil {
		remove()
		return r, nil, err
	}
	r.Env = append(append([]string{}, r.Env...), "GIT_INDEX_FILE="+copied)
	return r, remove, nil
}

// copyIndex copies the index, following a link. An absent index is an empty one, so that nothing is written then.
func copyIndex(ctx context.Context, from, to string) error {
	// O_NONBLOCK: opening a FIFO in place of the index does not wait for a writer
	in, err := os.OpenFile(from, os.O_RDONLY|syscall.O_NONBLOCK, 0)
	if errors.Is(err, fs.ErrNotExist) {
		return nil
	}
	if err != nil {
		return err
	}
	defer in.Close()
	info, err := in.Stat()
	if err != nil {
		return err
	}
	if !info.Mode().IsRegular() {
		return errors.New("the index is not a regular file")
	}
	tooLong := review.NewError("bound_exceeded", fmt.Sprintf("the index is longer than %d bytes; no partial result is printed", IndexBound))
	if info.Size() > IndexBound {
		return tooLong
	}
	// every index, a split one too, starts with DIRC: nothing else that a link may name is copied
	magic := make([]byte, 4)
	if _, err := io.ReadFull(in, magic); err != nil || string(magic) != "DIRC" {
		return errors.New("the index does not start as a git index")
	}
	out, err := os.OpenFile(to, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o600)
	if err != nil {
		return err
	}
	_, err = out.Write(magic)
	for total := int64(len(magic)); err == nil; {
		if err = ctx.Err(); err != nil {
			break
		}
		var n int64
		n, err = io.CopyN(out, in, indexBlock)
		if total += n; total > IndexBound {
			err = tooLong // the file grew while it was read
		}
	}
	if errors.Is(err, io.EOF) {
		err = nil
	}
	if cerr := out.Close(); err == nil {
		err = cerr
	}
	if err != nil {
		return err
	}
	return os.Chtimes(to, info.ModTime(), info.ModTime())
}
