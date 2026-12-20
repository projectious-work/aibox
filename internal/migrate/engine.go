package migrate

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
)

// Faults are the test seams of the durable effects (MG-141): the process dies after N effects, with a torn write or
// without, or the Nth effect fails with an I/O error.
type Faults struct {
	CrashAfter int // -1: never
	Torn       bool
	IOErrorAt  int // -1: never
	IOErrno    syscall.Errno
}

// NoFaults is the production setting.
var NoFaults = Faults{CrashAfter: -1, IOErrorAt: -1}

var errCrash = errors.New("simulated crash after a durable effect")

// IsCrash reports the simulated end of the process of the crash seam.
func IsCrash(err error) bool { return errors.Is(err, errCrash) }

// stoppedErr: a file differs from the plan; nothing was overwritten (MG-084).
type stoppedErr struct{ path string }

func (e *stoppedErr) Error() string { return "a file differs from the plan: " + e.path }

// refusedErr is a refusal with its findings.
type refusedErr struct {
	code, message, next string
	findings            []Finding
}

func (e *refusedErr) Error() string { return e.code + ": " + e.message }

// Run is one apply or rollback of a plan: the project and the state directory, the journal and the counter of durable
// effects. It is the port of the reference model's `Run` and keeps its order of effects.
type Run struct {
	proj, st tree
	stateDir string // <state>/aibox, created on the first write
	doc      *Obj
	planID   string
	digest   string
	texts    map[string]string
	private  map[string]string
	faults   Faults
	n        int
	clock    func() time.Time
	caps     []string
	hook     func(path string)
	ctx      context.Context // checked before every durable effect: a cancelled run stops at a boundary and stays resumable
	step     bool            // the stepping clock of the reference model (MG-141): every reading is one second later
	ticks    int

	mdir      string // migrations/<planId>, relative to the state directory
	jpath     string
	all       []*Obj
	completed []contract.Effect
	unknown   []contract.Effect
	outs      []PlanOutput
	scratch   int
}

// newRun prepares a run; nothing is written.
func newRun(proj tree, stateRoot string, doc *Obj, texts, private map[string]string, f Faults, clock func() time.Time, caps []string) *Run {
	id := docString(doc, "planId")
	r := &Run{proj: proj, stateDir: filepath.Join(stateRoot, "aibox"), doc: doc, planID: id, digest: docString(doc, "confirmation.digest"),
		texts: texts, private: private, faults: f, clock: clock, caps: caps, mdir: "migrations/" + id}
	r.jpath = r.mdir + "/journal.jsonl"
	for _, o := range Outputs(doc) {
		if o.Action == "create" || o.Action == "replace" {
			r.outs = append(r.outs, o)
		}
	}
	return r
}

// state opens the state directory for writing, creating it (0700) on first use.
func (r *Run) state() (tree, error) {
	if r.st != nil {
		return r.st, nil
	}
	if err := os.MkdirAll(r.stateDir, 0o700); err != nil {
		return nil, err
	}
	t, err := openTree(r.stateDir)
	if err != nil {
		return nil, err
	}
	r.st = t
	return t, nil
}

func (r *Run) scope(name string) (tree, error) {
	if name == "project" {
		return r.proj, nil
	}
	return r.state()
}

// ---------------------------------------------------------------- effects and the journal

// tick counts one durable effect. crash is true where the process must die before the effect (the caller writes the
// torn part, if any, and returns errCrash); an error is the injected I/O error of that effect.
func (r *Run) tick() (crash bool, err error) {
	if r.ctx != nil {
		if err := r.ctx.Err(); err != nil {
			return false, err
		}
	}
	if r.faults.IOErrorAt >= 0 && r.n == r.faults.IOErrorAt {
		return false, &os.PathError{Op: "write", Path: "journaled effect", Err: r.faults.IOErrno}
	}
	if r.faults.CrashAfter >= 0 && r.n >= r.faults.CrashAfter {
		return true, nil
	}
	r.n++
	return false, nil
}

func (r *Run) now() string {
	if r.step {
		r.ticks++
		return fmt.Sprintf("2026-12-20T12:%02d:%02dZ", r.ticks/60, r.ticks%60)
	}
	t := time.Now()
	if r.clock != nil {
		t = r.clock()
	}
	return t.UTC().Format("2006-01-02T15:04:05Z")
}

// openJournal reads the journal, cuts a torn tail (a crash during an append) before anything is appended, and refuses a
// damaged middle (MG-082).
func (r *Run) openJournal() error {
	recs, good, damaged, err := readJournal(filepath.Join(r.stateDir, r.jpath))
	if err != nil {
		return err
	}
	if damaged {
		return &refusedErr{"recovery_required", "The journal is damaged in the middle; resume is not possible.", "manual_recovery", nil}
	}
	if fi, serr := os.Lstat(filepath.Join(r.stateDir, r.jpath)); serr == nil && fi.Size() != good {
		st, err := r.state()
		if err != nil {
			return err
		}
		if err := st.Truncate(r.jpath, good); err != nil {
			return err
		}
	}
	r.all = recs
	r.ticks = len(recs)
	return nil
}

