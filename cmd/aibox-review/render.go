package main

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

	"github.com/projectious-work/aibox/internal/review"
	"github.com/projectious-work/aibox/internal/theme"
)

var genIDRe = regexp.MustCompile(`^[0-9a-f]{12}$`)

// consumers of native override paths in the order of the stale input (sorted by name).
func (p process) nativeExisting() []string {
	var out []string
	for name, path := range p.nativePaths() {
		if lexists(path) {
			out = append(out, name)
		}
	}
	sort.Strings(out)
	return out
}

// themeState reads the selection record (RV-070): the render input, whether the id is known, the SHA-256 of the record
// bytes (empty where absent). An invalid record is an error.
func (p process) themeState() (in review.RenderInput, known bool, selSHA string, id string, err error) {
	delta := p.deltaPresent()
	data, rerr := readBounded(p.selectionPath())
	if rerr != nil {
		if errors.Is(rerr, os.ErrNotExist) {
			in, _ = review.RenderInputFor(nil, delta)
			return in, true, "", "", nil
		}
		in, _ = review.RenderInputFor(nil, delta)
		if errors.Is(rerr, errNotRegular) {
			// m7: a FIFO, a device, a directory or a socket is an invalid selection, never opened for reading
			return in, true, "", "", review.NewError("invalid_input", "selection.json is not a regular file")
		}
		return in, true, "", "", nil
	}
	sel, perr := review.ParseSelection(data)
	if perr != nil {
		return review.RenderInput{Delta: delta}, true, "", "", perr
	}
	in, known = review.RenderInputFor(&sel, delta)
	return in, known, review.SHA256Hex(data), sel.ID, nil
}

var errNotRegular = errors.New("not a regular file")

// readBounded reads a regular file of at most 1 MiB. The file is opened without blocking and its type is read from the open
// descriptor, so that a FIFO with no writer never blocks the command (RV-091).
func readBounded(path string) ([]byte, error) {
	f, err := os.OpenFile(path, os.O_RDONLY|syscall.O_NONBLOCK, 0)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	fi, err := f.Stat()
	if err != nil {
		return nil, err
	}
	if !fi.Mode().IsRegular() {
		return nil, fmt.Errorf("%s: %w", path, errNotRegular)
	}
	data, err := io.ReadAll(io.LimitReader(f, 1<<20+1))
	if err != nil {
		return nil, err
	}
	if len(data) > 1<<20 {
		return nil, fmt.Errorf("%s is larger than 1 MiB", path)
	}
	return data, nil
}

// staleInput is render.staleInput.
func staleInput(selSHA string, delta bool, native []string) string {
	var sel any
	if selSHA != "" {
		sel = selSHA
	}
	if native == nil {
		native = []string{}
	}
	return review.SHA256Hex([]byte(review.Canonical(map[string]any{"selection": sel, "delta": delta, "nativeOverrides": native})))
}

func (p process) currentManifest() (review.Manifest, string, bool) {
	cur := filepath.Join(p.reviewDir(), "current")
	target, err := os.Readlink(cur)
	if err != nil || !genIDRe.MatchString(target) {
		return review.Manifest{}, "", false
	}
	data, err := os.ReadFile(filepath.Join(p.reviewDir(), target, "manifest.json"))
	if err != nil {
		return review.Manifest{}, "", false
	}
	var m review.Manifest
	if json.Unmarshal(data, &m) != nil || m.GenerationID != target {
		return review.Manifest{}, "", false
	}
	return m, target, true
}

func (p process) staleFile() string { return filepath.Join(p.reviewDir(), "stale-input") }

// isStale compares the stale input with the one recorded at the last render. The manifest has no member for it (spec
// defect SD-1 of the dev note); the record is the file stale-input beside the generations, and where it is missing the
// input digest of the manifest decides.
func (p process) isStale(in review.RenderInput, st string) (renderPresent, stale bool) {
	m, _, ok := p.currentManifest()
	if !ok {
		return false, true
	}
	if rec, err := os.ReadFile(p.staleFile()); err == nil {
		return true, strings.TrimSpace(string(rec)) != st
	}
	return true, m.InputDigest != review.SHA256Hex([]byte(review.Canonical(in)))
}

