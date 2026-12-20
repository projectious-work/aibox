package refresh

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/settings"
)

// yaziRunner answers `yazi --version` and passes everything else to tmux.
type yaziRunner struct {
	tmux    Runner
	version string
}

func (r yaziRunner) Run(ctx context.Context, argv []string) (Output, error) {
	if strings.HasSuffix(argv[0], "yazi") {
		if r.version == "" {
			return Output{ExitCode: 1}, fmt.Errorf("no yazi")
		}
		return Output{Stdout: r.version + "\n"}, nil
	}
	return r.tmux.Run(ctx, argv)
}

func sumOf(data string) string { s := sha256.Sum256([]byte(data)); return hex.EncodeToString(s[:]) }

func (e *env) useParts(yazi string) (themeMarker, previewRoot string) {
	base := filepath.Dir(filepath.Dir(e.marker))
	themeMarker = filepath.Join(base, "theme-marker", "feature.json")
	previewRoot = filepath.Join(base, "preview-root")
	owner := os.Getuid()
	e.svc.d.ThemeMarker, e.svc.d.PreviewRoot, e.svc.d.AssetOwner = themeMarker, previewRoot, &owner
	e.svc.d.Runner = yaziRunner{tmux: e.tmux, version: yazi}
	return
}

func writeFile(t *testing.T, path, data string) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(data), 0o644); err != nil {
		t.Fatal(err)
	}
}

// preview builds the marker and the assets of one fixture case.
func preview(t *testing.T, root, kind string) {
	t.Helper()
	assets := filepath.Join(root, "1.0.0", "preview")
	assetRoot := "/usr/local/share/aibox/1.0.0/preview/"
	pin := `"25.5.31"`
	files := map[string]string{"yazi/plugins/a.yazi/main.lua": "return 1\n", "yazi/yazi.toml": "[mgr]\n"}
	list := func() string {
		var b strings.Builder
		for p, d := range files {
			fmt.Fprintf(&b, "%s  %s\n", sumOf(d), p)
		}
		return b.String()
	}
	sums := ""
	switch kind {
	case "absent":
		return
	case "assets_unverified":
		sums = "garbage\n"
	case "yazi_file_unlisted":
		sums = fmt.Sprintf("%s  yazi/yazi.toml\n", sumOf(files["yazi/yazi.toml"]))
	case "yazi_file_missing":
		sums = list() + fmt.Sprintf("%s  yazi/gone.toml\n", sumOf("x"))
	case "asset_too_large":
		files["yazi/big.bin"] = strings.Repeat("a", 1<<20+1)
	case "asset_too_many":
		for i := 0; i < 257; i++ {
			files[fmt.Sprintf("yazi/f%03d.txt", i)] = "x"
		}
	case "asset_root_mismatch":
		assetRoot = "/usr/local/share/aibox/9.9.9/preview/"
	case "collision":
		files["yazi/theme.toml"] = "x"
	case "yazi_pin_null":
		pin = "null"
	}
	for p, d := range files {
		writeFile(t, filepath.Join(assets, p), d)
	}
	if sums == "" {
		sums = list()
	}
	if kind == "sums_outside_entries" {
		sums += sumOf("o") + "  other/file\n"
	}
	writeFile(t, filepath.Join(assets, "SHA256SUMS"), sums)
	if kind == "asset_symlink" {
		_ = os.Remove(filepath.Join(assets, "yazi/yazi.toml"))
		_ = os.Symlink("/etc/hostname", filepath.Join(assets, "yazi/yazi.toml"))
	}
	writeFile(t, filepath.Join(root, "preview", "feature.json"),
		fmt.Sprintf(`{"featureVersion":"1.0.0","assetRoot":%q,"yaziPin":%s}`, assetRoot, pin))
}

