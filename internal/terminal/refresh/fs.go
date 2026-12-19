package refresh

import (
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"syscall"

	"github.com/projectious-work/aibox/internal/terminal/render"
)

var generationName = regexp.MustCompile(`^[0-9a-f]{12}$`)

const maxFileBytes = 1 << 20

// notOwned is a refusal of TW-014 (error target_not_owned).
// removable is true where the managed link `current` itself is what is wrong (it is not a link to a generation): removing it lets the next
// refresh select a new generation, which editing the configuration does not.
type notOwned struct {
	msg       string
	removable string
}

func (e *notOwned) Error() string { return e.msg }

func refuse(format string, args ...any) error { return &notOwned{msg: fmt.Sprintf(format, args...)} }

// refuseCurrent refuses because the path of `current` is not the link that aibox owns; the message names the way out.
func refuseCurrent(current, format string, args ...any) error {
	return &notOwned{msg: fmt.Sprintf(format, args...) + "; remove " + current + " and run refresh again, which selects a new generation", removable: current}
}

func randomSuffix() string {
	b := make([]byte, 6)
	_, _ = rand.Read(b)
	return hex.EncodeToString(b)
}

// layout holds the resolved managed paths.
type layout struct {
	configHome string // as given, absolute
	aibox      string
	generated  string
	current    string
	starterDir string
	starter    string
	// symlinkedParent is true where $XDG_CONFIG_HOME or its tmux directory
	// is a symbolic link that was accepted (TW-014).
	symlinkedParent bool
}

func (s *Service) layout() layout {
	home := s.d.ConfigHome
	l := layout{configHome: home}
	l.aibox = filepath.Join(home, "aibox")
	l.generated = filepath.Join(l.aibox, "generated")
	l.current = filepath.Join(l.generated, "current")
	l.starterDir = filepath.Join(home, "tmux")
	l.starter = filepath.Join(l.starterDir, "tmux.conf")
	return l
}

func ownedByUser(info os.FileInfo) bool {
	stat, ok := info.Sys().(*syscall.Stat_t)
	return ok && stat.Uid == uint32(os.Geteuid())
}

// acceptableDir reports whether info is a directory owned by the user and
// not writable by group or others.
func acceptableDir(info os.FileInfo) bool {
	return info.IsDir() && ownedByUser(info) && info.Mode().Perm()&0o022 == 0
}

// checkDirChain checks one directory below the configuration home that aibox
// writes into (TW-014): absent is fine; present must be a real directory.
func checkDir(path string) error {
	info, err := os.Lstat(path)
	if errors.Is(err, os.ErrNotExist) {
		return nil
	}
	if err != nil {
		return refuse("%s cannot be inspected", path)
	}
	if info.Mode()&os.ModeSymlink != 0 {
		return refuse("%s is a symbolic link that aibox does not own", path)
	}
	if !acceptableDir(info) {
		return refuse("%s is not a directory owned by the user and closed to group and others", path)
	}
	return nil
}

// checkParentLink accepts a symbolic link that resolves to a directory owned
// by the user and not writable by group or others (dotfile managers).
func checkParentLink(path string) (link bool, err error) {
	info, err := os.Lstat(path)
	if errors.Is(err, os.ErrNotExist) {
		return false, nil
	}
	if err != nil {
		return false, refuse("%s cannot be inspected", path)
	}
	if info.Mode()&os.ModeSymlink == 0 {
		if !info.IsDir() || !ownedByUser(info) {
			return false, refuse("%s is not a directory owned by the user", path)
		}
		return false, nil
	}
	resolved, err := os.Stat(path)
	if err != nil || !acceptableDir(resolved) {
		return true, refuse("%s is a symbolic link to something that is not a directory owned by the user and closed to group and others", path)
	}
	return true, nil
}

