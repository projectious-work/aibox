package sidebar

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"syscall"

	"github.com/projectious-work/aibox/internal/sidebar/seam"
)

// Limits of records.* (SB-042).
const (
	RecordMaxBytes   = 4096
	RecordDirMode    = 0o700
	RecordFileMode   = 0o600
	SessionRetention = 3600
	AccountRetention = 604800
	RetentionPeriod  = 60
	RecordReadLimit  = 64
)

// Dirs holds the resolved directories of the helper. State is empty where no absolute state directory could be resolved.
type Dirs struct{ Home, State string }

// DirsFrom resolves HOME and XDG_STATE_HOME (executables.inputsFromEnvironment, executables.homeRule, SB-124): an
// XDG_STATE_HOME that is empty or not absolute is ignored; then HOME must be absolute. Nothing is ever relative to the
// current directory.
func DirsFrom(getenv func(string) string) Dirs {
	d := Dirs{Home: getenv("HOME")}
	if !filepath.IsAbs(d.Home) {
		d.Home = ""
	}
	if xdg := getenv("XDG_STATE_HOME"); filepath.IsAbs(xdg) {
		d.State = xdg
	} else if d.Home != "" {
		d.State = filepath.Join(d.Home, ".local", "state")
	}
	return d
}

// Usable tells whether a state directory could be resolved (SB-124).
func (d Dirs) Usable() bool { return d.State != "" }

// Records is the records directory ${XDG_STATE_HOME:-$HOME/.local/state}/aibox/sidebar.
func (d Dirs) Records() string { return d.under("aibox", "sidebar") }

// LogFile is logs.file.
func (d Dirs) LogFile() string { return d.under("aibox", "logs", "sidebar.log") }

// Socket is the default socket of the aibox tmux server (TW-004).
func (d Dirs) Socket() string {
	if d.Home == "" {
		return ""
	}
	return filepath.Join(d.Home, ".tmux", "aibox.sock")
}

// under joins below the state directory; "" where there is none, so that no path is relative.
func (d Dirs) under(parts ...string) string {
	if d.State == "" {
		return ""
	}
	return filepath.Join(append([]string{d.State}, parts...)...)
}

// SessionFile is the name of the session record of a pane id.
func SessionFile(paneID string) string { return "session-" + strings.TrimPrefix(paneID, "%") + ".json" }

// AccountFile is the name of the account record of a harness.
func AccountFile(harness string) string { return "account-" + harness + ".json" }

// ReadRecord reads one record. nil means there is no file; an empty Record means a file that is not a valid record
// (too large, not JSON, not a regular file of the user), which the evaluation reports as invalid_record.
func ReadRecord(dir, name string) Record {
	path := filepath.Join(dir, name)
	seam.Trace("open", map[string]any{"path": path})
	fi, err := os.Lstat(path)
	if err != nil {
		return nil
	}
	if !fi.Mode().IsRegular() || !ownedByUser(fi) {
		return Record{}
	}
	f, err := os.Open(path)
	if err != nil {
		return nil
	}
	defer f.Close()
	data, err := io.ReadAll(io.LimitReader(f, RecordMaxBytes+1))
	if err != nil || len(data) > RecordMaxBytes {
		return Record{}
	}
	dec := json.NewDecoder(bytes.NewReader(data))
	dec.UseNumber()
	var r Record
	if dec.Decode(&r) != nil || r == nil {
		return Record{}
	}
	return r
}

func ownedByUser(fi os.FileInfo) bool {
	st, ok := fi.Sys().(*syscall.Stat_t)
	return !ok || int(st.Uid) == os.Getuid()
}

