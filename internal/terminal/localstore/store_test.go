package localstore

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"reflect"
	"sort"
	"strings"
	"testing"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/operation"
)

const fixtures = "../../../docs/specs/terminal-workspace/v3/fixtures/"

func openTemp(t *testing.T) *Store {
	t.Helper()
	dir := filepath.Join(t.TempDir(), "state", "aibox", DirName)
	s, err := Open(dir, true)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { s.Close() })
	return s
}

func TestOpenCreatesPrivateStoreAndAbsentIsDistinct(t *testing.T) {
	base := t.TempDir()
	dir := Dir(base, "")
	if want := filepath.Join(base, ".local", "state", "aibox", "local-operations"); dir != want {
		t.Fatalf("Dir = %s", dir)
	}
	if _, err := Open(dir, false); !errors.Is(err, ErrAbsent) {
		t.Fatalf("absent store: %v", err)
	}
	s, err := Open(dir, true)
	if err != nil {
		t.Fatal(err)
	}
	defer s.Close()
	for _, p := range []string{s.Dir, filepath.Join(s.Dir, TombstoneDir)} {
		info, err := os.Stat(p)
		if err != nil || info.Mode().Perm() != 0o700 {
			t.Fatalf("%s: %v %v", p, info, err)
		}
	}
	if Dir(base, "/x/state") != "/x/state/aibox/local-operations" {
		t.Fatal("XDG_STATE_HOME ignored")
	}
}

func TestOpenRefusesOpenModeAndSymlink(t *testing.T) {
	base := t.TempDir()
	dir := filepath.Join(base, "aibox", DirName)
	if err := os.MkdirAll(dir, 0o755); err != nil {
		t.Fatal(err)
	}
	if _, err := Open(dir, true); err == nil {
		t.Fatal("a store open to the group must be refused")
	}
	link := filepath.Join(base, "aibox2", DirName)
	if err := os.MkdirAll(filepath.Dir(link), 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(base, link); err != nil {
		t.Fatal(err)
	}
	if _, err := Open(link, true); err == nil {
		t.Fatal("a symbolic link store must be refused")
	}
}

func TestFixtureRecordsAreReadableByThePrimitive(t *testing.T) {
	s := openTemp(t)
	for _, name := range []string{"record-refresh-executing", "record-refresh-partial", "record-refresh-succeeded"} {
		data, err := os.ReadFile(fixtures + "store/" + name + ".json")
		if err != nil {
			t.Fatal(err)
		}
		var rec operation.OperationRecord
		if err := json.Unmarshal(data, &rec); err != nil {
			t.Fatal(err)
		}
		if err := rec.Validate(); err != nil {
			t.Fatalf("%s: %v", name, err)
		}
		if err := validateLocal(rec); err != nil {
			t.Fatalf("%s: %v", name, err)
		}
		if err := os.WriteFile(filepath.Join(s.Dir, rec.OperationID+".json"), data, 0o600); err != nil {
			t.Fatal(err)
		}
		if _, err := s.Records().Read(rec.OperationID); err != nil {
			t.Fatalf("%s: %v", name, err)
		}
	}
}

func TestInvalidFixturesAreRefused(t *testing.T) {
	entries, _ := filepath.Glob(fixtures + "store/invalid/record-*.json")
	if len(entries) == 0 {
		t.Fatal("no invalid fixtures")
	}
	for _, path := range entries {
		data, _ := os.ReadFile(path)
		var rec operation.OperationRecord
		dec := json.NewDecoder(strings.NewReader(string(data)))
		dec.DisallowUnknownFields()
		if err := dec.Decode(&rec); err != nil {
			continue
		}
		if rec.Validate() == nil && validateLocal(rec) == nil {
			t.Errorf("%s was accepted", filepath.Base(path))
		}
	}
}

func TestJournalSuccessPath(t *testing.T) {
	s := openTemp(t)
	clock := time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC)
	now := func() time.Time { clock = clock.Add(time.Second); return clock }
	fp, _ := Fingerprint(map[string]any{"scope": "tmux", "requestId": "a"})
	j, err := s.Open(Header{OperationID: "refresh-1", RequestFingerprint: fp, ProjectRoot: "/ROOT", ConfigPath: "/ROOT/.devcontainer/devcontainer.json", InputDigest: "sha256:" + strings.Repeat("0", 64)}, now)
	if err != nil {
		t.Fatal(err)
	}
	steps := []func() error{
		func() error { return j.Advance("authorized", StepAuthorized) },
		func() error { return j.Advance("executing", "") },
		func() error { return j.Confirm("file:aibox/generated/3f9a1c7e5b20", "render", StepStaged) },
		func() error { return j.Expect("file:aibox/generated/current", "select") },
		func() error { return j.Confirm("file:aibox/generated/current", "select", StepSelected) },
		func() error { return j.Confirm("tmux:reload", "reload", StepReloaded) },
	}
	for i, step := range steps {
		if err := step(); err != nil {
			t.Fatalf("step %d: %v", i, err)
		}
	}
	result := contract.NewResult(contract.RefreshWorkspace, "refresh-1", "cli")
	result.Actors.Executor = "aibox"
	result.Outcome = contract.Succeeded
	result.Target = &contract.Target{Scope: "local", WorkspaceRoot: "/ROOT"}
	result.InputDigest = "sha256:" + strings.Repeat("0", 64)
	result.Data = map[string]any{}
	if err := j.Finish(result, false); err != nil {
		t.Fatal(err)
	}
	got, err := s.Records().Read("refresh-1")
	if err != nil {
		t.Fatal(err)
	}
	if got.State != "succeeded" || got.LastConfirmedStep != "reloaded" || len(got.CompletedEffects) != 3 || len(got.UnknownEffects) != 0 {
		t.Fatalf("record = %+v", got)
	}
	if got.Result == nil || !reflect.DeepEqual(got.Result.Evidence, []string{"operation-record:refresh-1"}) {
		t.Fatalf("result = %+v", got.Result)
	}
}

