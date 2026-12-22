package migrate

import (
	"encoding/json"
	"os"
	"path/filepath"
	"sort"
	"testing"
)

type fixtureCase struct {
	Expect struct {
		Codes []string `json:"codes"`
	} `json:"expect"`
	ExpectCodes []string          `json:"-"`
	Files       map[string]string `json:"files"`
	Decisions   json.RawMessage   `json:"decisions"`
	Facts       struct {
		UID        *int              `json:"uid"`
		Kinds      map[string]string `json:"kinds"`
		Owners     map[string]int    `json:"owners"`
		Sizes      map[string]int64  `json:"sizes"`
		Unreadable []string          `json:"unreadable"`
		NonUTF8    []string          `json:"nonUtf8"`
		ExtraFiles map[string]int    `json:"extraFiles"`
		Modes      map[string]string `json:"modes"`
	} `json:"facts"`
}

type modelPlan struct {
	Error    string            `json:"error"`
	PlanID   string            `json:"planId"`
	Digest   string            `json:"digest"`
	Outputs  map[string]string `json:"outputs"`
	Private  map[string]string `json:"private"`
	Codes    []string          `json:"codes"`
	Findings int               `json:"findings"`
}

func loadFixtures(t testing.TB) (map[string]fixtureCase, map[string]modelPlan) {
	t.Helper()
	var cases map[string]fixtureCase
	var plans map[string]modelPlan
	defer func() {
		for k, c := range cases {
			c.ExpectCodes = c.Expect.Codes
			cases[k] = c
		}
	}()
	for name, v := range map[string]any{"projects.json": &cases, "model-plans.json": &plans} {
		b, err := os.ReadFile(filepath.Join("testdata", name))
		if err != nil {
			t.Fatal(err)
		}
		if err := json.Unmarshal(b, v); err != nil {
			t.Fatal(err)
		}
	}
	return cases, plans
}

// materialize writes the project of a case with fixed modes, as the checker does (a checkout's modes depend on the umask).
func materialize(t testing.TB, dir string, c fixtureCase) string {
	t.Helper()
	root := filepath.Join(dir, "project")
	if err := os.MkdirAll(root, 0o755); err != nil {
		t.Fatal(err)
	}
	for rel, text := range c.Files {
		p := filepath.Join(root, rel)
		if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(p, []byte(text), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	for _, rel := range c.Facts.NonUTF8 {
		f, err := os.OpenFile(filepath.Join(root, rel), os.O_APPEND|os.O_WRONLY, 0)
		if err != nil {
			t.Fatal(err)
		}
		f.Write([]byte("caf\xe9\n"))
		f.Close()
	}
	for rel, n := range c.Facts.ExtraFiles {
		d := filepath.Join(root, rel)
		os.MkdirAll(d, 0o755)
		for i := 0; i < n; i++ {
			os.WriteFile(filepath.Join(d, "f"+pad5(i)+".txt"), []byte("x\n"), 0o644)
		}
	}
	for rel, mode := range c.Facts.Modes {
		var m uint32
		for _, ch := range mode {
			m = m*8 + uint32(ch-'0')
		}
		os.Chmod(filepath.Join(root, rel), os.FileMode(m))
	}
	return root
}

func pad5(i int) string {
	s := "00000" + itoa(i)
	return s[len(s)-5:]
}

func itoa(i int) string {
	b, _ := json.Marshal(i)
	return string(b)
}

func factsOf(c fixtureCase) Facts {
	f := Facts{Owners: c.Facts.Owners, Sizes: c.Facts.Sizes, Unreadable: c.Facts.Unreadable, Kinds: map[string]Kind{}}
	for k, v := range c.Facts.Kinds {
		f.Kinds[k] = Kind(v)
	}
	if c.Facts.UID != nil {
		f.UID, f.HasUID = *c.Facts.UID, true
	}
	return f
}

func planOf(t testing.TB, root string, c fixtureCase) (*Plan, *PlanError) {
	t.Helper()
	fsys, err := OpenSource(root)
	if err != nil {
		t.Fatal(err)
	}
	in := PlanInput{FS: WithFacts(fsys, factsOf(c)), DisplayRoot: "/ROOT"}
	if len(c.Decisions) > 0 && string(c.Decisions) != "null" {
		s := string(c.Decisions)
		in.Decisions = &s
	}
	return ComputePlan(in)
}

// TestPlanMatchesTheReferenceModel runs every case that the frozen case file generates and compares the plan digest,
// the plan identifier, the content of every output and the finding codes with what the reference model computes.
func TestPlanMatchesTheReferenceModel(t *testing.T) {
	cases, plans := loadFixtures(t)
	ids := make([]string, 0, len(cases))
	for id := range cases {
		ids = append(ids, id)
	}
	sort.Strings(ids)
	for _, id := range ids {
		id := id
		t.Run(id, func(t *testing.T) {
			want := plans[id]
			root := materialize(t, t.TempDir(), cases[id])
			pl, perr := planOf(t, root, cases[id])
			if want.Error != "" {
				if perr == nil || perr.Code != want.Error {
					t.Fatalf("want error %s, got %+v", want.Error, perr)
				}
				return
			}
			if perr != nil {
				t.Fatalf("unexpected error %+v", perr)
			}
			for p, h := range want.Outputs {
				if got := ShaString(pl.Texts[p]); got != h {
					t.Errorf("output %s: %s, want %s", p, got, h)
				}
			}
			if len(pl.Texts) != len(want.Outputs) {
				t.Errorf("outputs: %d, want %d", len(pl.Texts), len(want.Outputs))
			}
			for p, h := range want.Private {
				if got := ShaString(pl.Private[p]); got != h {
					t.Errorf("private %s: %s, want %s", p, got, h)
				}
			}
			codes := map[string]bool{}
			for _, f := range pl.Findings {
				codes[f.Code] = true
			}
			var got []string
			for c := range codes {
				got = append(got, c)
			}
			sort.Strings(got)
			if Canon(strs(got)) != Canon(strs(want.Codes)) {
				t.Errorf("finding codes %v, want %v", got, want.Codes)
			}
			if pl.Digest != want.Digest || pl.PlanID != want.PlanID {
				t.Errorf("digest %s %s, want %s %s", pl.PlanID, pl.Digest, want.PlanID, want.Digest)
			}
		})
	}
}
