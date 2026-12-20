package settings

import (
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"testing"
)

// CFG-045 (settings-and-logging@v2): every AIBOX_ name that a Feature or a
// generated file places in the environment of a tmux server, a pane or a user
// shell is an env name, AIBOX_ENV_FILE or registered. The scan reads the
// sources of the Features and of the generators and looks at the lines that
// export, set or pass a name; a name that only a script reads or sets as a
// shell variable is not in the environment and is not scanned.
var (
	aiboxName      = regexp.MustCompile(`AIBOX_[A-Z0-9_]*[A-Z0-9_]`)
	placesInEnv    = regexp.MustCompile(`\bexport\b|let \$|putenv|:env\(|\bdeclare -x\b|set-environment|setenv|Setenv|\bENV\b|"AIBOX_[A-Z0-9_]+="|\bnew-session\b.*-e |\bnew-window\b.*-e `)
	envPlacerTypes = map[string]bool{".sh": true, ".tmpl": true, ".conf": true, ".go": true, ".json": true, ".yml": true, ".yaml": true, ".lua": true, ".vim": true}
)

// themeSet finds the names that env.sh passes to __aibox_theme_set: the helper places AIBOX_THEME_LAST_<NAME> in the environment, a name that
// is built at run time and that no line of a source spells out.
var themeSet = regexp.MustCompile(`__aibox_theme_set ([A-Z][A-Z0-9_]*)`)

func scanEnvironmentNames(root string, files []string) map[string][]string {
	found := map[string][]string{}
	for _, file := range files {
		contents, err := os.ReadFile(filepath.Join(root, file))
		if err != nil {
			continue
		}
		inEnvObject := false // a JSON containerEnv or remoteEnv object: every member of it is placed in the environment
		yamlEnvIndent := -1  // a YAML `environment:` block (Compose): every member of it is placed in the environment of the service
		for number, line := range strings.Split(string(contents), "\n") {
			where := file + ":" + itoa(number+1)
			if filepath.Ext(file) == ".json" {
				trimmed := strings.TrimSpace(line)
				switch {
				case regexp.MustCompile(`"(containerEnv|remoteEnv)"\s*:\s*\{\s*$`).MatchString(trimmed):
					inEnvObject = true
					continue
				case inEnvObject && strings.HasPrefix(trimmed, "}"):
					inEnvObject = false
				case inEnvObject:
					for _, name := range aiboxName.FindAllString(line, -1) {
						found[name] = append(found[name], where)
					}
					continue
				}
			}
			if ext := filepath.Ext(file); ext == ".yml" || ext == ".yaml" {
				indent := len(line) - len(strings.TrimLeft(line, " "))
				trimmed := strings.TrimSpace(line)
				if yamlEnvIndent >= 0 && trimmed != "" && indent <= yamlEnvIndent {
					yamlEnvIndent = -1
				}
				if yamlEnvIndent >= 0 {
					for _, name := range aiboxName.FindAllString(line, -1) {
						found[name] = append(found[name], where)
					}
					continue
				}
				if trimmed == "environment:" {
					yamlEnvIndent = indent
				}
				continue
			}
			for _, m := range themeSet.FindAllStringSubmatch(line, -1) {
				found["AIBOX_THEME_LAST_"+m[1]] = append(found["AIBOX_THEME_LAST_"+m[1]], where)
			}
			if !placesInEnv.MatchString(line) || strings.HasPrefix(strings.TrimSpace(line), "#") {
				continue
			}
			for _, name := range aiboxName.FindAllString(line, -1) {
				found[name] = append(found[name], where)
			}
		}
	}
	return found
}

func itoa(n int) string {
	digits := ""
	for ; n > 0; n /= 10 {
		digits = string(rune('0'+n%10)) + digits
	}
	if digits == "" {
		return "0"
	}
	return digits
}

func isEnvName(name string) bool {
	if name == "AIBOX_ENV_FILE" {
		return true
	}
	if _, ok := lookupEnv(name); ok {
		return true
	}
	return registered(name)
}