func TestJournalRefusesUnknownStepAndEffect(t *testing.T) {
	s := openTemp(t)
	j, err := s.Open(Header{OperationID: "x1", RequestFingerprint: "sha256:" + strings.Repeat("a", 64), ProjectRoot: "/ROOT", ConfigPath: "/ROOT/c.json", InputDigest: "sha256:" + strings.Repeat("0", 64)}, nil)
	if err != nil {
		t.Fatal(err)
	}
	var save *SaveError
	if err := j.Advance("authorized", "bogus"); !errors.As(err, &save) {
		t.Fatalf("unknown step: %v", err)
	}
}

func TestLocksAreExclusivePerProjectAndNamed(t *testing.T) {
	s := openTemp(t)
	a, err := s.AcquireRefresh(context.Background(), "/ROOT", "/ROOT/c.json", 0)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := s.TryRefresh("/ROOT", "/ROOT/c.json"); !errors.Is(err, ErrBusy) {
		t.Fatalf("second holder: %v", err)
	}
	start := time.Now()
	if _, err := s.AcquireRefresh(context.Background(), "/ROOT", "/ROOT/c.json", 100*time.Millisecond); !errors.Is(err, ErrBusy) || time.Since(start) < 90*time.Millisecond {
		t.Fatalf("waiting holder: %v", err)
	}
	other, err := s.TryRefresh("/OTHER", "/OTHER/c.json")
	if err != nil {
		t.Fatalf("another project: %v", err)
	}
	other.Release()
	a.Release()
	b, err := s.TryRefresh("/ROOT", "/ROOT/c.json")
	if err != nil {
		t.Fatal(err)
	}
	b.Release()
	if _, err := os.Stat(filepath.Join(s.Dir, RefreshLockName("/ROOT", "/ROOT/c.json"))); err != nil {
		t.Fatal(err)
	}
	if !strings.HasPrefix(RefreshLockName("/ROOT", "/ROOT/c.json"), ".refresh-") {
		t.Fatal("lock name")
	}
}

type retentionCase struct {
	ID    string `json:"id"`
	Files []struct {
		Name    string `json:"name"`
		Kind    string `json:"kind"`
		State   string `json:"state"`
		AgeDays int    `json:"ageDays"`
	} `json:"files"`
	ExpectedDeleted    []string `json:"expectedDeleted"`
	ExpectedTombstones []string `json:"expectedTombstones"`
	Remaining          []string `json:"remaining"`
}

