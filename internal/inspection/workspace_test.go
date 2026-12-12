package inspection

import (
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
)

// fixture creates only a native declaration; no container runtime is needed.
func fixture(t *testing.T) (string, string) {
	t.Helper()
	root := t.TempDir()
	dir := filepath.Join(root, ".devcontainer")
	if err := os.Mkdir(dir, 0700); err != nil {
		t.Fatal(err)
	}
	config := filepath.Join(dir, "devcontainer.json")
	if err := os.WriteFile(config, []byte(`{"image":"example.invalid/base:one"}`), 0600); err != nil {
		t.Fatal(err)
	}
	return root, config
}

func TestWorkspaceReadsOnlyDeclaredConfig(t *testing.T) {
	root, config := fixture(t)
	resolved, first, data, err := Workspace(t.Context(), root)
	if err != nil {
		t.Fatal(err)
	}
	if resolved != root || !strings.HasPrefix(first, "sha256:") || data.State != "unknown" || len(data.Resources) != 0 {
		t.Fatalf("unexpected read-only inspection: %q %q %+v", resolved, first, data)
	}
	if len(data.Configuration) != 1 || data.Configuration[0].Value != ".devcontainer/devcontainer.json" {
		t.Fatalf("missing sourced native declaration: %+v", data.Configuration)
	}
	_, again, _, err := Workspace(t.Context(), root)
	if err != nil || first != again {
		t.Fatalf("stable declaration changed digest: %q %q %v", first, again, err)
	}
	if err := os.WriteFile(config, []byte(`{"image":"example.invalid/base:two"}`), 0600); err != nil {
		t.Fatal(err)
	}
	_, changed, _, err := Workspace(t.Context(), root)
	if err != nil || changed == first {
		t.Fatalf("changed declaration retained digest: %q %q %v", first, changed, err)
	}
}

func TestWorkspaceRejectsMissingAndSymlinkedDeclaration(t *testing.T) {
	root, config := fixture(t)
	if err := os.Remove(config); err != nil {
		t.Fatal(err)
	}
	if _, _, _, err := Workspace(t.Context(), root); err == nil {
		t.Fatal("accepted missing native declaration")
	}
	outside := filepath.Join(t.TempDir(), "secret")
	if err := os.WriteFile(outside, []byte("secret"), 0600); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(outside, config); err != nil {
		t.Fatal(err)
	}
	if _, _, _, err := Workspace(t.Context(), root); err == nil {
		t.Fatal("accepted symlinked declaration")
	}
}

func TestWorkspaceReportsSelectedFeaturesWithoutOptionsOrSecrets(t *testing.T) {
	root, config := fixture(t)
	declaration := `{
		// A native project owns its Feature selections.
		"features": {
			"ghcr.io/example/hugo@sha256:abc": {"version": "0.165.0", "token": "private-value"},
			"ghcr.io/example/gh@sha256:def": {},
		},
		"containerEnv": {"PRIVATE_KEY": "another-private-value"},
	}`
	if err := os.WriteFile(config, []byte(declaration), 0600); err != nil {
		t.Fatal(err)
	}
	_, _, data, err := Workspace(t.Context(), root)
	if err != nil {
		t.Fatal(err)
	}
	if len(data.Configuration) != 2 {
		t.Fatalf("missing sourced Feature selection: %+v", data.Configuration)
	}
	entry := data.Configuration[1]
	want := Configuration{
		Key: "devcontainer.features", Redacted: false, Layer: "project",
		Source: ".devcontainer/devcontainer.json", Domain: "native", InvocationOnly: false,
	}
	refs, ok := entry.Value.([]string)
	entry.Value = nil
	if !reflect.DeepEqual(entry, want) {
		t.Fatalf("unexpected Feature selection entry: %+v", entry)
	}
	if !ok || len(refs) != 2 || refs[0] != "ghcr.io/example/gh@sha256:def" ||
		refs[1] != "ghcr.io/example/hugo@sha256:abc" {
		t.Fatalf("unexpected selected Feature refs: %#v", refs)
	}
	if strings.Contains(strings.Join(refs, ","), "private-value") {
		t.Fatal("inspection exposed a Feature option")
	}
}

func TestWorkspaceOmitsFeaturesWhenNoneAreSelected(t *testing.T) {
	for name, declaration := range map[string]string{
		"absent":    `{"image":"example.invalid/base:one"}`,
		"empty":     `{"image":"example.invalid/base:one","features":{}}`,
		"commented": "{\n  \"image\": \"example.invalid/base:one\",\n  // \"features\": {\"ghcr.io/example/x:1\": {}},\n}",
	} {
		root, config := fixture(t)
		if err := os.WriteFile(config, []byte(declaration), 0600); err != nil {
			t.Fatal(err)
		}
		_, _, data, err := Workspace(t.Context(), root)
		if err != nil {
			t.Fatalf("%s: %v", name, err)
		}
		for _, entry := range data.Configuration {
			if entry.Key == "devcontainer.features" {
				t.Fatalf("%s: reported a Feature selection: %+v", name, data.Configuration)
			}
		}
	}
}

