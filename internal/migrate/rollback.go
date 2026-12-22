package migrate

import (
	"fmt"
	"io/fs"
	"sort"
	"strconv"
	"strings"

	"github.com/projectious-work/aibox/internal/contract"
)

// KeptFile is a file that the rollback moved into the folder of the run instead of deleting or overwriting it.
type KeptFile struct {
	Path  string
	To    string
	State string // planned (the file the migration wrote) or edited (changed after the migration)
}

// RollbackOutcome is the result of a rollback run.
type RollbackOutcome struct {
	Outcome string // succeeded or no_change
	Kept    []KeptFile
	Folder  string
}

func (r *Run) backups() map[string]*Obj {
	out := map[string]*Obj{}
	for _, rec := range r.seg() {
		if event(rec) == "backup" {
			out[strOf(rec, "path")] = rec
		}
	}
	return out
}

// verifyBackups checks, before the first change, that every backup that the journal records is intact and that every
// replaced output has one (MG-104).
func (r *Run) verifyBackups() []string {
	st, err := r.state()
	if err != nil {
		return []string{"state"}
	}
	bad := map[string]bool{}
	bk := r.backups()
	for p, rec := range bk {
		b, err := st.ReadFile(r.mdir + "/backup/" + p)
		if err != nil || Sha(b) != strOf(rec, "sha256") {
			bad[p] = true
		}
	}
	for _, o := range r.outs {
		if o.Action != "replace" {
			continue
		}
		if _, ok := bk[o.Path]; ok {
			continue
		}
		c, present := r.cur(o.Path)
		if o.Before == nil || !present || c != *o.Before {
			bad[o.Path] = true
		}
	}
	out := make([]string, 0, len(bad))
	for p := range bad {
		out = append(out, p)
	}
	sort.Strings(out)
	return out
}

// restored records a project path that the rollback changed, once, so that an interrupted rollback reports partial with the
// confirmed effects (MG-090).
func (r *Run) restored(path string) { r.undone(path, "restore") }

// undone records what the rollback did to a path, once per path; the later step names it.
func (r *Run) undone(path, action string) {
	for i, e := range r.completed {
		if e.Resource == path {
			r.completed[i].Action = action
			return
		}
	}
	r.completed = append(r.completed, contract.Effect{Resource: path, Action: action, Status: "confirmed"})
}

func (r *Run) folderName() (string, error) {
	st, err := r.state()
	if err != nil {
		return "", err
	}
	base := "rolled-back/" + strings.ReplaceAll(r.now(), ":", "")
	name := base
	for n := 2; ; n++ {
		if _, err := st.Lstat(r.mdir + "/" + name); err != nil {
			return name, nil
		}
		name = fmt.Sprintf("%s-%d", base, n)
	}
}

