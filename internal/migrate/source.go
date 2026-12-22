package migrate

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"io"
	"io/fs"
	"os"
	"path"
	"regexp"
	"sort"
	"strings"
	"syscall"
)

// Kind of a path below the project root, looked at without following a link.
type Kind string

// The kinds a source path can have.
const (
	KindMissing Kind = "missing"
	KindFile    Kind = "file"
	KindDir     Kind = "dir"
	KindSymlink Kind = "symlink"
	KindSpecial Kind = "special"
	KindOutside Kind = "outside"
)

// SourceFS is the read-only port through which the plan sees the project (MG-003, MG-024, MG-130). Every path is
// relative to the project root; an implementation never follows a link and never leaves the root.
type SourceFS interface {
	// Kind checks every component with lstat; an absolute path or a `..` segment is KindOutside.
	Kind(rel string) Kind
	// ReadFile opens the file without following a link and reads at most limit+1 bytes.
	ReadFile(rel string, limit int64) ([]byte, error)
	// HashFile hashes the file as a stream and returns the digest and the size.
	HashFile(rel string) (digest string, size int64, err error)
	// List returns the names of a directory, sorted.
	List(rel string) ([]string, error)
	// Size is the size in bytes of the file as stat reports it.
	Size(rel string) int64
	// Mode is the permission bits of the file.
	Mode(rel string) uint32
	// Owner is the user that owns the file; UID is the user that runs the migration.
	Owner(rel string) int
	UID() int
	// Unreadable reports a file that cannot be read by this user.
	Unreadable(rel string) bool
	// SameFile reports that both paths are names of one file; a link that leaves the root is not followed.
	SameFile(a, b string) bool
	// Links is the number of names of the file.
	Links(rel string) uint64
}

// Facts are the test seams of MG-141 (state root and clock are elsewhere): file kinds, owners, sizes and unreadable files.
type Facts struct {
	UID        int
	HasUID     bool
	Kinds      map[string]Kind
	Owners     map[string]int
	Sizes      map[string]int64
	Unreadable []string
}

type factsFS struct {
	SourceFS
	f Facts
}

// WithFacts overlays the injected facts of a build with the tag mgtest.
func WithFacts(base SourceFS, f Facts) SourceFS { return factsFS{base, f} }

func (x factsFS) Kind(rel string) Kind {
	parts := strings.Split(rel, "/")
	for i := 1; i <= len(parts); i++ {
		if k, ok := x.f.Kinds[strings.Join(parts[:i], "/")]; ok {
			return k
		}
	}
	return x.SourceFS.Kind(rel)
}

func (x factsFS) Owner(rel string) int {
	if o, ok := x.f.Owners[rel]; ok {
		return o
	}
	return x.UID()
}

func (x factsFS) UID() int {
	if x.f.HasUID {
		return x.f.UID
	}
	return x.SourceFS.UID()
}

func (x factsFS) Size(rel string) int64 {
	if s, ok := x.f.Sizes[rel]; ok {
		return s
	}
	return x.SourceFS.Size(rel)
}

func (x factsFS) Unreadable(rel string) bool {
	for _, u := range x.f.Unreadable {
		if u == rel {
			return true
		}
	}
	return x.SourceFS.Unreadable(rel)
}

// ---------------------------------------------------------------- the operating-system adapter

type osSource struct {
	root *os.Root
	uid  int
}

// OpenSource opens the project root for reading. All reads go through os.Root, which cannot leave the root.
func OpenSource(dir string) (SourceFS, error) {
	r, err := os.OpenRoot(dir)
	if err != nil {
		return nil, err
	}
	return &osSource{root: r, uid: os.Geteuid()}, nil
}

func outside(rel string) bool {
	if rel == "" || strings.HasPrefix(rel, "/") || strings.ContainsRune(rel, 0) {
		return true
	}
	for _, p := range strings.Split(rel, "/") {
		if p == ".." {
			return true
		}
	}
	return false
}