func TestWorkspaceRejectsMalformedDeclaration(t *testing.T) {
	root, config := fixture(t)
	if err := os.WriteFile(config, []byte(`{"features": {"ghcr.io/example/x:1": {}`), 0600); err != nil {
		t.Fatal(err)
	}
	if _, _, _, err := Workspace(t.Context(), root); err == nil {
		t.Fatal("accepted a malformed native declaration")
	}
}

func TestSelectedFeatureRefsToleratesWrongTypes(t *testing.T) {
	for _, declaration := range []string{`{"features":["x"]}`, `{"features":5}`, `[]`, `"x"`, `null`} {
		root := t.TempDir()
		if err := os.MkdirAll(filepath.Join(root, ".devcontainer"), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(filepath.Join(root, ".devcontainer/devcontainer.json"), []byte(declaration), 0o644); err != nil {
			t.Fatal(err)
		}
		refs, err := selectedFeatureRefs(root)
		if err != nil || len(refs) != 0 {
			t.Errorf("%s: %v %v", declaration, refs, err)
		}
	}
}

// SD-3, HS-097: inspect reads a definition of exactly 2 MiB and refuses one of 2 MiB + 1; the
// harnessState projection of a probe-free inspect has no binary members for cursor.
func TestWorkspaceDefinitionLimitIsTwoMiB(t *testing.T) {
	const head = `{"remoteUser":"aibox"}`
	root, config := fixture(t)
	for size, wantErr := range map[int]bool{2 * 1024 * 1024: false, 2*1024*1024 + 1: true} {
		if err := os.WriteFile(config, []byte(head+strings.Repeat(" ", size-len(head))), 0600); err != nil {
			t.Fatal(err)
		}
		_, _, _, err := Workspace(t.Context(), root)
		if (err != nil) != wantErr {
			t.Fatalf("size %d: err=%v", size, err)
		}
	}
}

func TestWorkspaceHarnessStateOmitsBinaryMembersForCursor(t *testing.T) {
	root, config := fixture(t)
	if err := os.WriteFile(config, []byte(`{"customizations":{"aibox":{"harnesses":{"order":["cursor"]}}}}`), 0600); err != nil {
		t.Fatal(err)
	}
	_, _, data, err := Workspace(t.Context(), root)
	if err != nil {
		t.Fatal(err)
	}
	found := false
	for _, row := range data.HarnessState.Harnesses {
		if row.BinaryPresent != nil || row.BinaryVersionMatches != nil {
			t.Errorf("%s has a binary member", row.ID)
		}
		found = found || row.ID == "cursor"
	}
	if !found {
		t.Fatal("no cursor row")
	}
}

// AU-030, AU-036 (audio-bridge@v1): devcontainer.audio follows devcontainer.features, appears only
// where a signal exists, and holds no option or mount source.
func TestWorkspaceReportsAudioEntryAfterFeatures(t *testing.T) {
	root, config := fixture(t)
	declaration := `{
		"features": {"ghcr.io/projectious-work/aibox-features/audio/voice:1": {"secret": "opt"}},
		"containerEnv": {"PULSE_SERVER": "tcp:host.docker.internal:4714", "AUDIODRIVER": "pulseaudio"},
		"portsAttributes": {"4714": {"onAutoForward": "ignore"}},
		"runArgs": ["--add-host=host.docker.internal:host-gateway"],
		"mounts": ["source=${localWorkspaceFolder}/.devcontainer/audio/asound.conf,target=/etc/asound.conf,type=bind,readonly"]
	}`
	if err := os.WriteFile(config, []byte(declaration), 0600); err != nil {
		t.Fatal(err)
	}
	_, _, data, err := Workspace(t.Context(), root)
	if err != nil {
		t.Fatal(err)
	}
	keys := []string{}
	for _, entry := range data.Configuration {
		keys = append(keys, entry.Key)
	}
	if !reflect.DeepEqual(keys, []string{"devcontainer.config", "devcontainer.features", "devcontainer.audio"}) {
		t.Fatalf("entries: %v", keys)
	}
	entry := data.Configuration[2]
	if entry.Layer != "project" || entry.Domain != "native" || entry.Redacted || entry.InvocationOnly ||
		entry.Source != ".devcontainer/devcontainer.json" {
		t.Fatalf("entry fields: %+v", entry)
	}
	encoded, _ := json.Marshal(entry.Value)
	if strings.Contains(string(encoded), "opt") && strings.Contains(string(encoded), "secret") || strings.Contains(string(encoded), "asound.conf,") {
		t.Fatalf("entry holds an option or a mount source: %s", encoded)
	}
	if !strings.Contains(string(encoded), `"findings":["bridge_exposes_input","diagnostics_helper_absent"]`) {
		t.Fatalf("findings: %s", encoded)
	}
}

func TestWorkspaceOmitsAudioEntryWithoutSignal(t *testing.T) {
	root, config := fixture(t)
	if err := os.WriteFile(config, []byte(`{"image":"example.invalid/base:one","containerEnv":{"FOO":"bar"}}`), 0600); err != nil {
		t.Fatal(err)
	}
	_, _, data, err := Workspace(t.Context(), root)
	if err != nil {
		t.Fatal(err)
	}
	if len(data.Configuration) != 1 {
		t.Fatalf("%+v", data.Configuration)
	}
}