func TestRetentionEqualsTheGolden(t *testing.T) {
	data, err := os.ReadFile(fixtures + "store/retention-case.json")
	if err != nil {
		t.Fatal(err)
	}
	var doc struct {
		Cap   int             `json:"cap"`
		Cases []retentionCase `json:"cases"`
	}
	if err := json.Unmarshal(data, &doc); err != nil {
		t.Fatal(err)
	}
	if doc.Cap != MaxDeletions {
		t.Fatalf("cap %d", doc.Cap)
	}
	now := time.Date(2026, 6, 1, 12, 0, 0, 0, time.UTC)
	for _, c := range doc.Cases {
		t.Run(c.ID, func(t *testing.T) {
			s := openTemp(t)
			for _, f := range c.Files {
				stamp := now.Add(-time.Duration(f.AgeDays) * 24 * time.Hour).Format(time.RFC3339Nano)
				id := strings.TrimSuffix(f.Name, ".json")
				var body any
				path := filepath.Join(s.Dir, f.Name)
				switch f.Kind {
				case "record":
					step := "validated"
					if f.State == "executing" {
						step = "staged"
					}
					body = operation.OperationRecord{SchemaVersion: operation.OperationRecordSchemaVersion, OperationID: id,
						RequestFingerprint: "sha256:" + strings.Repeat("b", 64), Operation: contract.RefreshWorkspace, ProjectRoot: "/ROOT",
						ConfigPath: "/ROOT/c.json", InputDigest: "sha256:" + strings.Repeat("0", 64), CreatedAt: stamp, UpdatedAt: stamp,
						Executor: "aibox", State: f.State, LastConfirmedStep: step, Resources: []operation.Resource{},
						CompletedEffects: []contract.Effect{}, UnknownEffects: []contract.Effect{}}
				case "tombstone":
					path = filepath.Join(s.Dir, TombstoneDir, f.Name)
					body = Tombstone{SchemaVersion: TombstoneSchemaVersion, OperationID: id, RequestFingerprint: "sha256:" + strings.Repeat("c", 64), DeletedAt: stamp, OriginalUpdatedAt: stamp}
				default:
					body = nil
				}
				raw := []byte("stray")
				if body != nil {
					raw, _ = json.Marshal(body)
				}
				if err := os.WriteFile(path, raw, 0o600); err != nil {
					t.Fatal(err)
				}
			}
			report, err := s.Retain(now)
			if err != nil {
				t.Fatal(err)
			}
			if !reflect.DeepEqual(report.Deleted, c.ExpectedDeleted) {
				t.Errorf("deleted\n got %v\nwant %v", report.Deleted, c.ExpectedDeleted)
			}
			if !reflect.DeepEqual(report.Tombstones, c.ExpectedTombstones) {
				t.Errorf("tombstones\n got %v\nwant %v", report.Tombstones, c.ExpectedTombstones)
			}
			var remaining []string
			filepath.WalkDir(s.Dir, func(p string, d os.DirEntry, err error) error {
				rel, _ := filepath.Rel(s.Dir, p)
				if err == nil && !d.IsDir() && !strings.HasPrefix(d.Name(), ".") {
					remaining = append(remaining, rel)
				}
				return nil
			})
			sort.Strings(remaining)
			want := append([]string{}, c.Remaining...)
			sort.Strings(want)
			if !reflect.DeepEqual(remaining, want) {
				t.Errorf("remaining\n got %v\nwant %v", remaining, want)
			}
		})
	}
}

func TestTombstoneKeepsTheFingerprintAndIsReadable(t *testing.T) {
	s := openTemp(t)
	tomb := Tombstone{SchemaVersion: TombstoneSchemaVersion, OperationID: "old-1", RequestFingerprint: "sha256:" + strings.Repeat("a", 64),
		DeletedAt: "2026-01-31T00:00:00Z", OriginalUpdatedAt: "2026-01-01T00:00:00Z"}
	if err := s.writeTombstone(tomb); err != nil {
		t.Fatal(err)
	}
	got, ok := s.ReadTombstone("old-1")
	if !ok || got != tomb {
		t.Fatalf("got %+v %v", got, ok)
	}
	if _, ok := s.ReadTombstone("../x"); ok {
		t.Fatal("path component accepted")
	}
}
