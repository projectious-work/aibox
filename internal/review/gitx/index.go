package gitx

import (
	"context"
	"errors"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"syscall"
)

// indexCopyParent is where the private copy of the index is made. It is fixed: TMPDIR of the caller may lie in the work tree.
const indexCopyParent = "/tmp"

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
	if err := copyIndex(filepath.Join(gitDir, "index"), copied); err != nil {
		remove()
		return r, nil, err
	}
	r.Env = append(append([]string{}, r.Env...), "GIT_INDEX_FILE="+copied)
	return r, remove, nil
}

// copyIndex copies the index, following a link. An absent index is an empty one, so that nothing is written then.
func copyIndex(from, to string) error {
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
	out, err := os.OpenFile(to, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o600)
	if err != nil {
		return err
	}
	_, err = io.Copy(out, in)
	if cerr := out.Close(); err == nil {
		err = cerr
	}
	if err != nil {
		return err
	}
	return os.Chtimes(to, info.ModTime(), info.ModTime())
}