func TestPreviewPartCases(t *testing.T) {
	var d struct {
		Cases []struct {
			ID, Marker          string
			Selects             bool
			ThemePartRendered   bool `json:"themePartRendered"`
			PreviewPartRendered bool `json:"previewPartRendered"`
			Warning, Reason     *string
			RebuildRequired     bool `json:"rebuildRequired"`
			YaziDirectory       bool `json:"yaziDirectory"`
		} `json:"cases"`
	}
	raw, _ := os.ReadFile(specFixtures + "refresh/preview-cases.json")
	if err := json.Unmarshal(raw, &d); err != nil {
		t.Fatal(err)
	}
	for _, c := range d.Cases {
		t.Run(c.ID, func(t *testing.T) {
			e := newEnv(t)
			yazi := "Yazi 25.5.31 (a1b2c3d 2025-05-31)"
			if c.Marker == "yazi_pin_mismatch" {
				yazi = "Yazi 25.5.30"
			}
			themeMarker, previewRoot := e.useParts(yazi)
			kind := c.Marker
			if kind == "compatible" || kind == "sums_outside_entries" || kind == "yazi_pin_mismatch" || kind == "yazi_pin_null" {
				// the base is a valid preview; the case changes one thing
			}
			preview(t, previewRoot, map[string]string{"compatible": "ok", "yazi_pin_mismatch": "ok"}[kind]+strings.Replace(kind, "compatible", "", 1))
			features := ""
			if c.Selects {
				features += `"ghcr.io/projectious-work/aibox-features/workspace/preview:1":{}`
			}
			if c.ThemePartRendered {
				if features != "" {
					features += ","
				}
				features += `"ghcr.io/projectious-work/aibox-features/workspace/theme:1":{}`
				writeFile(t, themeMarker, `{"featureVersion":"1.0.0"}`)
			}
			e.writeDefinition(`{"name":"demo","image":"x","features":{` + features + `}}`)
			res := e.refresh("refresh-p")
			if res.Outcome != contract.Succeeded {
				t.Fatalf("%+v", res)
			}
			data := res.Data.(Data)
			if data.RebuildRequired != c.RebuildRequired || data.SessionRestartRequired {
				t.Errorf("data %+v", data)
			}
			has := strings.Contains(warnings(res), "preview_part_skipped")
			if has != (c.Warning != nil) {
				t.Errorf("warnings %v", res.Warnings)
			}
			_, err := os.Stat(filepath.Join(e.generated(), e.current(), "yazi"))
			if (err == nil) != c.YaziDirectory {
				t.Errorf("yazi directory present %v, want %v (%v)", err == nil, c.YaziDirectory, e.current())
			}
		})
	}
}

func TestParseYaziVersionFixture(t *testing.T) {
	var d struct {
		Parse []struct{ Output, Version string } `json:"parse"`
	}
	raw, _ := os.ReadFile(specFixtures + "refresh/yazi-version-cases.json")
	if err := json.Unmarshal(raw, &d); err != nil {
		t.Fatal(err)
	}
	for _, c := range d.Parse {
		if got := ParseYaziVersion(c.Output); got != c.Version {
			t.Errorf("%q: %q, want %q", c.Output, got, c.Version)
		}
	}
}

func TestThemePartCases(t *testing.T) {
	var d struct {
		Cases []struct {
			ID                 string
			Selects            bool
			Marker             string
			ThemePartRendered  bool `json:"themePartRendered"`
			RebuildRequired    bool `json:"rebuildRequired"`
			ThemeDeferredOnAll bool `json:"themeDeferredOnAll"`
		} `json:"cases"`
	}
	raw, _ := os.ReadFile(specFixtures + "refresh/theme-cases.json")
	if err := json.Unmarshal(raw, &d); err != nil {
		t.Fatal(err)
	}
	for _, c := range d.Cases {
		for _, scope := range []string{"tmux", "all"} {
			t.Run(c.ID+"/"+scope, func(t *testing.T) {
				e := newEnv(t)
				themeMarker, _ := e.useParts("")
				switch c.Marker {
				case "compatible":
					writeFile(t, themeMarker, `{"featureVersion":"1.0.0"}`)
				case "incompatible":
					writeFile(t, themeMarker, `{"featureVersion":"2.0.0"}`)
				}
				features := ""
				if c.Selects {
					features = `"ghcr.io/projectious-work/aibox-features/workspace/theme:1":{}`
				}
				e.writeDefinition(`{"name":"demo","image":"x","features":{` + features + `}}`)
				res := e.refresh("refresh-t", func(r *Request) { r.Scope = scope })
				if res.Outcome != contract.Succeeded {
					t.Fatalf("%+v", res)
				}
				data := res.Data.(Data)
				if data.RebuildRequired != c.RebuildRequired {
					t.Errorf("rebuildRequired %v", data.RebuildRequired)
				}
				if got := strings.Contains(warnings(res), "theme_deferred"); got != (scope == "all" && c.ThemeDeferredOnAll) {
					t.Errorf("warnings %v", res.Warnings)
				}
				if _, err := os.Stat(filepath.Join(e.generated(), e.current(), "tmux", "palette.conf")); (err == nil) != c.ThemePartRendered {
					t.Errorf("palette present %v", err == nil)
				}
			})
		}
	}
}