// seg is the records of the current run: since the last `begin`; empty after a finished rollback.
func (r *Run) seg() []*Obj {
	s := segmentOf(r.all)
	if len(s) > 0 && event(s[len(s)-1]) == "rollback_done" {
		return nil
	}
	return s
}

func (r *Run) ensureMdir() error {
	st, err := r.state()
	if err != nil {
		return err
	}
	for _, d := range []string{"migrations", r.mdir} {
		if err := st.Mkdir(d, 0o700); err != nil && !errors.Is(err, fs.ErrExist) {
			return err
		}
	}
	return nil
}

func (r *Run) jappend(ev string, kv ...any) error {
	rec := O("seq", len(r.all)+1, "event", ev, "at", r.now())
	for i := 0; i+1 < len(kv); i += 2 {
		rec.Set(kv[i].(string), kv[i+1])
	}
	crash, err := r.tick()
	if err != nil {
		return err
	}
	if crash {
		if r.faults.Torn {
			if err := r.ensureMdir(); err != nil {
				return err
			}
			line := journalLine(rec)
			if f, err := r.st.OpenAppend(r.jpath); err == nil {
				f.Write(line[:len(line)/2])
				f.Close()
			}
		}
		return errCrash
	}
	if err := r.ensureMdir(); err != nil {
		return err
	}
	f, err := r.st.OpenAppend(r.jpath)
	if err != nil {
		return err
	}
	if _, err := f.Write(journalLine(rec)); err != nil {
		f.Close()
		return err
	}
	if err := f.Sync(); err != nil {
		f.Close()
		return err
	}
	if err := f.Close(); err != nil {
		return err
	}
	r.all = append(r.all, rec)
	return nil
}

// ---------------------------------------------------------------- files

// parentsOK checks every parent component of an output path without following links, directly before each read, rename,
// link or removal (MG-084).
func (r *Run) parentsOK(rel string) bool {
	parts := strings.Split(rel, "/")
	for i := 1; i < len(parts); i++ {
		fi, err := r.proj.Lstat(strings.Join(parts[:i], "/"))
		if err != nil {
			continue // missing: nothing to follow
		}
		if fi.Mode()&fs.ModeSymlink != 0 || !fi.IsDir() {
			return false
		}
	}
	return true
}

const curOther = "\x00other"

// cur is the digest of a project file, "" (absent) or curOther (not a regular file, or reached through a link).
func (r *Run) cur(rel string) (string, bool) {
	if !r.parentsOK(rel) {
		return curOther, true
	}
	fi, err := r.proj.Lstat(rel)
	if err != nil {
		return "", false
	}
	if !fi.Mode().IsRegular() {
		return curOther, true
	}
	b, err := r.proj.ReadFile(rel)
	if err != nil {
		return curOther, true
	}
	return Sha(b), true
}

// mkdirs creates the missing directories below the root of a scope, one durable effect each.
func (r *Run) mkdirs(scope, dir string) error {
	if dir == "." || dir == "" {
		return nil
	}
	t, err := r.scope(scope)
	if err != nil {
		return err
	}
	parts := strings.Split(dir, "/")
	mode := fs.FileMode(0o755)
	if scope == "state" {
		mode = 0o700
	}
	for i := range parts {
		p := strings.Join(parts[:i+1], "/")
		if _, err := t.Lstat(p); err == nil {
			continue
		}
		crash, err := r.tick()
		if err != nil {
			return err
		}
		if crash {
			return errCrash
		}
		if err := t.Mkdir(p, mode); err != nil && !errors.Is(err, fs.ErrExist) {
			return err
		}
	}
	return nil
}

func randomToken() (string, error) {
	var b [8]byte
	if _, err := io.ReadFull(rand.Reader, b[:]); err != nil {
		return "", err
	}
	return hex.EncodeToString(b[:]), nil
}