func cmdRender(p process, args []string) int {
	pa, err := (flagSet{bare: map[string]bool{"--if-stale": true}, one: map[string]bool{"--format": true}}).parse(args)
	if err != nil {
		return p.fail(formatOfArgs(args), err)
	}
	f := pa.fmt
	if pa.hasDD || len(pa.pos) > 0 {
		return p.fail(f, usageErr("render takes no positional argument"))
	}
	res, err := p.render(pa.bare["--if-stale"])
	if err != nil {
		return p.fail(f, err)
	}
	if f == jsonFormat {
		p.printJSON(object{{"schemaVersion", "aibox.review-render/v1"}, {"generationId", res.id}, {"changed", res.changed}, {"themeSource", res.themeSource}})
		return 0
	}
	state := "unchanged"
	if res.changed {
		state = "changed"
	}
	fmt.Fprintf(p.stdout, "%s %s\n", res.id, state)
	return 0
}

type renderResult struct {
	id          string
	changed     bool
	themeSource string
}

// render is RV-080 to RV-088.
func (p process) render(ifStale bool) (renderResult, error) {
	in, known, selSHA, _, err := p.themeState()
	if err != nil {
		return renderResult{}, err
	}
	source := "neutral"
	if in.Theme != nil {
		source = "selection"
	}
	_ = known
	st := staleInput(selSHA, in.Delta, p.nativeExisting())
	if ifStale {
		if present, stale := p.isStale(in, st); present && !stale {
			_, id, _ := p.currentManifest()
			return renderResult{id: id, themeSource: source}, nil
		}
	}
	files, err := review.Render(in)
	if err != nil {
		return renderResult{}, err
	}
	manifest := review.BuildManifest(in, files)
	base := p.reviewDir()
	if err := p.checkReviewDir(base); err != nil {
		return renderResult{}, err
	}
	if err := os.MkdirAll(base, 0o755); err != nil {
		return renderResult{}, fmt.Errorf("the render directory could not be created")
	}
	if err := p.checkReviewDir(base); err != nil {
		return renderResult{}, err
	}
	prevID := ""
	if target, err := os.Readlink(filepath.Join(base, "current")); err == nil {
		prevID = target
	} else if lexists(filepath.Join(base, "current")) {
		return renderResult{}, review.NewError("target_not_owned", "the entry current of the render directory is not a symbolic link")
	}
	if prevID != "" && !genIDRe.MatchString(prevID) {
		return renderResult{}, review.NewError("target_not_owned", "the link current of the render directory points outside the generations")
	}
	p.removeLeftovers(base)
	final := filepath.Join(base, manifest.GenerationID)
	verified := false
	if info, err := os.Lstat(final); err == nil {
		if !info.IsDir() || info.Mode()&os.ModeSymlink != 0 || !p.ownedAndPrivate(info) {
			return renderResult{}, review.NewError("target_not_owned", "the generation directory "+manifest.GenerationID+" is not a directory of this user")
		}
		if !verifyGeneration(final, manifest) {
			return renderResult{}, review.NewError("target_not_owned", "the generation directory "+manifest.GenerationID+" does not match its manifest")
		}
		verified = true
	}
	if !verified {
		suffix := make([]byte, 6)
		_, _ = rand.Read(suffix)
		staging := filepath.Join(base, ".staging-"+hex.EncodeToString(suffix))
		if err := os.Mkdir(staging, 0o700); err != nil {
			return renderResult{}, fmt.Errorf("the staging directory could not be created")
		}
		fail := func(e error) (renderResult, error) {
			removeTree(staging)
			return renderResult{}, e
		}
		names := []string{"gitconfig", "lazygit.yml", "gh-dash.yml"}
		for _, n := range names {
			if err := os.WriteFile(filepath.Join(staging, n), []byte(files[n]), 0o644); err != nil {
				return fail(fmt.Errorf("a generated file could not be written"))
			}
		}
		if err := os.WriteFile(filepath.Join(staging, "manifest.json"), manifest.Bytes(), 0o644); err != nil {
			return fail(fmt.Errorf("the manifest could not be written"))
		}
		for _, n := range append(names, "manifest.json") {
			_ = os.Chmod(filepath.Join(staging, n), 0o644)
		}
		if err := validateStaging(staging, manifest); err != nil {
			return fail(err)
		}
		if err := os.Chmod(staging, 0o755); err != nil {
			return fail(err)
		}
		if err := os.Rename(staging, final); err != nil {
			return fail(fmt.Errorf("the generation could not be selected"))
		}
	}
	if err := switchCurrent(base, manifest.GenerationID); err != nil {
		return renderResult{}, err
	}
	_ = os.WriteFile(p.staleFile(), []byte(st+"\n"), 0o644)
	p.retain(base, manifest.GenerationID, prevID)
	p.emit("review.rendered", map[string]string{"generation": manifest.GenerationID, "files": "3"})
	return renderResult{id: manifest.GenerationID, changed: prevID != manifest.GenerationID, themeSource: source}, nil
}