// Rollback restores every replaced file from its backup and moves every created file, and every file that was changed
// after the migration, with its content into rolled-back/<time>/ of the migration state before it restores or removes
// the place (MG-100, MG-101). It deletes nothing that is not its own temporary file. A resumed rollback does not touch a
// path whose rb_restored or rb_moved record exists.
func (r *Run) Rollback() (*RollbackOutcome, error) {
	if err := r.openJournal(); err != nil {
		return nil, err
	}
	recs := r.seg()
	if len(recs) == 0 {
		return &RollbackOutcome{Outcome: "no_change"}, nil
	}
	if bad := r.verifyBackups(); len(bad) > 0 {
		var fs []Finding
		for _, p := range bad {
			fs = append(fs, newFinding("destination_unsafe", "backup unusable", p, "state", ""))
		}
		return nil, &refusedErr{"recovery_required", fmt.Sprintf("%d backup(s) are missing or differ from their record; nothing was changed.", len(bad)), "manual_recovery", fs}
	}
	var begun *Obj
	for _, rec := range recs {
		if event(rec) == "rollback_begin" {
			begun = rec
		}
	}
	if begun == nil {
		for _, o := range r.outs {
			if o.Action == "replace" {
				if err := r.needSafeCreate(); err != nil {
					return nil, err
				}
				break
			}
		}
	}
	if err := r.cleanupTemps(); err != nil {
		return nil, err
	}
	var folder string
	if begun != nil {
		folder = strOf(begun, "folder")
	} else {
		var err error
		if folder, err = r.folderName(); err != nil {
			return nil, err
		}
		if err := r.jappend("rollback_begin", "folder", folder); err != nil {
			return nil, err
		}
	}
	bk := r.backups()
	done := map[[2]string]bool{}
	for _, rec := range r.seg() {
		done[[2]string{event(rec), strOf(rec, "path")}] = true
	}
	for _, o := range r.outs {
		key := "rb_moved"
		if o.Action == "replace" {
			key = "rb_restored"
		}
		if done[[2]string{key, o.Path}] {
			continue // finished before an interruption: what stands there now is the user's
		}
		c, present := r.cur(o.Path)
		if present && c == curOther {
			return nil, &refusedErr{"migration_conflict", "A path is no longer a regular file; nothing more was changed.", "inspect_operation",
				[]Finding{newFinding("destination_unsafe", "not a regular file", o.Path, "dest:"+o.Path, "")}}
		}
		if o.Action == "replace" && present && o.Before != nil && c == *o.Before {
			continue
		}
		if o.Action == "create" && present && c != o.SHA256 && !done[[2]string{"activated", o.Path}] && !done[[2]string{"rb_kept", o.Path}] {
			continue // the migration never created it: the user's own file stays
		}
		if present { // the file that the migration created or that changed afterwards: kept, verified, then moved away
			data, err := r.proj.ReadFile(o.Path)
			if err != nil {
				return nil, err
			}
			rel := folder + "/" + o.Path
			st, _ := r.state()
			for n := 1; ; {
				prev, err := st.ReadFile(r.mdir + "/" + rel)
				if err != nil || Sha(prev) == Sha(data) {
					break
				}
				n++
				rel = folder + "/" + o.Path + "." + strconv.Itoa(n) // a kept file is never overwritten
			}
			dst := r.mdir + "/" + rel
			if _, err := st.ReadFile(dst); err != nil {
				if err := r.stateWrite(dst, data); err != nil {
					return nil, err
				}
			}
			already := false
			for _, rec := range r.seg() {
				if event(rec) == "rb_kept" && strOf(rec, "to") == rel {
					already = true
				}
			}
			if !already {
				if err := r.jappend("rb_kept", "path", o.Path, "to", rel, "sha256", Sha(data)); err != nil {
					return nil, err
				}
			}
			kept, err := st.ReadFile(dst)
			if err != nil || Sha(kept) != Sha(data) {
				return nil, &refusedErr{"postcondition_failed", "The kept copy differs.", "manual_recovery", nil}
			}
			crash, err := r.tick()
			if err != nil {
				return nil, err
			}
			if crash {
				return nil, errCrash
			}
			// the last look, parents included, directly before the removal (MG-084): the copy was taken several durable steps ago
			if c, present := r.cur(o.Path); !present || c != Sha(data) {
				return nil, changedInRollback("changed_during_apply", "changed", o.Path)
			}
			if err := r.proj.Remove(o.Path); err != nil {
				return nil, err
			}
			if o.Action == "replace" {
				r.undone(o.Path, "move_away") // not restored yet
			} else {
				r.restored(o.Path)
			}
			if err := r.jappend("rb_moved", "path", o.Path); err != nil {
				return nil, err
			}
		}
		if o.Action == "replace" {
			st, _ := r.state()
			data, err := st.ReadFile(r.mdir + "/backup/" + o.Path)
			if err != nil {
				return nil, err
			}
			mode, _ := strconv.ParseUint(strOf(bk[o.Path], "mode"), 8, 32)
			tmp, err := r.mkTemp("project", o.Path, data, fs.FileMode(mode))
			if err != nil {
				return nil, err
			}
			crash, err := r.tick()
			if err != nil {
				return nil, err
			}
			if crash {
				return nil, errCrash
			}
			if _, present := r.cur(o.Path); present { // a file that appeared, or a parent that became a link
				if err := r.cleanupTemps(); err != nil {
					return nil, err
				}
				return nil, changedInRollback("destination_exists", "appeared", o.Path)
			}
			if err := r.createFile(tmp, o.Path); err != nil {
				if isExist(err) {
					if cerr := r.cleanupTemps(); cerr != nil {
						return nil, cerr
					}
					return nil, &refusedErr{"migration_conflict", "A file appeared during the rollback; nothing more was changed.", "inspect_operation",
						[]Finding{newFinding("destination_exists", "appeared", o.Path, "dest:"+o.Path, "")}}
				}
				return nil, err
			}
			r.restored(o.Path)
			r.restored(o.Path)
			before := ""
			if o.Before != nil {
				before = *o.Before
			}
			if err := r.jappend("rb_restored", "path", o.Path, "sha256", before); err != nil {
				return nil, err
			}
		}
	}
	if err := r.jappend("rollback_done"); err != nil {
		return nil, err
	}
	return &RollbackOutcome{Outcome: "succeeded", Folder: folder, Kept: r.keptFiles()}, nil
}

// keptFiles lists the files that the journal records as kept in the rolled-back folder.
func (r *Run) keptFiles() (kept []KeptFile) {
	planned := map[string]string{}
	for _, o := range r.outs {
		planned[o.Path] = o.SHA256
	}
	for _, rec := range segmentOf(r.all) {
		if event(rec) == "rb_kept" {
			state := "edited"
			if strOf(rec, "sha256") == planned[strOf(rec, "path")] {
				state = "planned"
			}
			kept = append(kept, KeptFile{strOf(rec, "path"), strOf(rec, "to"), state})
		}
	}
	return kept
}

// keptEvidence names the rolled-back folder and every kept file.
func (r *Run) keptEvidence() (ev []string) {
	kept := r.keptFiles()
	for _, rec := range segmentOf(r.all) {
		if event(rec) == "rollback_begin" {
			ev = []string{"planId " + r.planID, "rolled-back " + strOf(rec, "folder")}
		}
	}
	for _, k := range kept {
		ev = append(ev, fmt.Sprintf("kept %s %s %s", k.State, k.Path, k.To))
	}
	return ev
}

// changedInRollback stops a rollback where a path no longer holds what it last saw: the user's content stays in place,
// and every copy that was kept stays.
func changedInRollback(code, reason, p string) error {
	return &refusedErr{"migration_conflict", "A file changed during the rollback; it was left as it is.", "inspect_operation",
		[]Finding{newFinding(code, reason, p, "dest:"+p, "")}}
}