// mkTemp writes a temporary file next to `final`: an exclusive random name, recorded in the journal before the file
// exists, created with O_EXCL, synced, then given its mode. It returns the relative path of the temporary file.
func (r *Run) mkTemp(scope, final string, data []byte, mode fs.FileMode) (string, error) {
	if scope == "project" && !r.parentsOK(final) {
		if err := r.cleanupTemps(); err != nil {
			return "", err
		}
		return "", &stoppedErr{final}
	}
	dir, base := splitDir(final)
	if err := r.mkdirs(scope, dir); err != nil {
		return "", err
	}
	t, err := r.scope(scope)
	if err != nil {
		return "", err
	}
	var tmp string
	for {
		tok, err := randomToken()
		if err != nil {
			return "", err
		}
		tmp = path.Join(dir, "."+base+"."+tok+".aibox-tmp")
		if _, err := t.Lstat(tmp); errors.Is(err, fs.ErrNotExist) {
			break
		}
	}
	if err := r.jappend("tmp", "path", tmp, "scope", scope); err != nil {
		return "", err
	}
	crash, err := r.tick()
	if err != nil {
		return "", err
	}
	if crash {
		if r.faults.Torn {
			if f, err := t.CreateExcl(tmp); err == nil {
				f.Write(data[:len(data)/2])
				f.Close()
			}
		}
		return "", errCrash
	}
	f, err := t.CreateExcl(tmp)
	if err != nil {
		return "", err
	}
	if _, err := f.Write(data); err != nil {
		f.Close()
		return "", err
	}
	if err := f.Sync(); err != nil {
		f.Close()
		return "", err
	}
	if err := f.Close(); err != nil {
		return "", err
	}
	if err := t.Chmod(tmp, mode); err != nil {
		return "", err
	}
	return tmp, nil
}

// stateWrite writes a file of the state directory through a temporary file.
func (r *Run) stateWrite(final string, data []byte) error {
	tmp, err := r.mkTemp("state", final, data, 0o600)
	if err != nil {
		return err
	}
	crash, err := r.tick()
	if err != nil {
		return err
	}
	if crash {
		return errCrash
	}
	return r.st.Replace(tmp, final)
}

// cleanupTemps removes the temporary files that the journal names, and nothing else (MG-083).
func (r *Run) cleanupTemps() error {
	for _, rec := range r.seg() {
		if event(rec) != "tmp" {
			continue
		}
		scope, rel := strOf(rec, "scope"), strOf(rec, "path")
		if scope == "project" && !r.parentsOK(rel) {
			continue // a linked parent: the temporary file is not reached through it
		}
		t, err := r.scope(scope)
		if err != nil {
			return err
		}
		fi, err := t.Lstat(rel)
		if err != nil {
			continue
		}
		if fi.Mode().IsRegular() {
			crash, err := r.tick()
			if err != nil {
				return err
			}
			if crash {
				return errCrash
			}
			if err := t.Remove(rel); err != nil && !errors.Is(err, fs.ErrNotExist) {
				return err
			}
		}
	}
	return nil
}

// createFile makes `tgt` appear with the content of `tmp`, failing with fs.ErrExist if it exists.
func (r *Run) createFile(tmp, tgt string) error {
	twoStep, err := r.proj.CreateNoReplace(tmp, tgt, r.caps)
	if err != nil {
		return err
	}
	if twoStep {
		crash, err := r.tick()
		if err != nil {
			return err
		}
		if crash {
			return errCrash
		}
		return r.proj.Remove(tmp)
	}
	return nil
}

func (r *Run) needSafeCreate() error {
	if len(r.caps) == 0 {
		return &os.PathError{Op: "create", Path: "project", Err: syscall.ENOTSUP}
	}
	return nil
}

// ---------------------------------------------------------------- apply