func TestThemeRefreshResultListsTheThemeFiles(t *testing.T) {
	e := newEnv(t)
	themeMarker, _ := e.useParts("")
	writeFile(t, themeMarker, `{"featureVersion":"1.0.0"}`)
	e.writeDefinition(`{"name":"demo","image":"x","features":{"ghcr.io/projectious-work/aibox-features/workspace/theme:1":{}}}`)
	res := e.refresh("refresh-12")
	if res.Outcome != contract.Succeeded {
		t.Fatalf("%+v", res)
	}
	var want struct {
		Data struct {
			ChangedFiles []string `json:"changedFiles"`
		} `json:"data"`
	}
	raw, _ := os.ReadFile(specFixtures + "results/refresh-theme-succeeded.json")
	if err := json.Unmarshal(raw, &want); err != nil {
		t.Fatal(err)
	}
	got := strings.Join(res.Data.(Data).ChangedFiles, "\n")
	id := e.current()
	for _, f := range want.Data.ChangedFiles {
		f = strings.Replace(f, "3f9a1c7e5b20", id, 1)
		if !strings.Contains(got, f) {
			t.Errorf("changedFiles lacks %s", f)
		}
	}
	// no change: the same generation is selected again, nothing is written
	again := e.refresh("refresh-13")
	if d := again.Data.(Data); len(d.ChangedFiles) != 0 || d.RebuildRequired {
		t.Fatalf("%+v", d)
	}
}

// Minor 5 of the V1-12 verification (TW-196, TW-201): the rollback of a failed reload resets what the palette of the failed
// generation set. The seam fails before the new configuration is loaded, so only the steps of the restore show it.
func TestRollbackResetsThePaletteOfTheFailedGeneration(t *testing.T) {
	e := newEnv(t)
	themeMarker, _ := e.useParts("")
	writeFile(t, themeMarker, `{"featureVersion":"1.0.0"}`)
	def := func(theme string) {
		e.writeDefinition(`{"name":"demo","image":"x","features":{"ghcr.io/projectious-work/aibox-features/workspace/theme:1":{}},` +
			`"customizations":{"aibox":{"schemaVersion":"1","workspace":{"theme":"` + theme + `"}}}}`)
	}
	def("nord")
	e.reresolve()
	if res := e.refresh("refresh-1"); res.Outcome != contract.Succeeded {
		t.Fatalf("%+v", res)
	}
	e.tmux.running, e.tmux.sessions = true, []string{"demo"}
	var contents []string
	fail := true
	e.tmux.failSource = func(path, content string) string {
		contents = append(contents, content)
		if fail && strings.HasSuffix(path, "steps.conf") && strings.Contains(content, "generated/current") && !strings.Contains(content, "-gu") {
			fail = false
			return "error loading the new generation"
		}
		return ""
	}
	def("dracula")
	e.reresolve()
	res := e.refresh("refresh-2")
	if res.Outcome != contract.Failed || res.Error.Code != "reload_failed" {
		t.Fatalf("%+v", res)
	}
	if len(contents) < 3 {
		t.Fatalf("expected reset, load and restore, got %d scripts", len(contents))
	}
	restore := contents[len(contents)-1]
	for _, want := range []string{"set-option -gu @powerkit_theme", "set-environment -gu AIBOX_THEME_ID"} {
		if !strings.Contains(restore, want) {
			t.Errorf("the restore does not reset the palette of the failed generation (%q missing):\n%s", want, restore)
		}
	}
}

// reresolve reads the settings of the project again after a change of its definition.
func (e *env) reresolve() {
	e.t.Helper()
	loaded := settings.Load(settings.OSFileSystem{}, settings.Request{Mode: settings.ModeCLI, GOOS: "linux", Environ: []string{"HOME=" + e.home}, WorkDir: e.project})
	resolved, rejection := loaded.Resolve(settings.ReadProject(e.project))
	if rejection != nil {
		e.t.Fatalf("%+v", rejection)
	}
	e.resolved = resolved
}

