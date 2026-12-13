package localstore

import (
	"context"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"sync"
	"syscall"
	"time"
)

// StoreLockName is the lock of the retention (TW-228).
const StoreLockName = ".store.lock"

// Lock is a held advisory lock. Its file stays in place after Release.
type Lock struct {
	file *os.File
	once sync.Once
	err  error
}

// Release unlocks and closes; safe to call more than once.
func (l *Lock) Release() error {
	l.once.Do(func() {
		if l.file == nil { // the lock file did not exist: nothing was taken
			return
		}
		unlock := syscall.Flock(int(l.file.Fd()), syscall.LOCK_UN)
		l.err = errors.Join(unlock, l.file.Close())
	})
	return l.err
}

// AcquireRefresh takes the refresh lock of one project, waiting up to wait
// (zero: one attempt). A held lock past the wait is ErrBusy.
func (s *Store) AcquireRefresh(ctx context.Context, projectRoot, configPath string, wait time.Duration) (*Lock, error) {
	return s.acquire(ctx, RefreshLockName(projectRoot, configPath), wait, true)
}

// TryRefresh is one non-blocking attempt on the refresh lock of a project;
// the caller releases it at once (TW-226).
//
// It never creates the lock file (TW-226: inspecting changes no file): a missing file means that no refresh holds the lock,
// and the returned lock holds nothing.
func (s *Store) TryRefresh(projectRoot, configPath string) (*Lock, error) {
	return s.acquire(context.Background(), RefreshLockName(projectRoot, configPath), 0, false)
}

// AcquireStore takes the store lock of the retention.
func (s *Store) AcquireStore(ctx context.Context, wait time.Duration) (*Lock, error) {
	return s.acquire(ctx, StoreLockName, wait, true)
}

func (s *Store) acquire(ctx context.Context, name string, wait time.Duration, create bool) (*Lock, error) {
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	path := filepath.Join(s.Dir, name)
	flags := syscall.O_RDWR | syscall.O_CLOEXEC | syscall.O_NOFOLLOW
	if create {
		flags |= syscall.O_CREAT
	}
	fd, err := syscall.Open(path, flags, 0o600)
	if !create && errors.Is(err, syscall.ENOENT) {
		return &Lock{}, nil
	}
	if err != nil {
		return nil, fmt.Errorf("open the lock: %w", err)
	}
	file := os.NewFile(uintptr(fd), path)
	info, err := file.Stat()
	if err == nil {
		err = verifyPrivate(info, false)
	}
	if err != nil {
		_ = file.Close()
		return nil, err
	}
	deadline := time.Now().Add(wait)
	for {
		err = syscall.Flock(fd, syscall.LOCK_EX|syscall.LOCK_NB)
		if err == nil {
			return &Lock{file: file}, nil
		}
		if !errors.Is(err, syscall.EWOULDBLOCK) && !errors.Is(err, syscall.EAGAIN) {
			_ = file.Close()
			return nil, fmt.Errorf("acquire the lock: %w", err)
		}
		if !time.Now().Before(deadline) {
			_ = file.Close()
			return nil, ErrBusy
		}
		select {
		case <-ctx.Done():
			_ = file.Close()
			return nil, ctx.Err()
		case <-time.After(25 * time.Millisecond):
		}
	}
}