// Apply runs the steps of the plan (MG-082): backup, stage, validate, activate, verify, commit. It resumes a plan whose
// journal is in progress. freeBytes < 0 means that the free space is not checked.
func (r *Run) Apply(freeBytes int64) (string, error) {
	if err := r.openJournal(); err != nil {
		return "", err
	}
	recs := r.seg()
	for _, rec := range recs {
		if event(rec) == "committed" {
			return "no_change", nil
		}
	}
	if len(recs) == 0 {
		need := int64(4096)
		for _, o := range r.outs {
			need += 2 * int64(len(r.texts[o.Path]))
		}
		for _, t := range r.private {
			need += int64(len(t))
		}
		if freeBytes >= 0 && freeBytes < need {
			return "", &os.PathError{Op: "write", Path: "state", Err: syscall.ENOSPC}
		}
		if err := r.needSafeCreate(); err != nil {
			return "", err
		}
	}
	done := map[[2]string]bool{}
	for _, rec := range recs {
		done[[2]string{event(rec), strOf(rec, "path")}] = true
	}
	if len(recs) == 0 {
		if err := r.jappend("begin", "planDigest", r.digest); err != nil {
			return "", err
		}
	}
	manifest := r.mdir + "/manifest.json"
	if fi, err := r.statState(manifest); err != nil || !fi {
		if err := r.stateWrite(manifest, []byte(Pretty(r.doc))); err != nil {
			return "", err
		}
	}
	if err := r.cleanupTemps(); err != nil {
		return "", err
	}
	for _, o := range r.outs { // backups first: the originals are safe before the first output is touched
		if o.Action != "replace" || done[[2]string{"backup", o.Path}] {
			continue
		}
		c, present := r.cur(o.Path)
		if !present || o.Before == nil || c != *o.Before {
			return "", &stoppedErr{o.Path}
		}
		data, err := r.proj.ReadFile(o.Path)
		if err != nil {
			return "", err
		}
		fi, err := r.proj.Lstat(o.Path)
		if err != nil {
			return "", err
		}
		if err := r.stateWrite(r.mdir+"/backup/"+o.Path, data); err != nil {
			return "", err
		}
		if err := r.jappend("backup", "path", o.Path, "sha256", Sha(data), "mode", fmt.Sprintf("0%o", fi.Mode().Perm())); err != nil {
			return "", err
		}
	}
	for _, p := range PrivateOutputs(r.doc) {
		if ok, _ := r.statState(r.mdir + "/" + p.Path); ok {
			continue
		}
		if err := r.stateWrite(r.mdir+"/"+p.Path, []byte(r.private[p.Path])); err != nil {
			return "", err
		}
	}
	staged := map[string]string{}
	for _, o := range r.outs {
		if c, present := r.cur(o.Path); present && c == o.SHA256 {
			continue
		}
		mode, _ := strconv.ParseUint(o.Mode, 8, 32)
		tmp, err := r.mkTemp("project", o.Path, []byte(r.texts[o.Path]), fs.FileMode(mode))
		if err != nil {
			return "", err
		}
		staged[o.Path] = tmp
		if err := r.jappend("staged", "path", o.Path, "sha256", o.SHA256); err != nil {
			return "", err
		}
	}
	if err := r.validate(); err != nil {
		if cerr := r.cleanupTemps(); cerr != nil {
			return "", cerr
		}
		return "", &refusedErr{"postcondition_failed", "A staged definition does not validate: " + err.Error(), "manual_recovery", nil}
	}
	if !done[[2]string{"validated", ""}] {
		if err := r.jappend("validated"); err != nil {
			return "", err
		}
	}
	for _, o := range r.outs {
		if r.hook != nil {
			r.hook(o.Path) // a test edits a file here: after staging, directly before the comparison
		}
		c, present := r.cur(o.Path)
		if present && c == o.SHA256 {
			continue
		}
		ok := false
		switch {
		case c == curOther && present:
			ok = false
		case o.Action == "create":
			ok = !present
		default:
			ok = present && o.Before != nil && c == *o.Before
		}
		if !ok {
			if err := r.cleanupTemps(); err != nil {
				return "", err
			}
			return "", &stoppedErr{o.Path}
		}
		tmp := staged[o.Path]
		crash, err := r.tick()
		if err != nil {
			return "", err
		}
		if crash {
			return "", errCrash
		}
		r.unknown = []contract.Effect{{Resource: o.Path, Action: "activate", Status: "unknown"}}
		if o.Action == "create" {
			if err := r.createFile(tmp, o.Path); err != nil {
				if errors.Is(err, fs.ErrExist) {
					if cerr := r.cleanupTemps(); cerr != nil {
						return "", cerr
					}
					return "", &stoppedErr{o.Path}
				}
				return "", err
			}
		} else if err := r.proj.Replace(tmp, o.Path); err != nil {
			return "", err
		}
		r.unknown = nil
		r.completed = append(r.completed, contract.Effect{Resource: o.Path, Action: "activate", Status: "confirmed"})
		if err := r.jappend("activated", "path", o.Path, "sha256", o.SHA256); err != nil {
			return "", err
		}
	}
	for _, o := range r.outs {
		if c, present := r.cur(o.Path); !present || c != o.SHA256 {
			return "", &stoppedErr{o.Path}
		}
	}
	if err := r.jappend("verified"); err != nil {
		return "", err
	}
	if err := r.jappend("committed"); err != nil {
		return "", err
	}
	return "succeeded", nil
}

// statState reports whether a regular file exists in the state directory.
func (r *Run) statState(rel string) (bool, error) {
	if _, err := os.Lstat(filepath.Join(r.stateDir, rel)); err != nil {
		return false, nil
	}
	return true, nil
}

// validate checks every staged definition against the schema of customizations.aibox and the shape of a native
// definition (MG-083): it holds `build` and no `image`.
func (r *Run) validate() error {
	for _, o := range r.outs {
		if o.Kind != "definition" {
			continue
		}
		v, err := parseJSON([]byte(r.texts[o.Path]))
		if err != nil {
			return err
		}
		d := asObj(v)
		aib := asObj(asObj(d.M["customizations"]).M["aibox"])
		if viol := catalog().custom.validate(aib); len(viol) > 0 {
			return fmt.Errorf("customizations.aibox: %d violation(s)", len(viol))
		}
		if !d.Has("build") || d.Has("image") {
			return errors.New("the definition does not build from the Template Dockerfile")
		}
	}
	return nil
}
