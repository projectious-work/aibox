package refresh

import (
	"context"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
)

type versionRunner map[string]string

func (r versionRunner) Run(_ context.Context, argv []string) (Output, error) {
	if out, ok := r[filepath.Base(argv[0])]; ok {
		return Output{Stdout: out + "\n"}, nil
	}
	return Output{ExitCode: 127}, nil
}

// installKinds returns the set of `kind` values that features/src/workspace/terminal/install.sh writes into the marker.
func installKinds(t *testing.T) map[string]bool {
	t.Helper()
	text, err := os.ReadFile(filepath.Join("..", "..", "..", "features", "src", "workspace", "terminal", "install.sh"))
	if err != nil {
		t.Fatal(err)
	}
	kinds := map[string]bool{}
	for _, m := range regexp.MustCompile(`"kind": "([^"]+)"`).FindAllStringSubmatch(string(text), -1) {
		kinds[m[1]] = true
	}
	return kinds
}

// The real marker (install.sh) names Yazi and lnav `release-archive`, the plugins `git-archive` and the attention entries `data`. The
// observer once knew only the kinds that the V1-11 tests invented (`executable`, `plugin`), so refresh refused a real container (found by the
// real-product rig of the V1-12 host script).
func TestObserverReadsEveryKindThatInstallShWrites(t *testing.T) {
	root := t.TempDir()
	if err := os.MkdirAll(filepath.Join(root, "harness"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(root, "harness", "aibox-attention.entries.json"), []byte("{}"), 0o644); err != nil {
		t.Fatal(err)
	}
	runner := versionRunner{"yazi": "Yazi 25.5.31 (a1b2c3d 2025-05-31)", "lnav": "lnav 0.12.4", "aibox": "1.1.0"}
	written := installKinds(t)
	items := [][2]string{{"tmux", "debian-package"}, {"yazi", "release-archive"}, {"lnav", "release-archive"}, {"powerkit", "git-archive"},
		{"vim-tmux-navigator", "git-archive"}, {"tmux-sensible", "git-archive"}, {"tmux-yank", "git-archive"}, {"aibox", "executable"},
		{"aibox-tmux", "executable"}, {"aibox-agent-signal", "executable"}, {"aibox-status", "executable"}, {"aibox-attention.entries.json", "data"}}
	for _, it := range items {
		name, kind := it[0], it[1]
		if !written[kind] {
			t.Fatalf("install.sh no longer writes kind %s: the test must follow it (%v)", kind, written)
		}
		if kind == "debian-package" {
			continue // tmux: dpkg-query, not a file
		}
		item := MarkerItem{Name: name, Kind: kind, Value: "1.1.0"}
		switch name {
		case "yazi":
			item.Value = "25.5.31"
		case "lnav":
			item.Value = "0.12.4"
		}
		if kind == "git-archive" {
			dir := name
			if name == "powerkit" {
				dir = "tmux-powerkit"
			}
			pin := filepath.Join(root, "tmux", "plugins", dir)
			if err := os.MkdirAll(pin, 0o755); err != nil {
				t.Fatal(err)
			}
			item.Value = strings.Repeat("a", 40)
			if err := os.WriteFile(filepath.Join(pin, ".aibox-pin"), []byte(item.Value+"\n"), 0o644); err != nil {
				t.Fatal(err)
			}
		}
		if strings.HasPrefix(name, "aibox") && kind == "executable" {
			runner[name] = "1.1.0"
		}
		observed, err := observeInstalled(context.Background(), runner, item, root)
		if err != nil {
			t.Fatalf("%s (%s): %v", name, kind, err)
		}
		if !itemMatches(item, observed) {
			t.Errorf("%s (%s): observed %q does not match the pin %q", name, kind, observed, item.Value)
		}
	}
}

func TestObserverRefusesWhatIsNotAtItsPin(t *testing.T) {
	root := t.TempDir()
	runner := versionRunner{"yazi": "Yazi 25.5.30 (a1b2c3d 2025-05-30)"}
	item := MarkerItem{Name: "yazi", Kind: "release-archive", Value: "25.5.31"}
	observed, err := observeInstalled(context.Background(), runner, item, root)
	if err != nil || itemMatches(item, observed) {
		t.Fatalf("a Yazi at another version must not match: %q %v", observed, err)
	}
	if _, err := observeInstalled(context.Background(), runner, MarkerItem{Name: "aibox-attention.entries.json", Kind: "data", Value: "1.1.0"}, root); err == nil {
		t.Fatal("a missing data file must not be observed as installed")
	}
	if _, err := observeInstalled(context.Background(), runner, MarkerItem{Name: "x", Kind: "mystery", Value: "1"}, root); err == nil {
		t.Fatal("an unknown kind is still refused")
	}
}

// feature-marker.schema.json names the kind `built` for what the Feature builds: the observer reads it by the name of the item.
func TestObserverReadsTheBuiltKindOfTheMarkerSchema(t *testing.T) {
	root := t.TempDir()
	if err := os.MkdirAll(filepath.Join(root, "harness"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(root, "harness", "aibox-attention.entries.json"), []byte("{}"), 0o644); err != nil {
		t.Fatal(err)
	}
	runner := versionRunner{"aibox-tmux": "1.1.0"}
	for _, item := range []MarkerItem{{Name: "aibox-tmux", Kind: "built", Value: "1.1.0"}, {Name: "aibox-attention.entries.json", Kind: "built", Value: "1.1.0"}} {
		observed, err := observeInstalled(context.Background(), runner, item, root)
		if err != nil || !itemMatches(item, observed) {
			t.Errorf("%s (built): %q %v", item.Name, observed, err)
		}
	}
}

// V1-13 integration: the real Yazi 26.9.1 prints a block whose first line is only "Yazi". The observer must read the version token as the
// preview part does, for the kind that install.sh writes (release-archive), and still refuse another version.
func TestObserverReadsTheMultiLineVersionOfRealYazi(t *testing.T) {
	root := t.TempDir()
	block := "Yazi\n    Version: 26.9.1 (8dd895c 2026-09-01)\n    Debug  : false\n    Triple : aarch64-unknown-linux-gnu (linux-aarch64)\n    Rustc  : 1.98.0 (88d9e12a 2026-08-18)\n"
	item := MarkerItem{Name: "yazi", Kind: "release-archive", Value: "26.9.1"}
	observed, err := observeInstalled(context.Background(), versionRunner{"yazi": block}, item, root)
	if err != nil || !itemMatches(item, observed) {
		t.Fatalf("real Yazi output must match its pin: %q %v", observed, err)
	}
	other := MarkerItem{Name: "yazi", Kind: "release-archive", Value: "25.5.31"}
	if observed, err := observeInstalled(context.Background(), versionRunner{"yazi": block}, other, root); err != nil || itemMatches(other, observed) {
		t.Fatalf("another pin must not match: %q %v", observed, err)
	}
}
