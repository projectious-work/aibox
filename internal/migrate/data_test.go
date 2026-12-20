package migrate

import (
	"bytes"
	"os"
	"path/filepath"
	"testing"
)

// TestEmbeddedDataEqualsTheSources keeps the copies in data/ equal to the frozen specifications and the Template that
// they stand for; a frozen directory is never changed, so a difference means that a copy drifted.
func TestEmbeddedDataEqualsTheSources(t *testing.T) {
	pairs := map[string]string{
		"data/v0-mapping.json":           "../../docs/specs/v0-migration/v1/catalog/v0-mapping.json",
		"data/v0-derived.json":           "../../docs/specs/v0-migration/v1/catalog/v0-derived.json",
		"data/interfaces.json":           "../../docs/specs/v0-migration/v1/interfaces.json",
		"data/customization.schema.json": "../../docs/specs/workspace-customization/v1/schemas/customization.schema.json",
		"data/template-Dockerfile":       "../../templates/src/minimal/.devcontainer/Dockerfile",
		"data/template-install-tools.sh": "../../templates/src/minimal/.devcontainer/install-tools.sh",
		"data/template-gitignore":        "../../templates/src/minimal/.devcontainer/.gitignore",
		"data/asound.conf":               "../../docs/specs/audio-bridge/v1/fixtures/recipes/asound.conf",
	}
	for copyPath, src := range pairs {
		a, err1 := os.ReadFile(copyPath)
		b, err2 := os.ReadFile(src)
		if err1 != nil || err2 != nil {
			t.Fatalf("%s: %v %v", copyPath, err1, err2)
		}
		if !bytes.Equal(a, b) {
			t.Errorf("%s differs from %s", copyPath, filepath.Clean(src))
		}
	}
	fi, err := os.Stat("../../templates/src/minimal/.devcontainer/install-tools.sh")
	if err != nil || fi.Mode().Perm()&0o111 == 0 {
		t.Errorf("install-tools.sh of the Template is not executable; templateMode must change")
	}
}

func TestCanonicalJSON(t *testing.T) {
	v := O("b", 1, "a", "x\"\\\b\f\n\r\t\x01<>&\u2028é", "c", []any{nil, true, O("z", 1, "y", 2)})
	want := `{"a":"x\"\\\b\f\n\r\t\u0001<>&` + "\u2028" + `é","b":1,"c":[null,true,{"y":2,"z":1}]}`
	if got := Canon(v); got != want {
		t.Fatalf("got %s\nwant %s", got, want)
	}
}

func TestPickLine(t *testing.T) {
	enum := []string{"3.12", "3.13", "3.13.1", "3.14"}
	for _, c := range []struct {
		v        any
		new, old string
		mapped   bool
	}{
		{"3.13", "3.13.1", "", false},
		{"v3.13", "3.13.1", "v3.13", true},
		{"latest", "3.14", "latest", true},
		{"3.12.9", "3.12", "3.12.9", true},
		{"3.99", "3.14", "3.99", true},
		{"4.0", "3.14", "4.0", true},
	} {
		n, o, m := pickLine(c.v, enum, "3.14")
		if n != c.new || o != c.old || m != c.mapped {
			t.Errorf("%v: got %q %q %v, want %q %q %v", c.v, n, o, m, c.new, c.old, c.mapped)
		}
	}
}

func TestSecretPatterns(t *testing.T) {
	for _, v := range []string{"ghp_CANARYAIBOXTEAMTOKEN0004XXXX", "://user:pw@host", "password=abc", "--token abc"} {
		if !secretValue(v) {
			t.Errorf("%q should look like a credential", v)
		}
	}
	for _, v := range []string{"$TOKEN", "${TOKEN}", "token=$(cat /run/x)", "GIT_AUTHOR_NAME"} {
		if isSecret("X", v) && v != "GIT_AUTHOR_NAME" {
			t.Errorf("%q is no credential", v)
		}
	}
	if isSecret("GIT_AUTHOR_NAME", "someone") || !isSecret("DB_PASS", "x") || !isSecret("OPENAI_KEY", "x") {
		t.Error("name patterns")
	}
}

func TestJournalLineRoundTrip(t *testing.T) {
	rec := O("seq", 1, "event", "begin", "at", "2026-12-20T12:00:01Z", "planDigest", "sha256:x")
	line := journalLine(rec)
	if got := parseJournalLine(bytes.TrimSuffix(line, []byte("\n"))); got == nil || Canon(got) != Canon(rec) {
		t.Fatalf("round trip failed: %s", line)
	}
	if parseJournalLine(line[:len(line)/2]) != nil {
		t.Fatal("a torn line parsed")
	}
	bad := append([]byte(nil), line[:len(line)-3]...)
	bad = append(bad, 'x', '\n')
	if parseJournalLine(bytes.TrimSuffix(bad, []byte("\n"))) != nil {
		t.Fatal("a damaged line parsed")
	}
}
