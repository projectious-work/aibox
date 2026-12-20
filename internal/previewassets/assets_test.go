// Package previewassets holds the tests of the shipped data files of the Feature workspace/preview: the Yazi
// configuration, the plugins under the stub harness, the Vim defaults and the Compose recipes (PV-070 to PV-073,
// PV-090 to PV-098).
package previewassets

import (
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"regexp"
	"strconv"
	"strings"
	"testing"

	"github.com/pelletier/go-toml/v2"
)

const (
	spec  = "../../docs/specs/workspace-preview/v3/"
	share = "../../features/src/workspace/preview/share/"
)

func readJSON(t *testing.T, path string, v any) {
	t.Helper()
	b, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	if err := json.Unmarshal(b, v); err != nil {
		t.Fatal(err)
	}
}

func norm(t *testing.T, v any) any {
	t.Helper()
	b, _ := json.Marshal(v)
	var out any
	_ = json.Unmarshal(b, &out)
	return out
}

func loadTOML(t *testing.T, rel string) map[string]any {
	t.Helper()
	b, err := os.ReadFile(share + rel)
	if err != nil {
		t.Fatal(err)
	}
	var m map[string]any
	if err := toml.Unmarshal(b, &m); err != nil {
		t.Fatalf("%s: %v", rel, err)
	}
	return m
}

type interfaces struct {
	Yazi struct {
		Settings       map[string]any   `json:"settings"`
		Fetchers       []map[string]any `json:"fetchers"`
		Keymap         []map[string]any `json:"keymap"`
		Plugins        map[string]any   `json:"plugins"`
		RemovedPlugins []string         `json:"removedPlugins"`
	} `json:"yazi"`
	Feature struct {
		Assets struct {
			Files []string `json:"files"`
		} `json:"assets"`
	} `json:"feature"`
}

func iface(t *testing.T) interfaces {
	var i interfaces
	readJSON(t, spec+"interfaces.json", &i)
	return i
}

func TestYaziTomlEqualsTheContract(t *testing.T) {
	i := iface(t)
	cfg := loadTOML(t, "yazi/yazi.toml")
	for _, section := range []string{"mgr", "preview", "opener"} {
		if !reflect.DeepEqual(norm(t, cfg[section]), norm(t, i.Yazi.Settings[section])) {
			t.Errorf("[%s] differs from yazi.settings.%s: %v", section, section, cfg[section])
		}
	}
	open, _ := cfg["open"].(map[string]any)
	if !reflect.DeepEqual(norm(t, open["rules"]), norm(t, i.Yazi.Settings["open"].(map[string]any)["rules"])) {
		t.Errorf("[open] rules differ")
	}
	plugin := cfg["plugin"].(map[string]any)
	if !reflect.DeepEqual(norm(t, plugin["prepend_fetchers"]), norm(t, i.Yazi.Fetchers)) {
		t.Errorf("fetchers differ: %v", plugin["prepend_fetchers"])
	}
	var golden []map[string]any
	readJSON(t, spec+"fixtures/yazi/previewers.golden.json", &golden)
	if !reflect.DeepEqual(norm(t, plugin["prepend_previewers"]), norm(t, golden)) {
		t.Errorf("previewer rows differ from fixtures/yazi/previewers.golden.json")
	}
	for k := range cfg {
		if !contains([]string{"mgr", "preview", "opener", "open", "plugin"}, k) {
			t.Errorf("unexpected section %s", k)
		}
	}
}

func contains(l []string, s string) bool {
	for _, x := range l {
		if x == s {
			return true
		}
	}
	return false
}

func TestKeymapEqualsTheGolden(t *testing.T) {
	var golden []map[string]any
	readJSON(t, spec+"fixtures/yazi/keymap.golden.json", &golden)
	km := loadTOML(t, "yazi/keymap.toml")
	if len(km) != 1 {
		t.Fatalf("only [mgr] is expected: %v", km)
	}
	rows := km["mgr"].(map[string]any)
	if len(rows) != 1 {
		t.Fatalf("only prepend_keymap is expected: %v", rows)
	}
	got := rows["prepend_keymap"].([]any)
	if len(got) != 25 || !reflect.DeepEqual(norm(t, got), norm(t, golden)) {
		t.Fatalf("keymap differs from the golden (%d bindings)", len(got))
	}
	for _, b := range golden {
		run := b["run"].(string)
		if strings.Contains(run, "git ") && !strings.Contains(run, "GIT_OPTIONAL_LOCKS=0") {
			t.Errorf("a git key without GIT_OPTIONAL_LOCKS=0: %s", run)
		}
	}
}

