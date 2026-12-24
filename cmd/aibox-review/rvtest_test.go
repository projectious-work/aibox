//go:build rvtest

package main

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/projectious-work/aibox/internal/review"
	"github.com/projectious-work/aibox/internal/review/reviewtest"
)

const canary = "AIBOX-CANARY-0123456789abcdef0123456789abcdef"

// recorder is a fake tool: it appends its argv and the names (never the values) of its environment to a record file.
func recorder(record string) string {
	return "#!/bin/sh\n{ echo \"argv: $0 $*\"; env | sed 's/=.*//' | sort | sed 's/^/env: /'; } >> " + record + "\nexit ${FAKE_EXIT:-0}\n"
}

func TestRenderGoldensThroughTheCommand(t *testing.T) {
	var in struct {
		Cases []struct {
			ID    string
			Input review.RenderInput
		}
	}
	reviewtest.Load(t, "fixtures/theme/inputs.json", &in)
	for _, c := range in.Cases {
		e := newEnv(t)
		if c.Input.Delta {
			e.sys("/usr/local/bin/delta", "#!/bin/sh\n")
		}
		if c.Input.Theme != nil {
			rec := map[string]any{"schemaVersion": "aibox.theme-selection/v1", "id": c.Input.Theme.ID, "family": c.Input.Theme.Family, "mode": c.Input.Theme.EffectiveMode,
				"effectiveMode": c.Input.Theme.EffectiveMode, "modeSource": "configured", "variant": nil, "variantApplied": false, "from": "settings", "prompt": "default",
				"promptFontClass": "ascii", "emphasis": "standard", "emphasisRaised": false, "emphasisOverrides": map[string]any{},
				"signals": map[string]any{"colorfgbg": nil, "noColor": c.Input.NoColor, "italic": nil}}
			if c.ID == "r07-emphasis-none" {
				rec["emphasis"] = "none"
			}
			data, _ := json.Marshal(rec)
			e.writeFile(filepath.Join(e.home, ".config", "aibox", "generated", "current", "theme", "selection.json"), string(data))
		}
		if code := e.run("render", "--format", "json"); code != 0 {
			t.Fatalf("%s: exit %d %s", c.ID, code, e.errb.String())
		}
		o := e.json()
		manifest, _ := os.ReadFile(filepath.Join("..", "..", "docs", "specs", "workspace-review", "v3", "fixtures", "render", c.ID, "manifest.json"))
		var want review.Manifest
		_ = json.Unmarshal(manifest, &want)
		if o["generationId"] != want.GenerationID || o["changed"] != true {
			t.Errorf("%s: %v want %s", c.ID, o, want.GenerationID)
		}
		for _, name := range []string{"gitconfig", "lazygit.yml", "gh-dash.yml", "manifest.json"} {
			got, err := os.ReadFile(filepath.Join(e.home, ".config", "aibox", "review", "current", name))
			if err != nil {
				t.Fatal(err)
			}
			w, _ := os.ReadFile(reviewtest.Spec(filepath.Join("fixtures/render", c.ID, name)))
			if string(got) != string(w) {
				t.Errorf("%s/%s differs from the golden", c.ID, name)
			}
		}
		// a second run changes nothing and keeps the id (RV-088)
		e.run("render", "--format", "json")
		if o := e.json(); o["changed"] != false || o["generationId"] != want.GenerationID {
			t.Errorf("%s: second render %v", c.ID, o)
		}
		if e.run("render"); strings.TrimSpace(e.out.String()) != want.GenerationID+" unchanged" {
			t.Errorf("%s: text form %q", c.ID, e.out.String())
		}
	}
}

