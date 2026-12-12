// Package localstore is the local operation record store of
// terminal-workspace@v1 (TW-220 to TW-233): a private directory below
// ${XDG_STATE_HOME:-$HOME/.local/state}/aibox/ that is separate from the
// operator store. It reuses the record primitive of package operation
// (OPC-050 to OPC-057) and adds the per-project refresh lock, the store lock,
// tombstones and the retention.
package localstore

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"syscall"

	"github.com/projectious-work/aibox/internal/operation"
)

// DirName is the name of the store directory below <state>/aibox/.
const DirName = "local-operations"

// TombstoneDir is the directory of the tombstones inside the store.
const TombstoneDir = "tombstones"

// ErrAbsent reports that the store directory does not exist (and was not
// asked to be created).
var ErrAbsent = errors.New("the local operation store directory is absent")

// ErrBusy reports that a lock is held by another holder.
var ErrBusy = operation.ErrBusy

// Dir is the store directory for the given user home and XDG_STATE_HOME
// (empty: $HOME/.local/state). It is not configurable (TW-220).
func Dir(home, stateHome string) string {
	if stateHome == "" || !filepath.IsAbs(stateHome) {
		stateHome = filepath.Join(home, ".local", "state")
	}
	return filepath.Join(stateHome, "aibox", DirName)
}

// Store is an opened local store.
type Store struct {
	// Dir is the resolved store directory.
	Dir     string
	records *operation.OperationRecordStore
	root    *os.Root
}

// Open opens the store at dir. With create the directory (0700) and the
// tombstone directory are created where absent; without it an absent
// directory is ErrAbsent. Any other defect (a symbolic link, another owner,
// group or other access, not a directory) is an error that callers map to
// operation_record_unavailable.
func Open(dir string, create bool) (*Store, error) {
	if !filepath.IsAbs(dir) || filepath.Clean(dir) != dir {
		return nil, errors.New("the store path must be absolute and clean")
	}
	parent := filepath.Dir(dir)
	if create {
		if err := os.MkdirAll(parent, 0o700); err != nil {
			return nil, fmt.Errorf("create the state directory: %w", err)
		}
	}
	realParent, err := filepath.EvalSymlinks(parent)
	if err != nil {
		if errors.Is(err, os.ErrNotExist) && !create {
			return nil, ErrAbsent
		}
		return nil, err
	}
	dir = filepath.Join(realParent, filepath.Base(dir))
	info, err := os.Lstat(dir)
	if errors.Is(err, os.ErrNotExist) {
		if !create {
			return nil, ErrAbsent
		}
		if err := os.Mkdir(dir, 0o700); err != nil && !errors.Is(err, os.ErrExist) {
			return nil, fmt.Errorf("create the store: %w", err)
		}
		info, err = os.Lstat(dir)
	}
	if err != nil {
		return nil, err
	}
	if err := verifyPrivate(info, true); err != nil {
		return nil, err
	}
	records, err := operation.OpenOperationRecordStore(dir)
	if err != nil {
		return nil, err
	}
	root, err := os.OpenRoot(dir)
	if err != nil {
		_ = records.Close()
		return nil, err
	}
	store := &Store{Dir: dir, records: records, root: root}
	if err := store.ensureTombstoneDir(create); err != nil {
		_ = store.Close()
		return nil, err
	}
	return store, nil
}

func (s *Store) ensureTombstoneDir(create bool) error {
	info, err := s.root.Lstat(TombstoneDir)
	if errors.Is(err, os.ErrNotExist) {
		if !create {
			return nil
		}
		if err := s.root.Mkdir(TombstoneDir, 0o700); err != nil && !errors.Is(err, os.ErrExist) {
			return err
		}
		info, err = s.root.Lstat(TombstoneDir)
	}
	if err != nil {
		return err
	}
	return verifyPrivate(info, true)
}

func verifyPrivate(info os.FileInfo, directory bool) error {
	stat, ok := info.Sys().(*syscall.Stat_t)
	if !ok || info.Mode()&os.ModeSymlink != 0 || info.IsDir() != directory || (!directory && !info.Mode().IsRegular()) ||
		stat.Uid != uint32(os.Geteuid()) || info.Mode().Perm()&0o077 != 0 {
		return errors.New("the local store must be private, owned by the user and free of symbolic links")
	}
	return nil
}

// Close releases the descriptors; it deletes nothing.
func (s *Store) Close() error {
	return errors.Join(s.records.Close(), s.root.Close())
}

// Records is the OPC-050 record primitive of this store.
func (s *Store) Records() *operation.OperationRecordStore { return s.records }

// Fingerprint is the request fingerprint of LC-106: sha256: and the hex
// SHA-256 of the canonical JSON (sorted keys) of the normalized request
// without its requestId member.
func Fingerprint(normalized any) (string, error) {
	data, err := json.Marshal(normalized)
	if err != nil {
		return "", err
	}
	var value any
	if err := json.Unmarshal(data, &value); err != nil {
		return "", err
	}
	if object, ok := value.(map[string]any); ok {
		delete(object, "requestId")
	}
	var buf bytes.Buffer
	encoder := json.NewEncoder(&buf)
	encoder.SetEscapeHTML(false)
	if err := encoder.Encode(value); err != nil {
		return "", err
	}
	sum := sha256.Sum256(bytes.TrimRight(buf.Bytes(), "\n"))
	return "sha256:" + hex.EncodeToString(sum[:]), nil
}

// RefreshLockName is the lock file of one project: the SHA-256 of the
// canonical root, NUL, the canonical configuration path, NUL and the word
// local (TW-192, TW-226, OPC-060).
func RefreshLockName(projectRoot, configPath string) string {
	sum := sha256.Sum256([]byte(projectRoot + "\x00" + configPath + "\x00local"))
	return ".refresh-" + hex.EncodeToString(sum[:]) + ".lock"
}
