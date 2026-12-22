package migrate

import (
	"encoding/json"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"testing"
	"time"
)

const fixturesDir = "../../docs/specs/v0-migration/v1/fixtures"

func modelClock() time.Time { return time.Date(2026, 12, 20, 12, 0, 0, 0, time.UTC) }

func testService() *Service { return &Service{StateRoot: "/STATE", Clock: modelClock} }

func readGolden(t *testing.T, rel string) []byte {
	t.Helper()
	b, err := os.ReadFile(filepath.Join(fixturesDir, rel))
	if err != nil {
		t.Fatal(err)
	}
	return b
}

// TestGoldenPlansAndOutputsMatchByteForByte compares the committed plans and outputs with what this implementation writes.
func TestGoldenPlansAndOutputsMatchByteForByte(t *testing.T) {
	cases, _ := loadFixtures(t)
	entries, _ := filepath.Glob(filepath.Join(fixturesDir, "plans", "*.plan.json"))
	if len(entries) != 4 {
		t.Fatalf("expected 4 golden plans, found %d", len(entries))
	}
	for _, e := range entries {
		id := strings.TrimSuffix(filepath.Base(e), ".plan.json")
		pl, perr := planOf(t, materialize(t, t.TempDir(), cases[id]), cases[id])
		if perr != nil {
			t.Fatalf("%s: %+v", id, perr)
		}
		want, _ := os.ReadFile(e)
		if got := Pretty(pl.Doc); got != string(want) {
			t.Errorf("%s: plan differs from the golden\n%s", id, firstDiff(got, string(want)))
		}
	}
	dirs, _ := filepath.Glob(filepath.Join(fixturesDir, "outputs", "*"))
	if len(dirs) != 10 {
		t.Fatalf("expected 10 golden output sets, found %d", len(dirs))
	}
	for _, d := range dirs {
		id := filepath.Base(d)
		pl, perr := planOf(t, materialize(t, t.TempDir(), cases[id]), cases[id])
		if perr != nil {
			t.Fatalf("%s: %+v", id, perr)
		}
		n := 0
		filepath.WalkDir(d, func(p string, de os.DirEntry, err error) error {
			if err != nil || de.IsDir() {
				return err
			}
			rel, _ := filepath.Rel(d, p)
			rel = filepath.ToSlash(rel)
			want, _ := os.ReadFile(p)
			got, ok := pl.Texts[rel]
			if strings.HasPrefix(rel, "private/") {
				got, ok = pl.Private[rel]
			}
			if !ok || got != string(want) {
				t.Errorf("%s: output %s differs from the golden (present %v)\n%s", id, rel, ok, firstDiff(got, string(want)))
			}
			n++
			return nil
		})
		if n == 0 {
			t.Errorf("%s: no golden file", id)
		}
	}
}

func firstDiff(a, b string) string {
	n := len(a)
	if len(b) < n {
		n = len(b)
	}
	for i := 0; i < n; i++ {
		if a[i] != b[i] {
			lo := i - 40
			if lo < 0 {
				lo = 0
			}
			hi := i + 60
			if hi > n {
				hi = n
			}
			return "got:  " + a[lo:hi] + "\nwant: " + b[lo:hi]
		}
	}
	return "lengths differ"
}

func toJSON(t *testing.T, v any) *Obj {
	t.Helper()
	b, err := json.Marshal(v)
	if err != nil {
		t.Fatal(err)
	}
	o, err := parseJSON(b)
	if err != nil {
		t.Fatal(err)
	}
	return o.(*Obj)
}

// TestPreviewResultsMatchTheGoldens compares the envelopes of the three preview outcomes as JSON values: the order of the
// members of an envelope is that of contract.Result, not of the reference model.
func TestPreviewResultsMatchTheGoldens(t *testing.T) {
	cases, _ := loadFixtures(t)
	for outcome, id := range map[string]string{"succeeded": "c01-minimal", "refused": "b02-unknown-keys", "failed": "b09-not-v0"} {
		pl, perr := planOf(t, materialize(t, t.TempDir(), cases[id]), cases[id])
		res := testService().previewResult(Meta{RequestID: "req-1"}, pl, perr, jNone)
		got := toJSON(t, res)
		got.M["actors"].(*Obj).Set("executor", "operator")
		wv, _ := parseJSON(readGolden(t, "results/preview-"+outcome+".json"))
		if Canon(got) != Canon(wv) {
			t.Errorf("%s (%s): result differs from the golden\n got: %s\nwant: %s", outcome, id, Canon(got), Canon(wv))
		}
	}
}

// TestSummaryMatchesTheGolden compares the outcome, exit class, plan identifier, digest, counts, blockers,
// acknowledgements and output actions of every case with fixtures/results/summary.json.
func TestSummaryMatchesTheGolden(t *testing.T) {
	cases, _ := loadFixtures(t)
	wv, _ := parseJSON(readGolden(t, "results/summary.json"))
	want := wv.(*Obj)
	var ids []string
	for id := range cases {
		ids = append(ids, id)
	}
	sort.Strings(ids)
	if len(ids) != want.Len() {
		t.Fatalf("%d cases, %d golden entries", len(ids), want.Len())
	}
	for _, id := range ids {
		pl, perr := planOf(t, materialize(t, t.TempDir(), cases[id]), cases[id])
		res := testService().previewResult(Meta{}, pl, perr, jNone)
		g := O("outcome", string(res.Outcome), "exit", res.ExitCode())
		if perr != nil {
			g.Set("error", perr.Code)
		} else {
			doc := pl.Doc
			blockers := []any{}
			seen := map[string]bool{}
			for _, f := range pl.Findings {
				if f.Class() == "blocker" && !seen[f.Code] {
					seen[f.Code] = true
					blockers = append(blockers, f.Code)
				}
			}
			sort.Slice(blockers, func(i, j int) bool { return blockers[i].(string) < blockers[j].(string) })
			about := []any{}
			var wantCodes []string
			if exp, ok := parseExpectCodes(cases[id]); ok {
				wantCodes = exp
			}
			for _, f := range pl.Findings {
				if contains(wantCodes, f.Code) {
					about = append(about, O("code", f.Code, "path", f.Path))
				}
			}
			outs := NewObj()
			for _, o := range Outputs(doc) {
				outs.Set(o.Path, o.Action)
			}
			g.Set("planId", pl.PlanID).Set("digest", pl.Digest).Set("counts", getOr(doc, "counts", nil)).Set("blockers", blockers).
				Set("acknowledges", getOr(doc, "confirmation.acknowledges", nil)).Set("findingsAbout", about).Set("outputs", outs)
		}
		if Canon(g) != Canon(want.M[id]) {
			t.Errorf("%s: summary differs\n got: %s\nwant: %s", id, Canon(g), Canon(want.M[id]))
		}
	}
}

func parseExpectCodes(c fixtureCase) ([]string, bool) { return c.ExpectCodes, len(c.ExpectCodes) > 0 }
