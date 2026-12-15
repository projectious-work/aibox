package localstore

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"os"
	"path"
	"regexp"
	"sort"
	"strings"
	"time"
)

// TombstoneSchemaVersion is the schemaVersion of a tombstone.
const TombstoneSchemaVersion = "aibox.local-tombstone/v1"

// Retention bounds (TW-228).
const (
	TerminalDays  = 30
	TombstoneDays = 180
	MaxDeletions  = 100
)

var idFile = regexp.MustCompile(`^([A-Za-z0-9][A-Za-z0-9._:-]{0,127})\.json$`)
var digestPattern = regexp.MustCompile(`^sha256:[0-9a-f]{64}$`)

// Tombstone is the file local-operations/tombstones/<operationId>.json.
type Tombstone struct {
	SchemaVersion      string `json:"schemaVersion"`
	OperationID        string `json:"operationId"`
	RequestFingerprint string `json:"requestFingerprint"`
	DeletedAt          string `json:"deletedAt"`
	OriginalUpdatedAt  string `json:"originalUpdatedAt"`
}

func (t Tombstone) validate() error {
	if t.SchemaVersion != TombstoneSchemaVersion || !idFile.MatchString(t.OperationID+".json") || !digestPattern.MatchString(t.RequestFingerprint) {
		return errors.New("invalid tombstone")
	}
	for _, stamp := range []string{t.DeletedAt, t.OriginalUpdatedAt} {
		if _, err := time.Parse(time.RFC3339Nano, stamp); err != nil {
			return errors.New("invalid tombstone time")
		}
	}
	return nil
}

// ReadTombstone returns the tombstone of an operation ID; found is false
// where there is none (or it does not validate).
func (s *Store) ReadTombstone(id string) (Tombstone, bool) {
	if !idFile.MatchString(id + ".json") {
		return Tombstone{}, false
	}
	file, err := s.root.Open(path.Join(TombstoneDir, id+".json"))
	if err != nil {
		return Tombstone{}, false
	}
	defer file.Close()
	info, err := file.Stat()
	if err != nil || verifyPrivate(info, false) != nil {
		return Tombstone{}, false
	}
	data, err := io.ReadAll(io.LimitReader(file, 4097))
	if err != nil || len(data) > 4096 {
		return Tombstone{}, false
	}
	var tomb Tombstone
	decoder := json.NewDecoder(bytes.NewReader(data))
	decoder.DisallowUnknownFields()
	if decoder.Decode(&tomb) != nil || tomb.validate() != nil || tomb.OperationID != id {
		return Tombstone{}, false
	}
	return tomb, true
}

func (s *Store) writeTombstone(tomb Tombstone) error {
	data, err := json.Marshal(tomb)
	if err != nil {
		return err
	}
	temporary := path.Join(TombstoneDir, "."+tomb.OperationID+".tmp")
	file, err := s.root.OpenFile(temporary, os.O_WRONLY|os.O_CREATE|os.O_TRUNC, 0o600)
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
		_ = s.root.Remove(temporary)
		return err
	}
	if err := s.root.Rename(temporary, path.Join(TombstoneDir, tomb.OperationID+".json")); err != nil {
		_ = s.root.Remove(temporary)
		return err
	}
	directory, err := s.root.Open(TombstoneDir)
	if err != nil {
		return err
	}
	defer directory.Close()
	return directory.Sync()
}

// RetentionReport names what one retention pass did.
type RetentionReport struct {
	// Deleted are the names of the deleted files (records, then tombstones by
	// age order) as <operationId>.json.
	Deleted []string
	// Tombstones are the tombstones that were created.
	Tombstones []string
}

type candidate struct {
	name      string
	at        time.Time
	tombstone bool
	operation string
	fp        string
	updated   string
}

// Retain applies the retention (TW-228, TW-233) at the time now. The caller
// holds the refresh lock of its project and the store lock; Retain does not
// take them itself.
func (s *Store) Retain(now time.Time) (RetentionReport, error) {
	var report RetentionReport
	var eligible []candidate
	records, err := s.records.List()
	if err != nil {
		return report, err
	}
	for _, rec := range records {
		if !Terminal(rec.State) || rec.State == "partial" {
			continue
		}
		updated, err := time.Parse(time.RFC3339Nano, rec.UpdatedAt)
		if err != nil || now.Sub(updated) < TerminalDays*24*time.Hour {
			continue
		}
		eligible = append(eligible, candidate{name: rec.OperationID + ".json", at: updated, operation: rec.OperationID, fp: rec.RequestFingerprint, updated: rec.UpdatedAt})
	}
	tombstones, err := s.listTombstones()
	if err != nil {
		return report, err
	}
	for _, tomb := range tombstones {
		deleted, _ := time.Parse(time.RFC3339Nano, tomb.DeletedAt)
		if now.Sub(deleted) >= TombstoneDays*24*time.Hour {
			eligible = append(eligible, candidate{name: tomb.OperationID + ".json", at: deleted, tombstone: true, operation: tomb.OperationID})
		}
	}
	sort.SliceStable(eligible, func(i, j int) bool {
		if !eligible[i].at.Equal(eligible[j].at) {
			return eligible[i].at.Before(eligible[j].at)
		}
		return eligible[i].name < eligible[j].name
	})
	if len(eligible) > MaxDeletions {
		eligible = eligible[:MaxDeletions]
	}
	for _, c := range eligible {
		if c.tombstone {
			if err := s.root.Remove(path.Join(TombstoneDir, c.name)); err != nil && !errors.Is(err, os.ErrNotExist) {
				return report, err
			}
		} else {
			tomb := Tombstone{SchemaVersion: TombstoneSchemaVersion, OperationID: c.operation, RequestFingerprint: c.fp,
				DeletedAt: now.UTC().Format(time.RFC3339Nano), OriginalUpdatedAt: c.updated}
			if err := s.writeTombstone(tomb); err != nil {
				return report, err
			}
			report.Tombstones = append(report.Tombstones, c.name)
			if err := s.records.Delete(c.operation); err != nil {
				return report, err
			}
		}
		report.Deleted = append(report.Deleted, c.name)
	}
	sort.Strings(report.Deleted)
	sort.Strings(report.Tombstones)
	return report, nil
}

func (s *Store) listTombstones() ([]Tombstone, error) {
	directory, err := s.root.Open(TombstoneDir)
	if err != nil {
		if errors.Is(err, os.ErrNotExist) {
			return nil, nil
		}
		return nil, err
	}
	defer directory.Close()
	entries, err := directory.ReadDir(-1)
	if err != nil {
		return nil, err
	}
	var out []Tombstone
	for _, entry := range entries {
		match := idFile.FindStringSubmatch(entry.Name())
		if match == nil || entry.IsDir() || strings.HasPrefix(entry.Name(), ".") {
			continue
		}
		if tomb, ok := s.ReadTombstone(match[1]); ok {
			out = append(out, tomb)
		}
	}
	return out, nil
}