// preflight performs the checks of TW-014 that need no generation ID.
func (s *Service) preflight() (layout, error) {
	l := s.layout()
	if !filepath.IsAbs(l.configHome) {
		return l, refuse("the configuration home is not an absolute path")
	}
	link, err := checkParentLink(l.configHome)
	if err != nil {
		return l, err
	}
	l.symlinkedParent = link
	if real, err := filepath.EvalSymlinks(l.configHome); err == nil {
		// aibox and generated, resolved, must lie inside the resolved home.
		for _, p := range []string{l.aibox, l.generated} {
			if err := checkDir(p); err != nil {
				return l, err
			}
			if resolved, err := filepath.EvalSymlinks(p); err == nil && !strings.HasPrefix(resolved+"/", real+"/") {
				return l, refuse("%s resolves outside the configuration home", p)
			}
		}
	}
	tmuxLink, err := checkParentLink(l.starterDir)
	if err != nil {
		return l, err
	}
	l.symlinkedParent = l.symlinkedParent || tmuxLink
	if info, err := os.Lstat(l.starter); err == nil && info.Mode()&os.ModeSymlink != 0 {
		// An existing starter is only read; a link is read through as the file it names.
		if _, err := os.Stat(l.starter); err != nil {
			return l, refuse("%s is a dangling symbolic link", l.starter)
		}
	}
	if _, err := currentID(l.generated, l.current); err != nil {
		return l, err
	}
	return l, nil
}

// currentID returns the ID that generated/current selects ("" where it does
// not exist). Anything other than a symbolic link to a generation entry of
// generated/ is not owned by aibox (TW-010, TW-014).
func currentID(generated, current string) (string, error) {
	info, err := os.Lstat(current)
	if errors.Is(err, os.ErrNotExist) {
		return "", nil
	}
	if err != nil {
		return "", refuse("%s cannot be inspected", current)
	}
	if info.Mode()&os.ModeSymlink == 0 {
		return "", refuseCurrent(current, "%s is not the symbolic link that aibox owns", current)
	}
	target, err := os.Readlink(current)
	if err != nil {
		return "", refuse("%s cannot be read", current)
	}
	if filepath.IsAbs(target) {
		if filepath.Dir(target) != generated {
			return "", refuseCurrent(current, "%s points outside the generated directory", current)
		}
		target = filepath.Base(target)
	}
	if !generationName.MatchString(target) {
		return "", refuseCurrent(current, "%s points to something that is not a generation of aibox", current)
	}
	return target, nil
}

// readBounded reads a regular file below dir without following a link.
func readBounded(dir, rel string) ([]byte, error) {
	path := filepath.Join(dir, rel)
	fd, err := syscall.Open(path, syscall.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_CLOEXEC, 0)
	if err != nil {
		return nil, err
	}
	file := os.NewFile(uintptr(fd), path)
	defer file.Close()
	info, err := file.Stat()
	if err != nil || !info.Mode().IsRegular() {
		return nil, errors.New("not a regular file")
	}
	data, err := io.ReadAll(io.LimitReader(file, maxFileBytes+1))
	if err != nil || len(data) > maxFileBytes {
		return nil, errors.New("file too large")
	}
	return data, nil
}

// verifyGeneration verifies an existing generation directory: a real
// directory owned by the user, a valid manifest naming owner aibox, every
// listed file a regular file with its recorded hash.
func verifyGeneration(generated, id string) ([]string, error) {
	dir := filepath.Join(generated, id)
	info, err := os.Lstat(dir)
	if err != nil {
		return nil, err
	}
	if info.Mode()&os.ModeSymlink != 0 || !acceptableDir(info) {
		return nil, refuse("the generation directory %s is not a directory that aibox owns", dir)
	}
	manifest, err := readBounded(dir, "manifest.json")
	if err != nil {
		return nil, refuse("the generation %s has no readable manifest", id)
	}
	var head struct {
		GenerationID string `json:"generationId"`
	}
	if json.Unmarshal(manifest, &head) != nil || head.GenerationID != id {
		return nil, refuse("the manifest of the generation %s does not name it", id)
	}
	listed, err := render.VerifyManifest(manifest, func(rel string) ([]byte, error) { return readBounded(dir, rel) })
	if err != nil {
		return nil, refuse("the generation %s does not match its manifest", id)
	}
	return listed, nil
}

