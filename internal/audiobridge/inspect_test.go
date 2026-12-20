package audiobridge

import (
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"runtime"
	"strings"
	"testing"
)

func specDir(t *testing.T) string {
	t.Helper()
	_, file, _, _ := runtime.Caller(0)
	return filepath.Join(filepath.Dir(file), "..", "..", "docs", "specs", "audio-bridge", "v1")
}

// canonical decodes JSON so that goldens compare as values (key order is not
// part of the contract).
func canonical(t *testing.T, data []byte) any {
	t.Helper()
	var value any
	if err := json.Unmarshal(data, &value); err != nil {
		t.Fatal(err)
	}
	return value
}

// AU-031: the entry equals the member `entry` of each golden of fixtures/declarations.
func TestDeclarationGoldens(t *testing.T) {
	declarations, err := filepath.Glob(filepath.Join(specDir(t), "fixtures", "declarations", "*.devcontainer.json"))
	if err != nil || len(declarations) < 14 {
		t.Fatalf("fixtures: %v %d", err, len(declarations))
	}
	for _, path := range declarations {
		name := strings.TrimSuffix(filepath.Base(path), ".devcontainer.json")
		t.Run(name, func(t *testing.T) {
			text, err := os.ReadFile(path)
			if err != nil {
				t.Fatal(err)
			}
			golden, err := os.ReadFile(strings.TrimSuffix(path, ".devcontainer.json") + ".expected.json")
			if err != nil {
				t.Fatal(err)
			}
			entry, err := FromDeclaration(text)
			if err != nil {
				t.Fatal(err)
			}
			got, _ := json.Marshal(map[string]any{"entry": entry})
			if !reflect.DeepEqual(canonical(t, got), canonical(t, golden)) {
				t.Fatalf("entry differs from the golden:\n got %s\nwant %s", got, golden)
			}
		})
	}
}

func TestParseServerForms(t *testing.T) {
	cases := map[string]string{
		"tcp:host.docker.internal:4714": "tcp", "tcp4:10.0.0.1": "tcp", "tcp6:[::1]:4714": "tcp",
		"unix:/run/user/1000/pulse/native": "socket", "{abc}unix:/x": "unrecognized",
		"tcp:host:0": "unrecognized", "tcp:host:65536": "unrecognized", "unix:relative": "unrecognized",
		"tcp:a b": "unrecognized", "": "unrecognized", "tcp:host,other": "unrecognized",
	}
	for value, route := range cases {
		v := value
		if got := ParseServer(&v).Route; got != route {
			t.Errorf("%q: route %s, want %s", value, got, route)
		}
	}
	if got := ParseServer(nil); got.Route != "none" {
		t.Errorf("nil: %v", got)
	}
	v := "tcp:example.org"
	if got := ParseServer(&v); got.Port != 4713 {
		t.Errorf("default port: %d", got.Port)
	}
}

// AU-033: the entry holds no environment value except PULSE_SERVER and no mount source.
func TestEntryHoldsNoSecretsOrMountSources(t *testing.T) {
	text := `{"features":{"ghcr.io/projectious-work/aibox-features/audio/voice:1":{"token":"opt-secret"}},
	 "containerEnv":{"PULSE_SERVER":"tcp:host.docker.internal:4714","API_KEY":"env-secret","AUDIODRIVER":"x"},
	 "mounts":["source=/home/me/private,target=/etc/asound.conf,type=bind"]}`
	entry, err := FromDeclaration([]byte(text))
	if err != nil || entry == nil {
		t.Fatal(err)
	}
	out, _ := json.Marshal(entry)
	for _, forbidden := range []string{"opt-secret", "env-secret", "/home/me/private"} {
		if strings.Contains(string(out), forbidden) {
			t.Errorf("entry leaks %q: %s", forbidden, out)
		}
	}
}

func TestAbsentWithoutSignals(t *testing.T) {
	for _, text := range []string{`{}`, `[]`, `{"features":{"ghcr.io/x/y:1":{}}}`, `{"containerEnv":{"FOO":"bar"}}`, `{"features":["x"]}`} {
		entry, err := FromDeclaration([]byte(text))
		if err != nil || entry != nil {
			t.Errorf("%s: %v %v", text, entry, err)
		}
	}
	if _, err := FromDeclaration([]byte(`{"features":`)); err == nil {
		t.Error("accepted malformed declaration")
	}
}

// AU-035: the package opens no process, connection or file.
func TestPackageStartsNothing(t *testing.T) {
	files, _ := filepath.Glob("*.go")
	for _, f := range files {
		if strings.HasSuffix(f, "_test.go") {
			continue
		}
		b, _ := os.ReadFile(f)
		for _, forbidden := range []string{`"os"`, `"os/exec"`, `"net"`, `"net/http"`, `"syscall"`} {
			if strings.Contains(string(b), forbidden) {
				t.Errorf("%s imports %s", f, forbidden)
			}
		}
	}
}