// checkReviewDir is render.refusal for the render directory itself.
func (p process) checkReviewDir(base string) error {
	info, err := os.Lstat(base)
	if errors.Is(err, os.ErrNotExist) {
		return nil
	}
	if err != nil || info.Mode()&os.ModeSymlink != 0 || !info.IsDir() || !p.ownedAndPrivate(info) {
		return review.NewError("target_not_owned", "the render directory is a link, is not a directory, belongs to another user or is writable by group or others")
	}
	return nil
}

// ownedAndPrivate reports whether the entry belongs to the current user and is not writable by group or others.
func (p process) ownedAndPrivate(info os.FileInfo) bool {
	st, ok := info.Sys().(*syscall.Stat_t)
	if !ok {
		return false
	}
	return int(st.Uid) == os.Getuid() && info.Mode().Perm()&0o022 == 0
}

func verifyGeneration(dir string, m review.Manifest) bool {
	data, err := os.ReadFile(filepath.Join(dir, "manifest.json"))
	if err != nil {
		return false
	}
	var got review.Manifest
	if json.Unmarshal(data, &got) != nil || got.GenerationID != m.GenerationID || got.InputDigest != m.InputDigest || len(got.Files) != len(m.Files) {
		return false
	}
	for _, f := range m.Files {
		b, err := os.ReadFile(filepath.Join(dir, f.Path))
		if err != nil || review.SHA256Hex(b) != f.SHA256 {
			return false
		}
	}
	return string(data) == string(m.Bytes())
}

// validateStaging reads every file back and checks it against the manifest and the allowed keys (RV-084).
func validateStaging(dir string, m review.Manifest) error {
	if !verifyGeneration(dir, m) {
		return fmt.Errorf("the staged generation does not match its manifest")
	}
	return nil
}

func switchCurrent(base, id string) error {
	suffix := make([]byte, 6)
	_, _ = rand.Read(suffix)
	tmp := filepath.Join(base, ".current-"+hex.EncodeToString(suffix))
	if err := os.Symlink(id, tmp); err != nil {
		return fmt.Errorf("the link could not be created")
	}
	if err := os.Rename(tmp, filepath.Join(base, "current")); err != nil {
		_ = os.Remove(tmp)
		return fmt.Errorf("the generation could not be selected")
	}
	return nil
}

// removeLeftovers deletes the staging directories and temporary links of a crashed render (RV-084).
func (p process) removeLeftovers(base string) {
	entries, _ := os.ReadDir(base)
	for _, e := range entries {
		name := e.Name()
		path := filepath.Join(base, name)
		info, err := os.Lstat(path)
		if err != nil {
			continue
		}
		switch {
		case strings.HasPrefix(name, ".current-") && info.Mode()&os.ModeSymlink != 0:
			_ = os.Remove(path)
		case strings.HasPrefix(name, ".staging-") && info.IsDir() && info.Mode()&os.ModeSymlink == 0 && p.ownedAndPrivate(info):
			removeTree(path)
		}
	}
}

// removeTree deletes a directory of regular files file by file and then with rmdir; it never recurses into a directory.
func removeTree(dir string) {
	entries, err := os.ReadDir(dir)
	if err != nil {
		return
	}
	for _, e := range entries {
		if e.IsDir() {
			return
		}
		_ = os.Remove(filepath.Join(dir, e.Name()))
	}
	_ = os.Remove(dir)
}

// retain is render.retention: the new and the previous generation stay; other real directories named by twelve hexadecimal
// characters, owned by the user and whose manifest names owner aibox are removed file by file and then with rmdir.
func (p process) retain(base, keepA, keepB string) {
	entries, _ := os.ReadDir(base)
	for _, e := range entries {
		name := e.Name()
		if !genIDRe.MatchString(name) || name == keepA || name == keepB {
			continue
		}
		path := filepath.Join(base, name)
		info, err := os.Lstat(path)
		if err != nil || !info.IsDir() || info.Mode()&os.ModeSymlink != 0 || !p.ownedAndPrivate(info) {
			continue
		}
		data, err := os.ReadFile(filepath.Join(path, "manifest.json"))
		if err != nil {
			continue
		}
		var m review.Manifest
		if json.Unmarshal(data, &m) != nil || len(m.Files) == 0 {
			continue
		}
		owned := true
		for _, f := range m.Files {
			owned = owned && f.Owner == "aibox"
		}
		if owned {
			removeTree(path)
		}
	}
}

var _ = theme.Families