func (s *osSource) Kind(rel string) Kind {
	if outside(rel) {
		return KindOutside
	}
	parts := strings.Split(path.Clean(rel), "/")
	for i := range parts {
		fi, err := s.root.Lstat(strings.Join(parts[:i+1], "/"))
		if err != nil {
			if errors.Is(err, fs.ErrNotExist) {
				return KindMissing
			}
			return KindSpecial
		}
		m := fi.Mode()
		if m&fs.ModeSymlink != 0 {
			return KindSymlink
		}
		last := i == len(parts)-1
		if !last && !m.IsDir() {
			return KindSpecial
		}
		if last {
			switch {
			case m.IsDir():
				return KindDir
			case m.IsRegular():
				return KindFile
			}
			return KindSpecial
		}
	}
	return KindDir
}

func (s *osSource) open(rel string) (*os.File, error) {
	return s.root.OpenFile(rel, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
}

func (s *osSource) ReadFile(rel string, limit int64) ([]byte, error) {
	f, err := s.open(rel)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	return io.ReadAll(io.LimitReader(f, limit+1))
}

func (s *osSource) HashFile(rel string) (string, int64, error) {
	f, err := s.open(rel)
	if err != nil {
		return "", 0, err
	}
	defer f.Close()
	h := sha256.New()
	n, err := io.Copy(h, f)
	if err != nil {
		return "", 0, err
	}
	return "sha256:" + hex.EncodeToString(h.Sum(nil)), n, nil
}

func (s *osSource) List(rel string) ([]string, error) {
	f, err := s.root.Open(rel)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	names, err := f.Readdirnames(-1)
	if err != nil {
		return nil, err
	}
	sort.Strings(names)
	return names, nil
}

func (s *osSource) Size(rel string) int64 {
	fi, err := s.root.Lstat(rel)
	if err != nil {
		return 0
	}
	return fi.Size()
}

func (s *osSource) Mode(rel string) uint32 {
	fi, err := s.root.Lstat(rel)
	if err != nil {
		return 0
	}
	return uint32(fi.Mode().Perm())
}

func (s *osSource) Owner(rel string) int {
	fi, err := s.root.Lstat(rel)
	if err != nil {
		return -1
	}
	if st, ok := fi.Sys().(*syscall.Stat_t); ok {
		return int(st.Uid)
	}
	return -1
}

func (s *osSource) UID() int { return s.uid }

func (s *osSource) Unreadable(string) bool { return false }

func (s *osSource) SameFile(a, b string) bool {
	x, errA := s.root.Stat(a)
	y, errB := s.root.Stat(b)
	return errA == nil && errB == nil && os.SameFile(x, y)
}

func (s *osSource) Links(rel string) uint64 {
	fi, err := s.root.Lstat(rel)
	if err != nil {
		return 0
	}
	if st, ok := fi.Sys().(*syscall.Stat_t); ok {
		return uint64(st.Nlink)
	}
	return 0
}

// ---------------------------------------------------------------- the reader of the plan

// src reads the inputs of one plan and records what it read: a digest per file, or of the structure only for a file
// that holds secrets (MG-011, MG-062).
type src struct {
	fs       SourceFS
	findings []Finding
	sources  map[string]*Obj
	// localEnvs are the env files that the settings and the snapshots name; they are private whatever their names.
	localEnvs []string
}

func newSrc(fs SourceFS) *src { return &src{fs: fs, sources: map[string]*Obj{}} }

func (s *src) kind(rel string) Kind { return s.fs.Kind(rel) }

func (s *src) ownerOK(rel string) bool { return s.fs.Owner(rel) == s.fs.UID() }

func (s *src) add(f Finding) { s.findings = append(s.findings, f) }

// bytesOf reads an optional input: nil when it is absent or not safe to read; the caller reports.
func (s *src) bytesOf(rel string) []byte {
	if s.kind(rel) != KindFile || !s.ownerOK(rel) {
		return nil
	}
	b, err := s.fs.ReadFile(rel, limitSourceFileBytes)
	if err != nil {
		return nil
	}
	return b
}

// read reads a required input (MG-024). A missing file is (nil, false) without a finding.
func (s *src) read(rel string, secret bool) (string, bool) {
	k := s.kind(rel)
	if k == KindMissing {
		return "", false
	}
	unreadable := s.fs.Unreadable(rel)
	size := s.fs.Size(rel)
	if k != KindFile || !s.ownerOK(rel) || unreadable || size > limitSourceFileBytes {
		code := ""
		switch k {
		case KindSymlink:
			code = "source_symlink"
		case KindSpecial, KindDir, KindOutside:
			code = "source_special_file"
		}
		if code == "" {
			switch {
			case unreadable:
				code = "source_unreadable"
			case !s.ownerOK(rel):
				code = "source_foreign_owner"
			default:
				code = "source_too_large"
			}
		}
		reason := string(k)
		if code == "source_too_large" {
			reason = "size"
		}
		s.add(newFinding(code, reason, rel, "v0:"+rel, ""))
		s.sources[rel] = O("path", rel, "kind", string(k), "sha256", nil, "digest", "unread")
		return "", false
	}
	data, err := s.fs.ReadFile(rel, limitSourceFileBytes)
	if err != nil || int64(len(data)) > limitSourceFileBytes {
		code := "source_unreadable"
		reason := "open"
		if err == nil {
			code, reason = "source_too_large", "size"
		}
		s.add(newFinding(code, reason, rel, "v0:"+rel, ""))
		s.sources[rel] = O("path", rel, "kind", "file", "sha256", nil, "digest", "unread")
		return "", false
	}
	d := O("path", rel, "kind", "file", "size", len(data))
	if secret {
		d.Set("sha256", nil).Set("digest", "structure:"+structureDigest(data))
	} else {
		d.Set("sha256", Sha(data))
	}
	s.sources[rel] = d
	return toValidUTF8(data), true
}

// readOptional reads an input that the configuration names (MG-024): absolute, `..`, link, special file or foreign
// owner are reported and never read.
func (s *src) readOptional(rel, key string) (string, bool) {
	k := s.kind(rel)
	if k == KindMissing {
		return "", false
	}
	if k != KindFile || !s.ownerOK(rel) {
		reason := string(k)
		if k == KindFile {
			reason = "foreign owner"
		}
		s.add(newFinding("input_not_read", reason, key, "v0:aibox.toml", ""))
		return "", false
	}
	if reason := s.privateReason(rel); reason != "" {
		s.add(newFinding("input_not_read", reason, key, "v0:aibox.toml", ""))
		return "", false
	}
	data, err := s.fs.ReadFile(rel, limitSourceFileBytes)
	if err != nil {
		s.add(newFinding("input_not_read", "unreadable", key, "v0:aibox.toml", ""))
		return "", false
	}
	if !utf8Valid(data) || maxInt64(int64(len(data)), s.fs.Size(rel)) > limitSourceFileBytes {
		reason := "size"
		if !utf8Valid(data) {
			reason = "not UTF-8"
		}
		s.add(newFinding("input_not_read", reason, key, "v0:aibox.toml", ""))
		return "", false
	}
	s.sources[rel] = O("path", rel, "kind", "file", "size", len(data), "sha256", Sha(data))
	return string(data), true
}

func maxInt64(a, b int64) int64 {
	if a > b {
		return a
	}
	return b
}

var structureRE = regexp.MustCompile(`(?m)^\s*([A-Za-z_][\w.\-\[\]]*)\s*=`)

// structureDigest hashes the key names of a file that holds secrets and nothing else (MG-062).
func structureDigest(data []byte) string {
	keys := []string{}
	for _, m := range structureRE.FindAllStringSubmatch(toValidUTF8(data), -1) {
		keys = append(keys, m[1])
	}
	sort.Strings(keys)
	return structureOfKeys(keys)
}

func structureOfKeys(keys []string) string {
	h := sha256.Sum256([]byte(Canon(strs(keys))))
	return hex.EncodeToString(h[:])[:32]
}
