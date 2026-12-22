package migrate

import (
	"bytes"
	"fmt"
	"hash/crc32"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
)

// The journal of a plan is append-only: one record per line, `<byte length> <crc32 hex> <json>`, fsync per record
// (MG-082). A torn last line is cut before the next append; a damaged line that valid lines follow is not repairable.

// journalLine frames one record.
func journalLine(rec *Obj) []byte {
	body := Canon(rec)
	return []byte(fmt.Sprintf("%d %08x %s\n", len(body), crc32.ChecksumIEEE([]byte(body)), body))
}

// parseJournalLine returns the record of one line (without its LF), or nil when the line is torn or damaged.
func parseJournalLine(line []byte) *Obj {
	parts := bytes.SplitN(line, []byte(" "), 3)
	if len(parts) != 3 {
		return nil
	}
	n, err := strconv.Atoi(string(parts[0]))
	if err != nil || n != len(parts[2]) || fmt.Sprintf("%08x", crc32.ChecksumIEEE(parts[2])) != string(parts[1]) {
		return nil
	}
	v, err := parseJSON(parts[2])
	if err != nil {
		return nil
	}
	o, _ := v.(*Obj)
	return o
}

// readJournal returns the valid prefix of the journal: its records, its length in bytes, and whether a valid line follows
// a damaged one (damaged). A missing file is an empty journal.
func readJournal(path string) (recs []*Obj, good int64, damaged bool, err error) {
	data, err := os.ReadFile(path)
	if os.IsNotExist(err) {
		return nil, 0, false, nil
	}
	if err != nil {
		return nil, 0, false, err
	}
	var lines [][]byte
	if bytes.HasSuffix(data, []byte("\n")) {
		lines = bytes.Split(data, []byte("\n"))
		lines = lines[:len(lines)-1]
	} else {
		lines = bytes.Split(data, []byte("\n"))
	}
	pos := 0
	for _, raw := range lines {
		end := pos + len(raw) + 1
		var rec *Obj
		if end <= len(data) {
			rec = parseJournalLine(raw)
		}
		if rec == nil {
			if end < len(data) {
				for _, x := range bytes.Split(data[end:], []byte("\n")) {
					if len(x) > 0 && parseJournalLine(x) != nil {
						damaged = true
						break
					}
				}
			}
			break
		}
		recs = append(recs, rec)
		good = int64(end)
		pos = end
	}
	return recs, good, damaged, nil
}

func event(r *Obj) string { return strOf(r, "event") }

// segmentOf is the records of the current run: since the last `begin` (a plan that was rolled back can be applied again).
func segmentOf(recs []*Obj) []*Obj {
	last := -1
	for i, r := range recs {
		if event(r) == "begin" {
			last = i
		}
	}
	if last < 0 {
		return nil
	}
	return recs[last:]
}

// State of a journal.
const (
	jNone        = "none"
	jInProgress  = "in_progress"
	jCommitted   = "committed"
	jRollingBack = "rolling_back"
	jRolledBack  = "rolled_back"
	jDamaged     = "damaged"
)

func journalStateOf(recs []*Obj, damaged bool) string {
	if damaged {
		return jDamaged
	}
	seg := segmentOf(recs)
	if len(seg) == 0 {
		return jNone
	}
	last := event(seg[len(seg)-1])
	switch {
	case last == "rollback_done":
		return jRolledBack
	case last == "committed":
		return jCommitted
	}
	for _, r := range seg {
		if strings.HasPrefix(event(r), "rollback_") {
			return jRollingBack
		}
	}
	return jInProgress
}

// migrationsDir is `<state>/aibox/migrations`.
func migrationsDir(stateRoot string) string { return filepath.Join(stateRoot, "aibox", "migrations") }

func planDir(stateRoot, planID string) string { return filepath.Join(migrationsDir(stateRoot), planID) }

// JournalState reports the state of the journal of one plan: none, in_progress, committed, rolling_back, rolled_back or damaged.
func JournalState(stateRoot, planID string) string {
	recs, _, damaged, err := readJournal(filepath.Join(planDir(stateRoot, planID), "journal.jsonl"))
	if err != nil {
		return jDamaged
	}
	return journalStateOf(recs, damaged)
}

// ReadManifest reads the recorded plan of a migration state directory.
func ReadManifest(stateRoot, planID string) (*Obj, error) {
	b, err := os.ReadFile(filepath.Join(planDir(stateRoot, planID), "manifest.json"))
	if err != nil {
		return nil, err
	}
	v, err := parseJSON(b)
	if err != nil {
		return nil, err
	}
	o, ok := v.(*Obj)
	if !ok {
		return nil, fmt.Errorf("manifest of %s is not an object", planID)
	}
	return o, nil
}

// OtherOpen lists the plans of the same canonical project root, other than planID, whose journal is in progress, being rolled
// back or damaged (MG-088). Only manifests that name the same root count; a journal without a manifest has changed nothing.
func OtherOpen(stateRoot, planID, root string) []string {
	entries, err := os.ReadDir(migrationsDir(stateRoot))
	if err != nil {
		return nil
	}
	var out []string
	for _, e := range entries {
		n := e.Name()
		if !e.IsDir() || !strings.HasPrefix(n, "mg-") || n == planID {
			continue
		}
		m, err := ReadManifest(stateRoot, n)
		if err != nil || docString(m, "source.root") != root {
			continue
		}
		switch JournalState(stateRoot, n) {
		case jInProgress, jRollingBack, jDamaged:
			out = append(out, n)
		}
	}
	sort.Strings(out)
	return out
}