// stage writes the generation into a private staging directory next to its
// final name and returns that directory.
func stage(generated string, gen render.Generation) (string, error) {
	if err := os.MkdirAll(generated, 0o755); err != nil {
		return "", err
	}
	dir := filepath.Join(generated, ".staging-"+randomSuffix())
	if err := os.Mkdir(dir, 0o700); err != nil {
		return "", err
	}
	write := func(rel, mode string, data []byte) error {
		path := filepath.Join(dir, rel)
		if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
			return err
		}
		file, err := os.OpenFile(path, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o600)
		if err != nil {
			return err
		}
		_, err = file.Write(data)
		if err == nil {
			err = file.Sync()
		}
		if closeErr := file.Close(); err == nil {
			err = closeErr
		}
		if err != nil {
			return err
		}
		perm := os.FileMode(0o644)
		if mode == "0755" {
			perm = 0o755
		}
		return os.Chmod(path, perm)
	}
	fail := func(err error) (string, error) {
		_ = removeTree(dir)
		return "", err
	}
	for _, f := range gen.Files {
		if len(f.Data) > maxFileBytes {
			return fail(errors.New("a generated file exceeds one MiB"))
		}
		if err := write(f.Path, f.Mode, f.Data); err != nil {
			return fail(err)
		}
	}
	if err := write("manifest.json", "0644", gen.Manifest); err != nil {
		return fail(err)
	}
	// Validate every file of the staged generation.
	if _, err := render.VerifyManifest(gen.Manifest, func(rel string) ([]byte, error) { return readBounded(dir, rel) }); err != nil {
		return fail(fmt.Errorf("the staged generation does not verify: %w", err))
	}
	return dir, nil
}

// promote renames the staging directory to its final name.
func promote(staging, final string) error {
	if err := filepath.WalkDir(staging, func(path string, d os.DirEntry, err error) error {
		if err == nil && d.IsDir() {
			return os.Chmod(path, 0o755)
		}
		return err
	}); err != nil {
		return err
	}
	if _, err := os.Lstat(final); err == nil {
		return refuse("%s appeared while staging", final)
	}
	return os.Rename(staging, final)
}

// removeTree removes a directory that aibox created, entry by entry,
// refusing to follow a symbolic link (the staging leftovers of TW-013).
func removeTree(dir string) error {
	entries, err := os.ReadDir(dir)
	if err != nil {
		return err
	}
	for _, entry := range entries {
		path := filepath.Join(dir, entry.Name())
		info, err := os.Lstat(path)
		if err != nil {
			return err
		}
		if info.IsDir() {
			if err := removeTree(path); err != nil {
				return err
			}
			continue
		}
		if err := os.Remove(path); err != nil {
			return err
		}
	}
	return os.Remove(dir)
}

// cleanLeftovers removes the staging directories and temporary links that a
// crash left behind; they are never selected (TW-013).
func cleanLeftovers(generated string) {
	entries, err := os.ReadDir(generated)
	if err != nil {
		return
	}
	for _, entry := range entries {
		name := entry.Name()
		path := filepath.Join(generated, name)
		info, err := os.Lstat(path)
		if err != nil {
			continue
		}
		switch {
		case strings.HasPrefix(name, ".current-") && info.Mode()&os.ModeSymlink != 0:
			_ = os.Remove(path)
		case strings.HasPrefix(name, ".staging-") && info.IsDir() && ownedByUser(info):
			_ = removeTree(path)
		}
	}
}

// selectGeneration replaces generated/current atomically through a
// temporary link (TW-010).
func selectGeneration(l layout, id string) error {
	temp := filepath.Join(l.generated, ".current-"+randomSuffix())
	if err := os.Symlink(id, temp); err != nil {
		return err
	}
	if err := os.Rename(temp, l.current); err != nil {
		_ = os.Remove(temp)
		return err
	}
	return nil
}

// clearPointer removes generated/current (the restore where no previous
// generation existed).
func clearPointer(l layout) error {
	if err := os.Remove(l.current); err != nil && !errors.Is(err, os.ErrNotExist) {
		return err
	}
	return nil
}

// starterText is files.nativeStarter with absolute paths.
func starterText(l layout) string {
	return "# aibox native starter\nsource-file -q " + filepath.Join(l.current, "tmux", "tmux.conf") +
		"\nsource-file -q " + filepath.Join(l.starterDir, "user.conf") + "\n"
}