// V1-13 integration: the marker that install.sh of workspace/preview writes (with its `items`: kinds executable, data and debian-package, an
// empty sha256 for the Debian package) and the multi-line version block of the real Yazi 26.x are accepted: the preview part renders.
func TestPreviewPartAcceptsTheMarkerAndYaziThatTheRealInstallerAndProgramGive(t *testing.T) {
	e := newEnv(t)
	_, previewRoot := e.useParts("Yazi\n    Version: 25.5.31 (a1b2c3d 2025-05-31)\n    Debug  : false\n    Triple : aarch64-unknown-linux-gnu (linux-aarch64)\n")
	preview(t, previewRoot, "ok")
	zero := strings.Repeat("0", 64)
	writeFile(t, filepath.Join(previewRoot, "preview", "feature.json"), `{
  "featureVersion": "1.0.0",
  "assetRoot": "/usr/local/share/aibox/1.0.0/preview/",
  "yaziPin": "25.5.31",
  "items": [
    {"name": "aibox-preview", "kind": "executable", "value": "1.0.0", "sha256": "`+zero+`"},
    {"name": "aibox-pdf-server", "kind": "executable", "value": "1.0.0", "sha256": "`+zero+`"},
    {"name": "yazi-assets", "kind": "data", "value": "1.0.0", "sha256": "`+zero+`"},
    {"name": "vim", "kind": "debian-package", "value": "2:9.1.1230-2+deb13u2", "sha256": ""}
  ]
}
`)
	e.writeDefinition(`{"name":"demo","image":"x","features":{"ghcr.io/projectious-work/aibox-features/workspace/preview:1":{}}}`)
	res := e.refresh("refresh-installer-marker")
	if res.Outcome != contract.Succeeded || strings.Contains(warnings(res), "preview_part_skipped") {
		t.Fatalf("the marker of install.sh must give the part: %+v %v", res.Outcome, res.Warnings)
	}
	if _, err := os.Stat(filepath.Join(e.generated(), e.current(), "yazi")); err != nil {
		t.Fatalf("the generation has no yazi directory: %v", err)
	}
}

// M13 (workspace-preview@v2 PV-237): the version that the preview part compares with yaziPin is read by the exact rule.
func TestParseYaziVersionStrictFixture(t *testing.T) {
	var d struct {
		Cases []struct {
			ID     string `json:"id"`
			Output string `json:"output"`
		} `json:"cases"`
	}
	raw, err := os.ReadFile("../../../spec/workspace-preview/v2/fixtures/yazi/version-cases.json")
	if err != nil {
		t.Fatal(err)
	}
	if err := json.Unmarshal(raw, &d); err != nil {
		t.Fatal(err)
	}
	var golden map[string]*string
	raw, _ = os.ReadFile("../../../spec/workspace-preview/v2/fixtures/yazi/version-cases.golden.json")
	if err := json.Unmarshal(raw, &golden); err != nil {
		t.Fatal(err)
	}
	for _, c := range d.Cases {
		want := ""
		if g := golden[c.ID]; g != nil {
			want = *g
		}
		if got := ParseYaziVersionStrict(c.Output); got != want {
			t.Errorf("%s %q: %q, want %q", c.ID, c.Output, got, want)
		}
	}
}

// M13, negative control: the lenient reader (the first token <digits>.<digits>.<digits> anywhere) takes a version out of lines that the
// rule of workspace-preview@v2 `yaziVersion` refuses; the strict reader is the one that the preview part compares with its pin.
func TestStrictYaziVersionRefusesWhatTheLenientReaderAccepts(t *testing.T) {
	accepted := 0
	for _, out := range []string{"Yazi nightly 26.9.1-dev", "yazi-fork 26.9.1", "Yazi 26.9.1.4", "built by x 26.9.1"} {
		if ParseYaziVersion(out) != "" {
			accepted++
		}
		if got := ParseYaziVersionStrict(out); got != "" {
			t.Errorf("%q: strict reader gave %q", out, got)
		}
	}
	if accepted < 2 {
		t.Errorf("the lenient reader accepts only %d of the lines: the control no longer shows the hazard", accepted)
	}
	if ParseYaziVersionStrict("Yazi\n    Version: 26.9.1 (8dd895c 2026-09-01)\n    Debug  : false\n") != "26.9.1" {
		t.Error("the real output of Yazi 26.9.1 is not read")
	}
}