func TestAssetTreeMeetsTheRules(t *testing.T) {
	i := iface(t)
	var files []string
	_ = filepath.Walk(share+"yazi", func(p string, fi os.FileInfo, err error) error {
		if err == nil && fi.Mode().IsRegular() {
			files = append(files, strings.TrimPrefix(filepath.ToSlash(p), filepath.ToSlash(share)))
			if fi.Size() > 1048576 {
				t.Errorf("%s is larger than 1 MiB", p)
			}
		}
		return nil
	})
	if len(files) > 64 || contains(files, "yazi/theme.toml") {
		t.Fatalf("%d files, theme.toml %v", len(files), contains(files, "yazi/theme.toml"))
	}
	for _, f := range i.Feature.Assets.Files {
		if strings.HasPrefix(f, "yazi/") && !contains(files, f) {
			t.Errorf("listed asset %s is missing", f)
		}
	}
	for _, f := range files {
		listed := false
		for _, a := range i.Feature.Assets.Files {
			listed = listed || a == f
		}
		if !listed {
			t.Errorf("%s is not a listed asset", f)
		}
	}
	for _, removed := range i.Yazi.RemovedPlugins {
		if _, err := os.Stat(share + "yazi/plugins/" + removed); err == nil {
			t.Errorf("removed plugin %s exists", removed)
		}
	}
	for name := range i.Yazi.Plugins {
		if _, err := os.Stat(share + "yazi/plugins/" + name + ".yazi/main.lua"); err != nil {
			t.Errorf("plugin %s: %v", name, err)
		}
	}
}

func TestEveryHelperRoutedExtensionHasOneRow(t *testing.T) {
	cfg := loadTOML(t, "yazi/yazi.toml")
	rows := cfg["plugin"].(map[string]any)["prepend_previewers"].([]any)
	seen := map[string]int{}
	for _, r := range rows {
		m := r.(map[string]any)
		if u, ok := m["url"].(string); ok && m["run"] == "aibox-preview" {
			seen[u]++
		}
	}
	for u, n := range seen {
		if n != 1 {
			t.Errorf("%s has %d rows", u, n)
		}
	}
}

func luaCases(t *testing.T) (string, []string) {
	var d struct {
		Cases []map[string]any `json:"cases"`
	}
	readJSON(t, spec+"fixtures/yazi/harness/cases.json", &d)
	var lua func(v any) string
	lua = func(v any) string {
		switch x := v.(type) {
		case map[string]any:
			var parts []string
			for k, e := range x {
				parts = append(parts, "["+strconv.Quote(k)+"]="+lua(e))
			}
			return "{" + strings.Join(parts, ",") + "}"
		case []any:
			var parts []string
			for _, e := range x {
				parts = append(parts, lua(e))
			}
			return "{" + strings.Join(parts, ",") + "}"
		case string:
			return strconv.Quote(x)
		case bool:
			return strconv.FormatBool(x)
		case nil:
			return "nil"
		case float64:
			return strconv.FormatFloat(x, 'f', -1, 64)
		}
		return "nil"
	}
	var entries, ids []string
	for _, c := range d.Cases {
		ids = append(ids, c["id"].(string))
		entries = append(entries, "["+strconv.Quote(c["id"].(string))+"]="+lua(c))
	}
	return "return {" + strings.Join(entries, ",") + "}", ids
}

func TestPluginsRunUnderTheStubHarness(t *testing.T) {
	luaBin, err := exec.LookPath("lua5.4")
	if err != nil {
		t.Skip("lua5.4 is not installed (it is part of the gate image)")
	}
	src, _ := luaCases(t)
	casesFile := filepath.Join(t.TempDir(), "cases.lua")
	_ = os.WriteFile(casesFile, []byte(src), 0o644)
	var d struct {
		Cases []struct {
			ID          string   `json:"id"`
			Plugin      string   `json:"plugin"`
			ExpectCalls []string `json:"expectCalls"`
			ExpectFlag  string   `json:"expectFlagFile"`
		} `json:"cases"`
	}
	readJSON(t, spec+"fixtures/yazi/harness/cases.json", &d)
	run, _ := filepath.Abs(spec + "fixtures/yazi/harness/run.lua")
	assets, _ := filepath.Abs(share + "yazi")
	for _, c := range d.Cases {
		out, err := exec.Command(luaBin, run, assets, c.Plugin, casesFile, c.ID).CombinedOutput()
		if err != nil {
			t.Errorf("%s: %v: %s", c.ID, err, out)
			continue
		}
		var calls []string
		for _, l := range strings.Split(strings.TrimRight(string(out), "\n"), "\n") {
			calls = append(calls, strings.ReplaceAll(l, "\t", " "))
		}
		if c.ExpectCalls != nil && !reflect.DeepEqual(calls, c.ExpectCalls) {
			t.Errorf("%s: calls %q want %q", c.ID, calls, c.ExpectCalls)
		}
		if c.ExpectFlag != "" && !regexp.MustCompile(`io\.open \S*/`+c.ExpectFlag+` w`).MatchString(strings.Join(calls, "\n")) {
			t.Errorf("%s: no write of the flag file %s in %q", c.ID, c.ExpectFlag, calls)
		}
	}
}

