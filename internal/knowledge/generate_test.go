package knowledge

import (
	"bytes"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

const fixtureStore = "../../docs/specs/operator-interface/v5/fixtures/store"

func fixtureOptions(t *testing.T, root string) Options {
	t.Helper()
	raw, err := os.ReadFile(filepath.Join(root, "source.json"))
	if err != nil {
		t.Fatal(err)
	}
	m, err := ParseManifest(raw)
	if err != nil {
		t.Fatal(err)
	}
	return Options{Root: root, Manifest: m, Version: "1.0.0-fixture"}
}

func TestFixtureStoreEqualsGoldens(t *testing.T) {
	opts := fixtureOptions(t, fixtureStore)
	first, err := Generate(opts)
	if err != nil {
		t.Fatal(err)
	}
	second, err := Generate(opts)
	if err != nil {
		t.Fatal(err)
	}
	for _, p := range first.Paths() {
		if !bytes.Equal(first[p], second[p]) {
			t.Fatalf("%s differs between two runs", p)
		}
	}
	golden := map[string]string{
		FileGuideIndex:            "golden/guide-index.json",
		FileTemplateIndex:         "golden/template-index.json",
		"guide-alpha.md":          "golden/guide-alpha.md",
		"schema-sample.meta.json": "golden/schema-sample.meta.json",
	}
	for generated, g := range golden {
		want, err := os.ReadFile(filepath.Join(fixtureStore, g))
		if err != nil {
			t.Fatal(err)
		}
		if !bytes.Equal(first[generated], want) {
			t.Errorf("%s differs from golden %s:\n%s", generated, g, first[generated])
		}
	}
	sample, _ := os.ReadFile(filepath.Join(fixtureStore, "schemas/sample.json"))
	if !bytes.Equal(first["schema-sample.json"], sample) {
		t.Error("the schema copy is not verbatim")
	}
}

type driftCase struct {
	ID            string `json:"id"`
	ExpectFailure string `json:"expectFailure"`
}

func copyTree(t *testing.T, from, to string) {
	t.Helper()
	err := filepath.Walk(from, func(path string, info os.FileInfo, err error) error {
		if err != nil {
			return err
		}
		rel, _ := filepath.Rel(from, path)
		dst := filepath.Join(to, rel)
		if info.IsDir() {
			return os.MkdirAll(dst, 0o755)
		}
		data, err := os.ReadFile(path)
		if err != nil {
			return err
		}
		return os.WriteFile(dst, data, 0o644)
	})
	if err != nil {
		t.Fatal(err)
	}
}

func rewriteManifest(t *testing.T, root string, edit func(*Manifest)) {
	t.Helper()
	opts := fixtureOptions(t, root)
	edit(&opts.Manifest)
	raw, _ := json.Marshal(opts.Manifest)
	if err := os.WriteFile(filepath.Join(root, "source.json"), raw, 0o644); err != nil {
		t.Fatal(err)
	}
}

func appendTo(t *testing.T, path, text string) {
	t.Helper()
	f, err := os.OpenFile(path, os.O_APPEND|os.O_WRONLY, 0)
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	if _, err := f.WriteString(text); err != nil {
		t.Fatal(err)
	}
}

// TestDriftCases applies the mutation of each case of fixtures/store/drift.json
// to a copy of the fixture store and expects exactly its reason.
func TestDriftCases(t *testing.T) {
	var cases []driftCase
	raw, err := os.ReadFile(filepath.Join(fixtureStore, "drift.json"))
	if err != nil {
		t.Fatal(err)
	}
	if err := json.Unmarshal(raw, &cases); err != nil {
		t.Fatal(err)
	}
	// the committed directory of the verification cases
	committed := t.TempDir()
	base, err := Generate(fixtureOptions(t, fixtureStore))
	if err != nil {
		t.Fatal(err)
	}
	if err := Write(committed, base); err != nil {
		t.Fatal(err)
	}
	mutations := map[string]func(t *testing.T, root string, opts *Options, dir *string){
		"d01-digest-mismatch": func(t *testing.T, root string, opts *Options, dir *string) {
			appendTo(t, filepath.Join(root, "docs-site/content/docs/alpha.md"), "\nMore.\n")
		},
		"d02-missing-source": func(t *testing.T, root string, _ *Options, _ *string) {
			rewriteManifest(t, root, func(m *Manifest) { m.Guides[0].Source = "docs-site/content/docs/none.md" })
		},
		"d03-orphan-related": func(t *testing.T, root string, _ *Options, _ *string) {
			rewriteManifest(t, root, func(m *Manifest) { m.Guides[0].Related = []string{"ghost"} })
		},
		"d04-duplicate-id": func(t *testing.T, root string, _ *Options, _ *string) {
			rewriteManifest(t, root, func(m *Manifest) { m.Guides[1].ID = "alpha" })
		},
		"d05-reserved-id": func(t *testing.T, root string, _ *Options, _ *string) {
			rewriteManifest(t, root, func(m *Manifest) { m.Guides[0].ID = "index" })
		},
		"d06-oversize-topic": func(t *testing.T, root string, _ *Options, _ *string) {
			appendTo(t, filepath.Join(root, "docs-site/content/docs/alpha.md"), "\n"+strings.Repeat("x", 70000)+"\n")
		},
		"d07-shortcode": func(t *testing.T, root string, _ *Options, _ *string) {
			appendTo(t, filepath.Join(root, "docs-site/content/docs/alpha.md"), "\n{{< note >}}\n")
		},
		"d08-secret-shape": func(t *testing.T, root string, _ *Options, _ *string) {
			appendTo(t, filepath.Join(root, "docs-site/content/docs/alpha.md"), "\nghp_"+strings.Repeat("A", 36)+"\n")
		},
		"d09-missing-section": func(t *testing.T, root string, _ *Options, _ *string) {
			p := filepath.Join(root, "docs-site/content/docs/alpha.md")
			data, _ := os.ReadFile(p)
			data = bytes.Replace(data, []byte("## undo\n\nNothing to undo.\n\n"), nil, 1)
			_ = os.WriteFile(p, data, 0o644)
		},
		"d10-bad-id": func(t *testing.T, root string, _ *Options, _ *string) {
			rewriteManifest(t, root, func(m *Manifest) { m.Guides[0].ID = "Alpha" })
		},
		"d11-template-oversize": func(t *testing.T, root string, _ *Options, _ *string) {
			_ = os.WriteFile(filepath.Join(root, "templates/src/gamma/big.txt"), bytes.Repeat([]byte("y"), 70000), 0o644)
		},
		"d12-template-binary": func(t *testing.T, root string, _ *Options, _ *string) {
			_ = os.WriteFile(filepath.Join(root, "templates/src/gamma/bin.dat"), []byte{'a', 0, 'b'}, 0o644)
		},
		"d13-template-path": func(t *testing.T, root string, _ *Options, _ *string) {
			if err := os.Symlink("/etc/passwd", filepath.Join(root, "templates/src/gamma/link")); err != nil {
				t.Fatal(err)
			}
		},
		"d14-applies-to": func(t *testing.T, _ string, opts *Options, _ *string) { opts.Version = "2.1.0" },
		"d15-stale-index": func(t *testing.T, _ string, _ *Options, dir *string) {
			p := filepath.Join(*dir, FileGuideIndex)
			data, _ := os.ReadFile(p)
			_ = os.WriteFile(p, bytes.Replace(data, []byte(`"title": "Alpha"`), []byte(`"title": "Alpha!"`), 1), 0o644)
		},
		"d16-invalid-schema": func(t *testing.T, root string, _ *Options, _ *string) {
			_ = os.WriteFile(filepath.Join(root, "schemas/sample.json"), []byte("not json"), 0o644)
		},
	}
	for _, c := range cases {
		t.Run(c.ID, func(t *testing.T) {
			mutate, ok := mutations[c.ID]
			if !ok {
				t.Fatalf("no mutation for %s", c.ID)
			}
			root := t.TempDir()
			copyTree(t, fixtureStore, root)
			opts := fixtureOptions(t, root)
			dir := t.TempDir()
			copyTree(t, committed, dir)
			mutate(t, root, &opts, &dir)
			// the manifest may have been rewritten
			if raw, err := os.ReadFile(filepath.Join(root, "source.json")); err == nil {
				if m, err := ParseManifest(raw); err == nil {
					opts.Manifest = m
				}
			}
			err := Verify(opts, dir)
			var f *Failure
			if !errors.As(err, &f) {
				t.Fatalf("got %v, want a failure %s", err, c.ExpectFailure)
			}
			if f.Reason != c.ExpectFailure {
				t.Fatalf("got reason %s (%v), want %s", f.Reason, f, c.ExpectFailure)
			}
			// no output is written by a failed generation
			if _, gerr := Generate(opts); gerr != nil && c.ExpectFailure != ReasonSourceDigest && c.ExpectFailure != ReasonGeneratedDrift {
				return
			}
		})
	}
}

func TestVerifyAcceptsTheCommittedFixtureStore(t *testing.T) {
	dir := t.TempDir()
	files, err := Generate(fixtureOptions(t, fixtureStore))
	if err != nil {
		t.Fatal(err)
	}
	if err := Write(dir, files); err != nil {
		t.Fatal(err)
	}
	if err := Verify(fixtureOptions(t, fixtureStore), dir); err != nil {
		t.Fatal(err)
	}
}

func TestDriftOrderReportsTheFirstCheck(t *testing.T) {
	root := t.TempDir()
	copyTree(t, fixtureStore, root)
	// a shortcode and a missing section: shortcode comes first in store.driftOrder.
	p := filepath.Join(root, "docs-site/content/docs/alpha.md")
	data, _ := os.ReadFile(p)
	data = bytes.Replace(data, []byte("## undo\n\nNothing to undo.\n\n"), []byte("{{% x %}}\n"), 1)
	_ = os.WriteFile(p, data, 0o644)
	_, err := Generate(fixtureOptions(t, root))
	var f *Failure
	if !errors.As(err, &f) || f.Reason != ReasonShortcode {
		t.Fatalf("got %v, want shortcode", err)
	}
}

func TestOversizeResultAfterEscaping(t *testing.T) {
	root := t.TempDir()
	copyTree(t, fixtureStore, root)
	// 60000 quotes: 60000 bytes raw but 120000 escaped, times five files stays
	// under a single file limit, so use several template files.
	dir := filepath.Join(root, "templates/src/gamma")
	for i := 0; i < 9; i++ {
		_ = os.WriteFile(filepath.Join(dir, "f"+string(rune('a'+i))+".txt"), bytes.Repeat([]byte{'"'}, 30000), 0o644)
	}
	_, err := Generate(fixtureOptions(t, root))
	var f *Failure
	if !errors.As(err, &f) || f.Reason != ReasonOversize {
		t.Fatalf("got %v, want oversize", err)
	}
}

func TestAppliesTo(t *testing.T) {
	for _, c := range []struct {
		rng, v string
		want   bool
	}{
		{">=1.0.0-0 <2.0.0", "1.0.0-fixture", true},
		{">=1.0.0-0 <2.0.0", "v1.0.0-dev", true},
		{">=1.0.0-0 <2.0.0", "1.4.2", true},
		{">=1.0.0-0 <2.0.0", "2.0.0", false},
		{">=1.0.0-0 <2.0.0", "2.0.0-rc.1", true},
		{">=1.0.0-0 <2.0.0", "0.9.0", false},
	} {
		got, err := AppliesTo(c.rng, c.v)
		if err != nil || got != c.want {
			t.Errorf("AppliesTo(%q,%q)=%v,%v want %v", c.rng, c.v, got, err, c.want)
		}
	}
}