func unregisteredNames(found map[string][]string) []string {
	var bad []string
	for name, where := range found {
		if !isEnvName(name) {
			bad = append(bad, name+" ("+strings.Join(where, ", ")+")")
		}
	}
	sort.Strings(bad)
	return bad
}

func TestCFG045EveryExportedNameIsRegistered(t *testing.T) {
	root := "../.."
	var files []string
	for _, dir := range []string{"features/src", "internal/theme", "internal/terminal", "cmd/aibox-tmux", "cmd/aibox-theme", "cmd/aibox-agent-signal",
		"internal/preview", "internal/tex", "internal/pdfserver", "internal/previewcopy", "cmd/aibox-preview", "cmd/aibox-tex", "cmd/aibox-copy", "cmd/aibox-pdf-server", "examples/preview"} {
		_ = filepath.WalkDir(filepath.Join(root, dir), func(path string, entry fs.DirEntry, err error) error {
			if err != nil || entry.IsDir() {
				return nil
			}
			name := entry.Name()
			// Tests and test seams set AIBOX_TEST_* names for the test binary only.
			if strings.HasSuffix(name, "_test.go") || strings.Contains(path, "/testdata/") || strings.Contains(path, "/node_modules/") {
				return nil
			}
			if envPlacerTypes[filepath.Ext(name)] {
				rel, _ := filepath.Rel(root, path)
				files = append(files, rel)
			}
			return nil
		})
	}
	found := scanEnvironmentNames(root, files)
	// The scan must see the names that the themed workspace sets: a scan that finds nothing proves nothing.
	for _, want := range []string{"AIBOX_THEME_ID", "AIBOX_FZF_BASE", "AIBOX_THEME_LNAV", "AIBOX_THEME_LAST_EZA_COLORS", "AIBOX_ERROR_SGR", "AIBOX_TMUX_SESSION"} {
		if len(found[want]) == 0 {
			t.Errorf("the scan did not find %s: the scanner is blind", want)
		}
	}
	if bad := unregisteredNames(found); len(bad) > 0 {
		t.Fatalf("CFG-045: names placed in the environment but neither an env name nor registered:\n%s", strings.Join(bad, "\n"))
	}
}

