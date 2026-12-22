package migrate

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// planOfCase computes the plan of a case after change has edited the project and the facts.
func planOfCase(t *testing.T, cid string, change func(e *env)) *Plan {
	t.Helper()
	e := newEnv(t, cid)
	change(e)
	p, perr, err := e.svc.computePlan(e.root, "")
	if err != nil || perr != nil {
		t.Fatalf("plan: %v %v", err, perr)
	}
	return p
}

// appendV0 appends settings to the v0 settings file of a project.
func appendV0(t *testing.T, e *env, settings string) {
	t.Helper()
	f := filepath.Join(e.root, "aibox.toml")
	b, err := os.ReadFile(f)
	if err == nil {
		err = os.WriteFile(f, append(b, []byte("\n"+settings)...), 0o644)
	}
	if err != nil {
		t.Fatal(err)
	}
}

func finding(p *Plan, code, path string) bool {
	for _, f := range p.Findings {
		if f.Code == code && strings.Contains(f.Path, path) {
			return true
		}
	}
	return false
}

// Minor 1: a value of the user that the audio settings replace is reported.
func TestAudioDoesNotReplaceAUserValueSilently(t *testing.T) {
	audio := "[audio]\nenabled = true\n[container.environment]\nPULSE_SERVER = \"tcp:mine:1\"\nAUDIODRIVER = \"alsa\"\n"
	p := planOfCase(t, "c01-minimal", func(e *env) { appendV0(t, e, audio) })
	for _, name := range []string{"PULSE_SERVER", "AUDIODRIVER"} {
		if !finding(p, "conflicting_alias", "container.environment."+name) {
			t.Errorf("%s is replaced silently: %+v", name, p.Findings)
		}
	}
	same := "[audio]\nenabled = true\n[container.environment]\nAUDIODRIVER = \"pulseaudio\"\n"
	if p = planOfCase(t, "c01-minimal", func(e *env) { appendV0(t, e, same) }); finding(p, "conflicting_alias", "container.environment") {
		t.Error("an equal value is reported")
	}
}

// Minor 2: a relative mount source of a moved Compose file cannot be converted exactly.
func TestARelativeVolumeOfAMovedComposeFileIsManual(t *testing.T) {
	settings := "[container.paths]\ndocker_compose = \"docker-compose.yml\"\n[[container.extra_volumes]]\nsource = \"./data\"\ntarget = \"/data\"\n"
	p := planOfCase(t, "c01-minimal", func(e *env) { appendV0(t, e, settings) })
	if !finding(p, "volume_manual", "container.extra_volumes[0]") || strings.Contains(p.Texts[".devcontainer/devcontainer.json"], "/data") {
		t.Errorf("converted: %s %+v", p.Texts[".devcontainer/devcontainer.json"], p.Findings)
	}
	stays := strings.Replace(settings, `"docker-compose.yml"`, `".devcontainer/compose.yml"`, 1)
	if p = planOfCase(t, "c01-minimal", func(e *env) { appendV0(t, e, stays) }); finding(p, "volume_manual", "") {
		t.Error("a Compose file in .devcontainer keeps the base of its mounts")
	}
}

// Minor 3: an unreadable snapshot file and a snapshot without settings are reported.
func TestSnapshotFilesThatAreNotExportedAreReported(t *testing.T) {
	const cid = "c07-named-environments"
	var note string
	p := planOfCase(t, cid, func(e *env) {
		note = ".aibox-env/work/context/locked.md"
		if err := os.MkdirAll(filepath.Join(e.root, ".aibox-env/work/context"), 0o755); err != nil {
			t.Fatal(err)
		}
		os.WriteFile(filepath.Join(e.root, note), []byte("x\n"), 0o644)
		e.svc.Facts.Unreadable = append(e.svc.Facts.Unreadable, note)
		os.MkdirAll(filepath.Join(e.root, ".aibox-env/empty"), 0o755)
		os.WriteFile(filepath.Join(e.root, ".aibox-env/empty/AGENTS.md"), []byte("x\n"), 0o644)
	})
	if !finding(p, "source_unreadable", note) {
		t.Errorf("unreadable file: %+v", p.Findings)
	}
	for name, text := range p.Private {
		if strings.Contains(text, "locked.md") {
			t.Errorf("exported: %s", name)
		}
	}
	if !finding(p, "input_not_read", ".aibox-env/empty") {
		t.Errorf("directory without aibox.toml: %+v", p.Findings)
	}
}

// Minor 4: a line that git does not honour for the file does not count.
func TestOnlyALineThatGitHonoursIgnoresTheEnvFile(t *testing.T) {
	for _, c := range []struct {
		gi, rel string
		want    bool
	}{
		{".aibox-local.env\n", ".aibox-local.env", true},
		{".aibox-local.env  \r\n", ".aibox-local.env", true},
		{`\.aibox-local.env`, ".aibox-local.env", true},
		{"**/.aibox-local.env\n", ".aibox-local.env", true},
		{"secrets/\n", "secrets/me.env", true},
		{"/secrets/*\n", "secrets/me.env", true},
		{".aibox-local.env/\n", ".aibox-local.env", false},
		{".aibox-local.*/\n", ".aibox-local.env", false},
		{" .aibox-local.env\n", ".aibox-local.env", false},
		{".aibox-local.env # personal\n", ".aibox-local.env", false},
		{"/*.env\n", "sub/me.env", false},
		{".aibox-*/**\n", ".aibox-local.env", false},
		{".aibox-local.env//\n", ".aibox-local.env", false},
		{"secrets//\n", "secrets/me.env", false},
		{"secrets/**\n", "secrets/me.env", true},
		{"**\n", ".aibox-local.env", true},
		{".aibox-local.*\n!.aibox-local.env\n", ".aibox-local.env", false},
	} {
		if got := gitignored(c.gi, c.rel); got != c.want {
			t.Errorf("%q ignores %s: %v", c.gi, c.rel, got)
		}
	}
}

// Minor 9: a value that looks like a token is not written into the plan, whatever setting holds it.
func TestATokenShapedVersionIsNotWritten(t *testing.T) {
	token := "ghp_" + strings.Repeat("Zq9x", 9) // the length of a real token
	for name, settings := range map[string]string{
		"image version": "[image]\nversion = \"" + token + "\"\n",
		"kind":          "",
		"tool version":  "[addons.python.tools.python]\nversion = \"" + token + "\"\n",
	} {
		p := planOfCase(t, "c01-minimal", func(e *env) {
			if name == "kind" {
				f := filepath.Join(e.root, "aibox.toml")
				b, _ := os.ReadFile(f)
				os.WriteFile(f, append([]byte("kind = \""+token+"\"\n"), b...), 0o644)
				return
			}
			appendV0(t, e, settings)
		})
		all := Pretty(p.Doc)
		for _, f := range p.Findings {
			all += f.Message + f.Path
		}
		if strings.Contains(all, token) {
			t.Errorf("%s: the token is in the plan", name)
		}
		if name != "tool version" && !finding(p, "secret_not_written", "") {
			t.Errorf("%s: %+v", name, p.Findings)
		}
	}
	if cleanText(token) != "<unrepresentable>" {
		t.Error("a finding message would repeat the token")
	}
}