func TestComposeAssetsEqualTheRecipeFixtures(t *testing.T) {
	for asset, fixture := range map[string]string{"compose/latex-preview.compose.json": "compose-loopback.json", "compose/latex-preview-forward.compose.json": "compose-forward-port.json"} {
		a, _ := os.ReadFile(share + asset)
		f, _ := os.ReadFile(spec + "fixtures/recipes/" + fixture)
		if string(a) != string(f) {
			t.Errorf("%s differs from fixtures/recipes/%s", asset, fixture)
		}
	}
}

// vimEval sources aibox.vim in an ex-mode Vim with the given XDG_CONFIG_HOME and returns the values of the
// expressions, one per line.
func vimEval(t *testing.T, xdg string, pre string, exprs ...string) []string {
	t.Helper()
	vimBin, err := exec.LookPath("vim")
	if err != nil {
		t.Skip("vim is not installed (it is part of the gate image)")
	}
	dir := t.TempDir()
	script := filepath.Join(dir, "run.vim")
	out := filepath.Join(dir, "out.txt")
	vimfile, _ := filepath.Abs(share + "vim/aibox.vim")
	var b strings.Builder
	b.WriteString(pre + "\nsource " + vimfile + "\nlet s:o = []\n")
	for _, e := range exprs {
		b.WriteString("call add(s:o, string(" + e + "))\n")
	}
	b.WriteString("call writefile(s:o, '" + out + "')\nqall!\n")
	_ = os.WriteFile(script, []byte(b.String()), 0o644)
	cmd := exec.Command(vimBin, "-es", "-N", "-u", "NONE", "-i", "NONE", "-S", script)
	cmd.Env = []string{"HOME=" + dir, "XDG_CONFIG_HOME=" + xdg, "TERM=xterm", "PATH=" + os.Getenv("PATH")}
	if b, err := cmd.CombinedOutput(); err != nil {
		t.Fatalf("vim: %v: %s", err, b)
	}
	data, err := os.ReadFile(out)
	if err != nil {
		t.Fatal(err)
	}
	return strings.Split(strings.TrimRight(string(data), "\n"), "\n")
}

func TestVimBackgroundEqualsTheGolden(t *testing.T) {
	var in struct {
		Cases []struct {
			ID            string  `json:"id"`
			SelectionJSON *string `json:"selectionJson"`
		} `json:"cases"`
	}
	readJSON(t, spec+"fixtures/vim/background-cases.json", &in)
	var golden map[string]string
	readJSON(t, spec+"fixtures/vim/background-cases.golden.json", &golden)
	for _, c := range in.Cases {
		xdg := t.TempDir()
		if c.SelectionJSON != nil {
			p := filepath.Join(xdg, "aibox/generated/current/theme")
			_ = os.MkdirAll(p, 0o755)
			_ = os.WriteFile(filepath.Join(p, "selection.json"), []byte(*c.SelectionJSON), 0o644)
		}
		got := vimEval(t, xdg, "", "&background", "exists('g:colors_name')")
		if got[0] != "'"+golden[c.ID]+"'" || got[1] != "0" {
			t.Errorf("%s: %v want %s", c.ID, got, golden[c.ID])
		}
	}
}

func TestVimSettingsAndExclusions(t *testing.T) {
	var v struct {
		Vim struct {
			Settings [][]any `json:"settings"`
		} `json:"vim"`
	}
	readJSON(t, spec+"interfaces.json", &v)
	var exprs []string
	var want []string
	for _, s := range v.Vim.Settings {
		name := s[0].(string)
		if name == "nocompatible" || strings.HasPrefix(name, "t_") {
			continue
		}
		exprs = append(exprs, "&"+name)
		switch x := s[1].(type) {
		case bool:
			if x {
				want = append(want, "1")
			} else {
				want = append(want, "0")
			}
		case float64:
			want = append(want, strconv.Itoa(int(x)))
		case string:
			want = append(want, "'"+x+"'")
		}
	}
	got := vimEval(t, t.TempDir(), "", exprs...)
	for i, e := range exprs {
		if strings.HasPrefix(want[i], "'~/") && strings.HasSuffix(got[i], want[i][2:]) {
			continue // Vim expands ~ in undodir
		}
		if got[i] != want[i] {
			t.Errorf("%s = %s, want %s", e, got[i], want[i])
		}
	}
	text, _ := os.ReadFile(share + "vim/aibox.vim")
	for _, bad := range []string{"colorscheme", "/root", "set background"} {
		if strings.Contains(string(text), bad) {
			t.Errorf("aibox.vim contains %q", bad)
		}
	}
	if n := strings.Count(string(text), "background"); n < 1 {
		t.Error("no background line")
	}
	// a user vimrc read afterwards wins
	got = vimEval(t, t.TempDir(), "", "&tabstop")
	if got[0] != "4" {
		t.Errorf("tabstop %v", got)
	}
}