func TestCFG045ScannerCatchesAnUnregisteredName(t *testing.T) {
	dir := t.TempDir()
	if err := os.WriteFile(filepath.Join(dir, "x.sh"), []byte("export AIBOX_THEMES_ID=1\nexport AIBOX_THEME_ID=1\nset-environment -g AIBOX_FZF_BASES x\nexport AIBOX_FZF_BASE\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	bad := unregisteredNames(scanEnvironmentNames(dir, []string{"x.sh"}))
	if len(bad) != 2 || !strings.HasPrefix(bad[0], "AIBOX_FZF_BASES") || !strings.HasPrefix(bad[1], "AIBOX_THEMES_ID") {
		t.Fatalf("got %v", bad)
	}
}

// Minor 5: a JSON containerEnv member and the names that __aibox_theme_set builds are seen by the scan.
func TestCFG045ScannerSeesContainerEnvAndBuiltNames(t *testing.T) {
	dir := t.TempDir()
	json := "{\n  \"id\": \"x\",\n  \"containerEnv\": {\n    \"AIBOX_THEMES_ID\": \"1\",\n    \"AIBOX_THEME_ID\": \"2\"\n  },\n  \"AIBOX_NOT_PLACED\": \"x\"\n}\n"
	if err := os.WriteFile(filepath.Join(dir, "f.json"), []byte(json), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, "e.sh"), []byte("__aibox_theme_set EZA_COLORS x\n__aibox_theme_set LESS_TERMCAP_me y\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	found := scanEnvironmentNames(dir, []string{"f.json", "e.sh"})
	if bad := unregisteredNames(found); len(bad) != 1 || !strings.HasPrefix(bad[0], "AIBOX_THEMES_ID (f.json:4)") {
		t.Fatalf("exactly the unregistered JSON containerEnv member must be found: %v", bad)
	}
	if len(found["AIBOX_NOT_PLACED"]) != 0 || len(found["AIBOX_THEME_LAST_EZA_COLORS"]) != 1 || len(found["AIBOX_THEME_ID"]) != 1 {
		t.Fatalf("scan result %v", found)
	}
}

func TestJCFG25ThemedWorkspaceEnvironment(t *testing.T) {
	// J-CFG-25 (a): the environment that the themed workspace creates takes part in no layer.
	w := newWorld(t)
	for name, value := range map[string]string{"AIBOX_THEME_ID": "nord", "AIBOX_THEME_LNAV": "/x", "AIBOX_THEME_LAST_EZA_COLORS": "x",
		"AIBOX_THEME_INIT_DONE": "1", "AIBOX_THEME_AUTOLOAD": "0", "AIBOX_FZF_BASE": "x"} {
		w.env[name] = value
	}
	if resolved := w.mustResolve(); len(resolved.LayersSet) != 0 {
		t.Fatalf("registered names took part: %v", resolved.LayersSet)
	}
	// (c), (d): near misses stay unknown.
	for _, name := range []string{"AIBOX_THEMES_ID", "AIBOX_FZF_BASES"} {
		w = newWorld(t)
		w.env[name] = "x"
		w.mustReject(UnknownEnvironmentName)
	}
}

// V1-13: the environments that the preview Feature creates (its installer and package, the Yazi and Vim files, the four executables and
// their sandbox, the example workspace and its Compose service) place no AIBOX_ name in any environment, so aibox runs in all of them. A name
// that a later change adds must be registered (settings-and-logging@v2) or this test fails.
func TestCFG045PreviewFeatureEnvironmentsHoldNoUnregisteredName(t *testing.T) {
	root := "../.."
	var files []string
	for _, dir := range []string{"features/src/workspace/preview", "internal/preview", "internal/tex", "internal/pdfserver", "internal/previewcopy",
		"cmd/aibox-preview", "cmd/aibox-tex", "cmd/aibox-copy", "cmd/aibox-pdf-server", "examples/preview"} {
		_ = filepath.WalkDir(filepath.Join(root, dir), func(path string, entry fs.DirEntry, err error) error {
			if err != nil || entry.IsDir() || strings.HasSuffix(entry.Name(), "_test.go") || !envPlacerTypes[filepath.Ext(entry.Name())] {
				return nil
			}
			rel, _ := filepath.Rel(root, path)
			files = append(files, rel)
			return nil
		})
	}
	if len(files) < 20 {
		t.Fatalf("the scan sees only %d files of the preview areas: it is blind", len(files))
	}
	if bad := unregisteredNames(scanEnvironmentNames(root, files)); len(bad) > 0 {
		t.Fatalf("CFG-045: the preview Feature places names that are neither env names nor registered:\n%s", strings.Join(bad, "\n"))
	}
}

// The scan reads the kinds of file that the preview Feature ships: a Compose `environment:` block, Vim `let $NAME`, Lua `setenv`.
func TestCFG045ScannerSeesComposeVimAndLua(t *testing.T) {
	dir := t.TempDir()
	write := func(name, text string) {
		t.Helper()
		if err := os.WriteFile(filepath.Join(dir, name), []byte(text), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	write("c.yml", "services:\n  a:\n    image: x\n    environment:\n      - AIBOX_PREVIEWS_X=1\n      AIBOX_THEME_ID: 2\n    command: [AIBOX_NOT_PLACED]\n")
	write("v.vim", "let $AIBOX_VIMS_Y = '1'\nlet s:x = 'AIBOX_NOT_PLACED'\n")
	write("l.lua", "os.setenv(\"AIBOX_LUAS_Z\", \"1\")\n")
	found := scanEnvironmentNames(dir, []string{"c.yml", "v.vim", "l.lua"})
	bad := unregisteredNames(found)
	if len(bad) != 3 || !strings.HasPrefix(bad[0], "AIBOX_LUAS_Z") || !strings.HasPrefix(bad[1], "AIBOX_PREVIEWS_X") || !strings.HasPrefix(bad[2], "AIBOX_VIMS_Y") {
		t.Fatalf("the scan must find exactly the three unregistered names: %v", bad)
	}
	if len(found["AIBOX_NOT_PLACED"]) != 0 {
		t.Fatalf("names that are not placed in an environment must not be found: %v", found)
	}
}