// WriteRecord writes a record into the records directory by a temporary file and a rename (SB-042).
func WriteRecord(dir, name string, rec any) error {
	data, err := json.Marshal(rec)
	if err != nil {
		return err
	}
	data = append(data, '\n')
	if len(data) > RecordMaxBytes {
		return errors.New("record too large")
	}
	if err := os.MkdirAll(dir, RecordDirMode); err != nil {
		return err
	}
	if fi, err := os.Lstat(dir); err != nil || !fi.IsDir() {
		return errors.New("the records directory is not a directory of its own (a link is refused)")
	}
	_ = os.Chmod(dir, RecordDirMode)
	tmp, err := os.CreateTemp(dir, "."+name+".tmp-")
	if err != nil {
		return err
	}
	tmpName := tmp.Name()
	fail := func(err error) error { tmp.Close(); os.Remove(tmpName); return err }
	if err := tmp.Chmod(RecordFileMode); err != nil {
		return fail(err)
	}
	if _, err := tmp.Write(data); err != nil {
		return fail(err)
	}
	if err := tmp.Sync(); err != nil {
		return fail(err)
	}
	if err := tmp.Close(); err != nil {
		os.Remove(tmpName)
		return err
	}
	if err := os.Rename(tmpName, filepath.Join(dir, name)); err != nil {
		os.Remove(tmpName)
		return err
	}
	return nil
}

var (
	sessionFileRe = regexp.MustCompile(`^session-([0-9]+)\.json$`)
	accountFileRe = regexp.MustCompile(`^account-([a-z]+)\.json$`)
	tempFileRe    = regexp.MustCompile(`^\.(session-[0-9]+\.json|account-[a-z]+\.json)\.tmp-[0-9]+$`)
)

// TempRetention is records.retention.temporaryFile: seconds.
const TempRetention = 3600

// Retention applies records.retention (SB-047): a session record whose pane is absent from the listing and that is
// older than 3600 seconds, and an account record older than 604800 seconds, are unlinked, one file each. It deletes
// no other file and never recurses. It returns the number of files deleted.
func Retention(dir string, present map[string]bool, now int64) int {
	if fi, err := os.Lstat(dir); err != nil || !fi.IsDir() {
		return 0 // a link is refused here as in WriteRecord: nothing is deleted in the directory it names (m7)
	}
	entries, err := os.ReadDir(dir)
	if err != nil {
		return 0
	}
	deleted := 0
	for _, e := range entries {
		name := e.Name()
		m := sessionFileRe.FindStringSubmatch(name)
		a := accountFileRe.FindStringSubmatch(name)
		if (m == nil && a == nil && !tempFileRe.MatchString(name)) || !e.Type().IsRegular() {
			continue
		}
		fi, err := e.Info()
		if err != nil || !ownedByUser(fi) {
			continue
		}
		if m == nil && a == nil { // a temporary file that a killed ingest left behind: by its modification time
			if now-fi.ModTime().Unix() > TempRetention && os.Remove(filepath.Join(dir, name)) == nil {
				deleted++
			}
			continue
		}
		age := recordAge(filepath.Join(dir, name), fi, now)
		switch {
		case m != nil && !present["%"+m[1]] && age > SessionRetention:
		case a != nil && age > AccountRetention:
		default:
			continue
		}
		if os.Remove(filepath.Join(dir, name)) == nil {
			deleted++
		}
	}
	return deleted
}

// recordAge is the age of a record by its observedAt, or by the modification time where it cannot be read.
func recordAge(path string, fi os.FileInfo, now int64) int64 {
	if fi.Size() <= RecordMaxBytes {
		if data, err := os.ReadFile(path); err == nil {
			var r struct {
				ObservedAt string `json:"observedAt"`
			}
			if json.Unmarshal(data, &r) == nil {
				if ts, ok := ParseTS(r.ObservedAt); ok {
					return now - ts
				}
			}
		}
	}
	return now - fi.ModTime().Unix()
}

// PaneNumber returns the digits of a pane id.
func PaneNumber(paneID string) int {
	n, _ := strconv.Atoi(strings.TrimPrefix(paneID, "%"))
	return n
}