func TestRenderRefusesInvalidRecordsAndUnsafeTargets(t *testing.T) {
	e := newEnv(t)
	sel := filepath.Join(e.home, ".config", "aibox", "generated", "current", "theme", "selection.json")
	e.writeFile(sel, `{"id":"gruvbox-dark"}`)
	if code := e.run("render", "--format", "json"); code != 3 || e.json()["error"] != "invalid_input" {
		t.Errorf("invalid record: %d %s", code, e.out.String())
	}
	if _, err := os.Lstat(filepath.Join(e.home, ".config", "aibox", "review")); err == nil {
		t.Error("an invalid record changed the render directory")
	}
	// unknown id with an otherwise valid record renders neutral and doctor reports theme_unknown
	rec := map[string]any{"schemaVersion": "aibox.theme-selection/v1", "id": "no-such-theme", "family": "gruvbox", "mode": "dark", "effectiveMode": "dark", "modeSource": "configured",
		"variant": nil, "variantApplied": false, "from": "settings", "prompt": "default", "promptFontClass": "ascii", "emphasis": "standard", "emphasisRaised": false,
		"emphasisOverrides": map[string]any{}, "signals": map[string]any{"colorfgbg": nil, "noColor": false, "italic": nil}}
	data, _ := json.Marshal(rec)
	e.writeFile(sel, string(data))
	if code := e.run("render", "--format", "json"); code != 0 || e.json()["themeSource"] != "neutral" {
		t.Fatalf("unknown id: %d %s", code, e.out.String())
	}
	e.run("doctor", "--format", "json")
	found := false
	for _, f := range e.json()["findings"].([]any) {
		found = found || f.(map[string]any)["code"] == "theme_unknown"
	}
	if !found {
		t.Error("doctor does not report theme_unknown")
	}
	// unsafe states
	base := filepath.Join(e.home, ".config", "aibox", "review")
	foreign := filepath.Join(e.root, "foreign")
	_ = os.MkdirAll(foreign, 0o755)
	_ = os.Remove(filepath.Join(base, "current"))
	_ = os.Symlink(foreign, filepath.Join(base, "current"))
	if code := e.run("render", "--format", "json"); code != 3 || e.json()["error"] != "target_not_owned" {
		t.Errorf("foreign link: %d %s", code, e.out.String())
	}
	_ = os.Remove(filepath.Join(base, "current"))
	if err := os.Chmod(base, 0o775); err != nil {
		t.Fatal(err)
	}
	if code := e.run("render", "--format", "json"); code != 3 || e.json()["error"] != "target_not_owned" {
		t.Errorf("group-writable directory: %d %s", code, e.out.String())
	}
	_ = os.Chmod(base, 0o755)
	if code := e.run("render"); code != 0 {
		t.Fatalf("%d", code)
	}
	// a generation directory that does not match its manifest
	cur, _ := os.Readlink(filepath.Join(base, "current"))
	if err := os.WriteFile(filepath.Join(base, cur, "gitconfig"), []byte("tampered\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if code := e.run("render", "--format", "json"); code != 3 || e.json()["error"] != "target_not_owned" {
		t.Errorf("tampered generation: %d %s", code, e.out.String())
	}
}

func TestRenderCrashLeftoversAndRetention(t *testing.T) {
	e := newEnv(t)
	base := filepath.Join(e.home, ".config", "aibox", "review")
	_ = os.MkdirAll(filepath.Join(base, ".staging-abc"), 0o700)
	_ = os.WriteFile(filepath.Join(base, ".staging-abc", "gitconfig"), []byte("x"), 0o600)
	_ = os.Symlink("deadbeefdead", filepath.Join(base, ".current-abc"))
	if code := e.run("render"); code != 0 {
		t.Fatal(code)
	}
	for _, n := range []string{".staging-abc", ".current-abc"} {
		if _, err := os.Lstat(filepath.Join(base, n)); err == nil {
			t.Errorf("%s was not removed", n)
		}
	}
	// three generations: the new and the previous stay
	deltaPath := e.sys("/usr/local/bin/delta", "#!/bin/sh\n")
	e.run("render") // with delta
	_ = os.Remove(deltaPath)
	e.run("render") // without again: equals the first
	entries, _ := os.ReadDir(base)
	gens := 0
	for _, en := range entries {
		if genIDRe.MatchString(en.Name()) {
			gens++
		}
	}
	if gens > 2 {
		t.Errorf("%d generations remain", gens)
	}
	// --if-stale does nothing when nothing changed and renders when an input changed
	e.run("render", "--if-stale", "--format", "json")
	if e.json()["changed"] != false {
		t.Error("if-stale changed")
	}
	e.sys("/usr/local/bin/delta", "#!/bin/sh\n")
	e.run("render", "--if-stale", "--format", "json")
	if e.json()["changed"] != true {
		t.Error("if-stale did not render after delta appeared")
	}
}

func TestNativeFilesAreNeverTouched(t *testing.T) {
	e := newEnv(t)
	natives := []string{filepath.Join(e.home, ".config", "git", "config"), filepath.Join(e.home, ".config", "lazygit", "config.yml"), filepath.Join(e.home, ".config", "gh-dash", "config.yml"),
		filepath.Join(e.home, ".netrc"), filepath.Join(e.home, ".gitconfig")}
	for _, n := range natives {
		e.writeFile(n, "# native "+canary+"\n")
	}
	before := map[string]string{}
	for _, n := range natives {
		before[n] = treeHash(t, n)
	}
	e.run("render")
	e.run("render", "--if-stale")
	e.run("doctor", "--format", "json")
	if strings.Contains(e.out.String(), canary) {
		t.Error("doctor prints native content")
	}
	e.run("lazygit")
	for _, n := range natives {
		if treeHash(t, n) != before[n] {
			t.Errorf("%s changed", n)
		}
	}
	e.run("doctor", "--format", "json")
	var rep struct {
		NativeOverrides []review.Override
	}
	_ = json.Unmarshal(e.out.Bytes(), &rep)
	want := map[string]string{"gitconfig": "layered", "lazygit": "layered", "gh-dash": "replaces"}
	for _, o := range rep.NativeOverrides {
		if want[o.Consumer] != o.State {
			t.Errorf("%v", o)
		}
	}
}

func TestPagerSelectionAndSideBySide(t *testing.T) {
	e := newEnv(t)
	e.repo("basic", "/x")
	e.tty[1] = true
	record := filepath.Join(e.root, "record")
	e.sys("/usr/local/bin/delta", recorder(record))
	e.run("render") // the generated gitconfig exists
	if code := e.run("diff"); code != 0 {
		t.Fatal(code)
	}
	data, _ := os.ReadFile(record)
	cfg := filepath.Join(e.home, ".config", "aibox", "review", "current", "gitconfig")
	if !strings.Contains(string(data), "argv: ") || !strings.Contains(string(data), "--config "+cfg) {
		t.Errorf("delta argv: %s", data)
	}
	_ = os.Remove(record)
	e.run("diff", "--side-by-side")
	data, _ = os.ReadFile(record)
	if !strings.Contains(string(data), "--features sbs") {
		t.Errorf("side by side: %s", data)
	}
	// the environment of delta is an allowlist
	for _, banned := range []string{"env: GIT_PAGER", "env: PAGER", "env: DELTA_PAGER", "env: LESSOPEN", "env: TMUX", "env: GIT_DIR"} {
		if strings.Contains(string(data), banned) {
			t.Errorf("delta received %s", banned)
		}
	}
	// without delta the fallback is less -FRX, or none; --side-by-side prints the notice
	_ = os.Remove(filepath.Join(e.root, "sys", "usr", "local", "bin", "delta"))
	e.run("diff", "--side-by-side")
	if !strings.Contains(e.errb.String(), "delta_absent") {
		t.Errorf("no notice: %q", e.errb.String())
	}
	// a pipe passes the git output unchanged
	e.tty[1] = false
	e.sys("/usr/local/bin/delta", recorder(record))
	_ = os.Remove(record)
	e.run("diff")
	if _, err := os.Stat(record); err == nil {
		t.Error("the pager ran for a pipe")
	}
	if !strings.HasPrefix(e.out.String(), "diff --git") {
		t.Errorf("not plain git output: %q", e.out.String())
	}
}

func TestDeltaWithoutGeneratedConfigUsesNoGitconfig(t *testing.T) {
	e := newEnv(t)
	e.repo("basic", "/x")
	e.tty[1] = true
	record := filepath.Join(e.root, "record")
	e.sys("/usr/local/bin/delta", recorder(record))
	e.run("diff")
	data, _ := os.ReadFile(record)
	if !strings.Contains(string(data), "--no-gitconfig") {
		t.Errorf("%s", data)
	}
}

func dashEnv(t *testing.T) (*env, string) {
	e := newEnv(t)
	record := filepath.Join(e.root, "dashrecord")
	e.sys("/usr/local/lib/aibox/review/gh-dash", recorder(record))
	e.vars["GH_TOKEN"] = canary
	e.vars["BROWSER"] = "evil"
	e.vars["GH_DASH_CONFIG"] = "/evil"
	e.vars["XDG_STATE_HOME"] = filepath.Join(e.home, "state")
	e.repo("basic", "/x")
	return e, record
}

func answer(e *env, text string) {
	f := filepath.Join(e.root, "answer")
	_ = os.WriteFile(f, []byte(text), 0o644)
	e.vars["AIBOX_TEST_RV_ANSWER_FILE"] = f
}

func TestDashStartsOnlyAfterYes(t *testing.T) {
	for _, tc := range []struct {
		input  string
		start  bool
		reason string
	}{{"yes\n", true, ""}, {"yes\r\n", true, ""}, {"y\n", false, "answer_not_yes"}, {"YES\n", false, "answer_not_yes"}, {"\n", false, "answer_not_yes"}, {"", false, "eof"}, {"yes", false, "eof"}, {"yes please\n", false, "answer_not_yes"}} {
		e, record := dashEnv(t)
		answer(e, tc.input)
		code := e.run("dash")
		_, started := os.Stat(record)
		if tc.start {
			if code != 0 || started != nil {
				t.Errorf("%q: exit %d, started %v, stderr %s", tc.input, code, started, e.errb.String())
			}
			data, _ := os.ReadFile(record)
			if strings.Count(string(data), "argv:") != 1 {
				t.Errorf("started more than once: %s", data)
			}
			gen := filepath.Join(e.home, ".config", "aibox", "review", "current", "gh-dash.yml")
			if !strings.Contains(string(data), "--config "+gen) {
				t.Errorf("config: %s", data)
			}
			for _, v := range []string{"env: BROWSER", "env: GH_DASH_CONFIG"} {
				if strings.Contains(string(data), v) {
					t.Errorf("gh-dash received %s", v)
				}
			}
			if !strings.Contains(string(data), "env: GH_NO_UPDATE_NOTIFIER") || !strings.Contains(string(data), "env: GH_TOKEN") {
				t.Errorf("environment: %s", data)
			}
			if strings.Contains(e.errb.String()+e.out.String(), canary) {
				t.Error("the canary is printed")
			}
			if !strings.Contains(e.errb.String(), "Credential kinds visible: env_token_variable.") || !strings.Contains(e.errb.String(), "Type \"yes\" to start gh-dash") {
				t.Errorf("prompt: %q", e.errb.String())
			}
			continue
		}
		if code != 3 || started == nil {
			t.Errorf("%q: exit %d, started %v", tc.input, code, started)
		}
		if !strings.Contains(e.errb.String(), "write_not_authorized") && !strings.Contains(e.errb.String(), tc.reason) {
			t.Errorf("%q: message %q", tc.input, e.errb.String())
		}
	}
}

func TestDashExitCodeAndNativeConfig(t *testing.T) {
	e, _ := dashEnv(t)
	e.vars["FAKE_EXIT"] = "7"
	answer(e, "yes\n")
	native := filepath.Join(e.home, ".config", "gh-dash", "config.yml")
	e.writeFile(native, "native\n")
	record := filepath.Join(e.root, "dashrecord")
	if code := e.run("dash", "--", "--foo"); code != 7 {
		t.Errorf("exit code %d, want 7", code)
	}
	data, _ := os.ReadFile(record)
	if !strings.Contains(string(data), "--config "+native+" --foo") {
		t.Errorf("%s", data)
	}
}

func TestDashRefusals(t *testing.T) {
	e, record := dashEnv(t)
	answer(e, "yes\n")
	for _, args := range [][]string{{"dash", "--", "--debug"}, {"dash", "--", "--config", "x"}, {"dash", "--", "-c", "x"}, {"dash", "extra"}} {
		if code := e.run(args...); code != 2 {
			t.Errorf("%v: exit %d", args, code)
		}
	}
	// no credential
	delete(e.vars, "GH_TOKEN")
	if code := e.run("dash"); code != 3 || !strings.Contains(e.errb.String(), "web --pr") {
		t.Errorf("no credential: %d %q", code, e.errb.String())
	}
	e.run("dash", "--format", "json") // unknown option for dash
	// missing tool
	e.vars["GH_TOKEN"] = canary
	_ = os.Remove(filepath.Join(e.root, "sys", "usr", "local", "lib", "aibox", "review", "gh-dash"))
	if code := e.run("dash"); code != 4 {
		t.Errorf("missing tool: %d", code)
	}
	if _, err := os.Stat(record); err == nil {
		t.Error("gh-dash started")
	}
	// no terminal and no seam: refused with no_tty
	e2, record2 := dashEnv(t)
	if code := e2.run("dash"); code != 3 || !strings.Contains(e2.errb.String(), "no_tty") {
		t.Errorf("no tty: %d %q", code, e2.errb.String())
	}
	if _, err := os.Stat(record2); err == nil {
		t.Error("gh-dash started without a terminal")
	}
}

func TestDashLogHoldsNoCredential(t *testing.T) {
	e, _ := dashEnv(t)
	answer(e, "no\n")
	e.run("dash")
	answer(e, "yes\n")
	e.run("dash")
	log, err := os.ReadFile(filepath.Join(e.home, "state", "aibox", "logs", "review.log"))
	if err != nil {
		t.Fatal(err)
	}
	var lines []string
	for _, l := range strings.Split(strings.TrimSpace(string(log)), "\n") {
		if strings.Contains(l, "review.dash_") {
			lines = append(lines, l)
		}
	}
	if len(lines) != 2 || !strings.Contains(lines[0], "review.dash_refused") || !strings.Contains(lines[1], "review.dash_acknowledged") {
		t.Fatalf("%s", log)
	}
	if strings.Contains(string(log), canary) {
		t.Error("the log holds the canary")
	}
	for _, l := range lines {
		var ev map[string]any
		if err := json.Unmarshal([]byte(l), &ev); err != nil || ev["component"] != "aibox-review" || ev["requestId"] != "review:4242" {
			t.Errorf("%s", l)
		}
	}
	st, _ := os.Stat(filepath.Join(e.home, "state", "aibox", "logs", "review.log"))
	if st.Mode().Perm() != 0o600 {
		t.Errorf("mode %v", st.Mode())
	}
}

func TestLazygitChildGetsTheHookValue(t *testing.T) {
	e := newEnv(t)
	record := filepath.Join(e.root, "lgrecord")
	e.sys("/usr/local/bin/lazygit", recorder(record))
	e.repo("basic", "/x")
	if code := e.run("lazygit", "--", "-p", "x"); code != 0 {
		t.Fatalf("%d %s", code, e.errb.String())
	}
	data, _ := os.ReadFile(record)
	if !strings.Contains(string(data), "-p x") || !strings.Contains(string(data), "env: LG_CONFIG_FILE") || !strings.Contains(string(data), "env: GH_TOKEN") == (e.vars["GH_TOKEN"] != "") {
		t.Errorf("%s", data)
	}
	// the render ran first, so the generated file exists; no native file exists: only the generated file is listed (RV-126)
	gen := filepath.Join(e.home, ".config", "aibox", "review", "current", "lazygit.yml")
	lgrec := filepath.Join(e.root, "lgvalue")
	e.sys("/usr/local/bin/lazygit", "#!/bin/sh\nprintf 'LG=%s\\n' \"${LG_CONFIG_FILE-UNSET}\" >> "+lgrec+"\n")
	if code := e.run("lazygit"); code != 0 {
		t.Fatalf("%d %s", code, e.errb.String())
	}
	if got, _ := os.ReadFile(lgrec); string(got) != "LG="+gen+"\n" {
		t.Errorf("the child is not given the generated file alone: %q", got)
	}
	native := filepath.Join(e.vars["XDG_CONFIG_HOME"], "lazygit", "config.yml")
	if got := LGConfigValue(e.home, e.vars["XDG_CONFIG_HOME"]); got != gen {
		t.Errorf("native absent: %q", got)
	}
	e.writeFile(native, "# native\n")
	if got := LGConfigValue(e.home, e.vars["XDG_CONFIG_HOME"]); got != gen+","+native {
		t.Errorf("native present: %q", got)
	}
	if err := os.Remove(native); err != nil {
		t.Fatal(err)
	}
	for name, make := range map[string]func() error{
		"directory": func() error { return os.MkdirAll(native, 0o755) },
		"dangling": func() error {
			_ = os.MkdirAll(filepath.Dir(native), 0o755)
			return os.Symlink(filepath.Join(e.root, "nowhere"), native)
		},
	} {
		_ = os.RemoveAll(native)
		if err := make(); err != nil {
			t.Fatal(err)
		}
		if got := LGConfigValue(e.home, e.vars["XDG_CONFIG_HOME"]); got != gen {
			t.Errorf("native %s: %q", name, got)
		}
	}
	_ = os.RemoveAll(native)
	if err := os.WriteFile(filepath.Join(e.root, "real.yml"), []byte("# x\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(filepath.Join(e.root, "real.yml"), native); err != nil {
		t.Fatal(err)
	}
	if got := LGConfigValue(e.home, e.vars["XDG_CONFIG_HOME"]); got != gen+","+native {
		t.Errorf("link to a regular file: %q", got)
	}
	_ = os.Remove(native)
	if got := LGConfigValue(filepath.Join(e.root, "nohome"), filepath.Join(e.root, "nohome", ".config")); got != "" {
		t.Errorf("neither file: %q", got)
	}
	_ = os.Remove(filepath.Join(e.root, "sys", "usr", "local", "bin", "lazygit"))
	if code := e.run("lazygit"); code != 4 {
		t.Errorf("tool missing: %d", code)
	}
}

func TestDoctorReportsCredentialCategoriesWithoutValues(t *testing.T) {
	e := newEnv(t)
	e.repo("basic", "/x")
	e.vars["GH_TOKEN"] = canary
	e.writeFile(filepath.Join(e.home, ".config", "gh", "hosts.yml"), "oauth_token: "+canary+"\n")
	_ = os.Chmod(filepath.Join(e.home, ".config", "gh", "hosts.yml"), 0)
	e.writeFile(filepath.Join(e.home, ".ssh", "id_ed25519"), canary)
	_ = os.Chmod(filepath.Join(e.home, ".ssh", "id_ed25519"), 0)
	e.writeFile(filepath.Join(e.home, ".netrc"), canary)
	reviewtest.Git(t, e.cwd, "remote", "add", "origin", "https://user:"+canary+"@github.com/o/r.git")
	reviewtest.Git(t, e.cwd, "config", "credential.helper", "!gh auth git-credential")
	if code := e.run("doctor", "--format", "json"); code != 0 {
		t.Fatal(code)
	}
	if strings.Contains(e.out.String(), canary) || strings.Contains(e.errb.String(), canary) {
		t.Fatal("the canary is in the output")
	}
	var rep review.Report
	if err := json.Unmarshal(e.out.Bytes(), &rep); err != nil {
		t.Fatal(err)
	}
	var cats []string
	for _, c := range rep.Boundary.Credentials {
		cats = append(cats, c.Category)
	}
	want := []string{"env_token_variable", "gh_hosts_file", "ssh_key_file", "git_credential_helper", "netrc_file", "remote_url_userinfo"}
	if strings.Join(cats, ",") != strings.Join(want, ",") || rep.Boundary.NetworkWritePossible != "yes" || rep.Boundary.ScopeVerified {
		t.Errorf("categories %v", cats)
	}
	if err := reviewtest.ValidateSchema(t, "review-status.schema.json", rep); err != nil {
		t.Error(err)
	}
	e.run("doctor")
	if strings.Contains(e.out.String(), canary) || strings.Contains(e.out.String(), ".ssh") {
		t.Error("the text form prints a value or a path")
	}
	if !strings.Contains(e.out.String(), review.Statements[0].Text) {
		t.Error("the text form lacks the statements")
	}
}

func TestWebHostsFromTmuxAndAliases(t *testing.T) {
	e := newEnv(t)
	e.repo("basic", "/x")
	record := filepath.Join(e.root, "tmuxrecord")
	e.sys("/usr/bin/tmux", "#!/bin/sh\necho \"$*\" >> "+record+"\necho 'github.com ghe.example.org'\n")
	reviewtest.Git(t, e.cwd, "remote", "add", "origin", "git@ghe.example.org:o/r.git")
	if code := e.run("web", "--repo"); code != 0 || strings.TrimSpace(e.out.String()) != "https://ghe.example.org/o/r" {
		t.Fatalf("%d %q %s", code, e.out.String(), e.errb.String())
	}
	data, _ := os.ReadFile(record)
	if strings.TrimSpace(string(data)) != "-S "+e.home+"/.tmux/aibox.sock show-options -gqv @powerkit_plugin_forge_github_hosts" {
		t.Errorf("tmux argv %q", data)
	}
	e.sys("/usr/bin/tmux", "#!/bin/sh\nexit 1\n")
	if code := e.run("web", "--repo"); code != 3 {
		t.Errorf("a host outside the default list: %d", code)
	}
	e.run("doctor", "--format", "json")
	if !strings.Contains(e.out.String(), "github_hosts_default") {
		t.Error("doctor does not report github_hosts_default")
	}
	e.sys("/usr/local/share/aibox/review/feature.json", `{"featureVersion":"1.0.0","sshAliases":"work=github.com","deltaPinned":"0.23.0","ghDashPinned":"4.27.0"}`)
	reviewtest.Git(t, e.cwd, "remote", "set-url", "origin", "git@work:o/r.git")
	if code := e.run("web", "--repo"); code != 0 || strings.TrimSpace(e.out.String()) != "https://github.com/o/r" {
		t.Errorf("alias: %d %q", code, e.out.String())
	}
}