// ensureStarter creates the native starter where it is absent, without ever
// replacing a file (TW-016); created tells whether it did. active tells
// whether the starter holds the include line.
func ensureStarter(l layout, include string) (created, active bool, err error) {
	if data, rerr := os.ReadFile(l.starter); rerr == nil {
		return false, containsLine(string(data), include), nil
	} else if !errors.Is(rerr, os.ErrNotExist) {
		return false, false, nil
	}
	if err := os.MkdirAll(l.starterDir, 0o755); err != nil {
		return false, false, err
	}
	temp := filepath.Join(l.starterDir, ".tmux.conf."+randomSuffix())
	file, err := os.OpenFile(temp, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o600)
	if err != nil {
		return false, false, err
	}
	defer os.Remove(temp)
	_, err = file.WriteString(starterText(l))
	if err == nil {
		err = file.Sync()
	}
	if closeErr := file.Close(); err == nil {
		err = closeErr
	}
	if err == nil {
		err = os.Chmod(temp, 0o644)
	}
	if err != nil {
		return false, false, err
	}
	if err := os.Link(temp, l.starter); err != nil {
		if errors.Is(err, os.ErrExist) {
			data, _ := os.ReadFile(l.starter)
			return false, containsLine(string(data), include), nil
		}
		return false, false, err
	}
	return true, true, nil
}

func containsLine(text, line string) bool {
	for _, candidate := range strings.Split(text, "\n") {
		if strings.TrimSpace(candidate) == line {
			return true
		}
	}
	return false
}

// pruneGenerations deletes the generation directories other than keep that
// aibox owns (TW-017); every other entry stays. It returns the names left in
// place that look like entries of aibox but were not deleted.
func pruneGenerations(generated string, keep ...string) (left []string) {
	entries, err := os.ReadDir(generated)
	if err != nil {
		return nil
	}
	keepSet := map[string]bool{"current": true}
	for _, k := range keep {
		keepSet[k] = true
	}
	for _, entry := range entries {
		name := entry.Name()
		if keepSet[name] || strings.HasPrefix(name, ".") {
			continue
		}
		path := filepath.Join(generated, name)
		info, err := os.Lstat(path)
		if err != nil || !info.IsDir() || info.Mode()&os.ModeSymlink != 0 || !generationName.MatchString(name) || !ownedByUser(info) {
			left = append(left, name)
			continue
		}
		listed, err := verifyManifestOnly(generated, name)
		if err != nil {
			left = append(left, name)
			continue
		}
		if !deleteListed(path, listed) {
			left = append(left, name)
		}
	}
	sort.Strings(left)
	return left
}

// verifyManifestOnly reads a manifest and returns its listed paths without
// requiring the files to match (a damaged generation may still be removed
// where the manifest is valid and names owner aibox).
func verifyManifestOnly(generated, id string) ([]string, error) {
	dir := filepath.Join(generated, id)
	data, err := readBounded(dir, "manifest.json")
	if err != nil {
		return nil, err
	}
	var m struct {
		GenerationID string `json:"generationId"`
		Files        []struct {
			Path  string `json:"path"`
			Owner string `json:"owner"`
		} `json:"files"`
	}
	if json.Unmarshal(data, &m) != nil || m.GenerationID != id || len(m.Files) == 0 || len(m.Files) > 64 {
		return nil, errors.New("invalid manifest")
	}
	var listed []string
	for _, f := range m.Files {
		clean := filepath.Clean(f.Path)
		if f.Owner != "aibox" || filepath.IsAbs(clean) || clean != f.Path || strings.HasPrefix(clean, "..") {
			return nil, errors.New("invalid manifest entry")
		}
		listed = append(listed, clean)
	}
	return listed, nil
}

// deleteListed removes exactly the listed files and the manifest, then the
// directories with rmdir, never recursively.
func deleteListed(dir string, listed []string) bool {
	dirs := map[string]bool{}
	ok := true
	for _, rel := range append(append([]string{}, listed...), "manifest.json") {
		path := filepath.Join(dir, rel)
		info, err := os.Lstat(path)
		if err != nil || !info.Mode().IsRegular() {
			ok = ok && errors.Is(err, os.ErrNotExist)
			continue
		}
		if os.Remove(path) != nil {
			ok = false
		}
		for d := filepath.Dir(path); d != dir && strings.HasPrefix(d, dir); d = filepath.Dir(d) {
			dirs[d] = true
		}
	}
	ordered := make([]string, 0, len(dirs))
	for d := range dirs {
		ordered = append(ordered, d)
	}
	sort.Slice(ordered, func(i, j int) bool { return len(ordered[i]) > len(ordered[j]) })
	for _, d := range ordered {
		if os.Remove(d) != nil {
			ok = false
		}
	}
	if os.Remove(dir) != nil {
		ok = false
	}
	return ok
}
