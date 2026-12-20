package audiodiag

import (
	"bytes"
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"runtime"
	"strings"
	"testing"
	"time"
)

func specDir(t *testing.T) string {
	t.Helper()
	_, file, _, _ := runtime.Caller(0)
	return filepath.Join(filepath.Dir(file), "..", "..", "docs", "specs", "audio-bridge", "v1")
}

func canonical(t *testing.T, data []byte) any {
	t.Helper()
	var v any
	if err := json.Unmarshal(data, &v); err != nil {
		t.Fatal(err)
	}
	return v
}

type scenario struct {
	ID          string `json:"id"`
	Scope       string `json:"scope"`
	Platform    string `json:"platform"`
	InContainer bool   `json:"inContainer"`
	Flags       struct {
		Play      bool   `json:"play"`
		InputTest bool   `json:"inputTest"`
		Port      int    `json:"port"`
		Seconds   int    `json:"seconds"`
		Route     string `json:"route"`
	} `json:"flags"`
	Env      map[string]string `json:"env"`
	Commands []string          `json:"commands"`
	Files    map[string]any    `json:"files"`
	Probes   map[string]struct {
		Exit       int    `json:"exit"`
		Stdout     string `json:"stdout"`
		Stderr     string `json:"stderr"`
		TimedOut   bool   `json:"timedOut"`
		SamplePeak int    `json:"samplePeak"`
	} `json:"probes"`
	Expected      string   `json:"expected"`
	ExpectedCalls []string `json:"expectedCalls"`
}

// fake answers from a scenario and logs every call (diagnostics.scenarios).
type fake struct {
	t     *testing.T
	s     scenario
	calls []string
}

func (f *fake) file(key string) (string, bool) {
	v, ok := f.s.Files[key].(string)
	return v, ok
}

func (f *fake) Getenv(key string) (string, bool) {
	if v, ok := f.s.Env[key]; ok {
		return v, true
	}
	if key == "XDG_RUNTIME_DIR" && f.s.Scope == "host" {
		if set, ok := f.s.Files["xdgRuntimeDirSet"].(bool); !ok || set {
			return "/run/user/1000", true
		}
	}
	return "", false
}

func (f *fake) HasCommand(name string) bool {
	for _, c := range f.s.Commands {
		if c == name {
			return true
		}
	}
	return false
}

func (f *fake) lookup(key string) (Probe, bool) {
	p, ok := f.s.Probes[key]
	if !ok {
		return Probe{}, false
	}
	f.calls = append(f.calls, key)
	return Probe{Exit: p.Exit, Stdout: p.Stdout, Stderr: p.Stderr, TimedOut: p.TimedOut, Peak: p.SamplePeak}, true
}

func (f *fake) Run(argv []string, server *string, limit time.Duration) Probe {
	key := strings.Join(argv, " ")
	if server != nil && strings.HasPrefix(*server, "tcp:127.0.0.1:") {
		if p, ok := f.lookup(key + "@" + *server); ok {
			return p
		}
	}
	if p, ok := f.lookup(key); ok {
		return p
	}
	if key == "launchctl list" {
		// The reference model records the call and reads an absent answer as an empty list.
		f.calls = append(f.calls, key)
		return Probe{}
	}
	f.t.Errorf("%s: call outside the scenario: %s", f.s.ID, key)
	return Probe{Exit: 127}
}

func (f *fake) Capture(argv []string, seconds int) Probe {
	if strings.Join(argv, " ") != strings.Join(parecVector, " ") {
		f.t.Errorf("parec vector %v", argv)
	}
	p, _ := f.lookup("parec")
	return p
}

func (f *fake) ReadFile(path string) (string, bool) {
	key := map[string]string{
		"/etc/asound.conf": "asoundConf", "~/.config/pulse/default.pa": "userDefaultPa",
		"/etc/pulse/default.pa": "systemDefaultPa", "/opt/homebrew/etc/pulse/default.pa": "homebrewDefaultPa",
	}[path]
	return f.file(key)
}

func (f *fake) Exists(path string) bool {
	if strings.Contains(path, "libasound_module_pcm_pulse") {
		v, _ := f.s.Files["alsaPlugin"].(bool)
		return v
	}
	v, ok := f.s.Files["xdgSocket"].(bool)
	return !ok || v
}

func (f *fake) Platform() string  { return f.s.Platform }
func (f *fake) InContainer() bool { return f.s.Scope == "host" && f.s.InContainer }

// AU-052, AU-056, AU-057, AU-072 to AU-078: every scenario of the specification
// gives its golden document and calls exactly its expectedCalls, in order.
func TestScenarioGoldens(t *testing.T) {
	paths, _ := filepath.Glob(filepath.Join(specDir(t), "fixtures", "diagnostics", "scenarios", "*.json"))
	if len(paths) != 54 {
		t.Fatalf("expected 54 scenarios, found %d", len(paths))
	}
	for _, path := range paths {
		raw, _ := os.ReadFile(path)
		var s scenario
		if err := json.Unmarshal(raw, &s); err != nil {
			t.Fatal(err)
		}
		t.Run(s.ID, func(t *testing.T) {
			f := &fake{t: t, s: s}
			var notice bytes.Buffer
			var doc Document
			if s.Scope == "container" {
				doc = Container(f, ContainerOptions{Play: s.Flags.Play, InputTest: s.Flags.InputTest, Seconds: s.Flags.Seconds, Notice: &notice})
			} else {
				doc = Host(f, HostOptions{Route: s.Flags.Route, Port: s.Flags.Port})
			}
			golden, err := os.ReadFile(filepath.Join(specDir(t), "fixtures", s.Expected))
			if err != nil {
				t.Fatal(err)
			}
			got, _ := json.Marshal(doc)
			if !reflect.DeepEqual(canonical(t, got), canonical(t, golden)) {
				t.Fatalf("document differs from %s:\n got %s\nwant %s", s.Expected, got, golden)
			}
			if !reflect.DeepEqual(append([]string{}, f.calls...), append([]string{}, s.ExpectedCalls...)) {
				t.Errorf("calls %v, want %v", f.calls, s.ExpectedCalls)
			}
			// AU-061: the notice precedes the recording and only a recording has one.
			recorded := false
			for _, c := range f.calls {
				recorded = recorded || c == "parec"
			}
			if recorded != strings.Contains(notice.String(), "reading the microphone for") {
				t.Errorf("notice %q, recorded %t", notice.String(), recorded)
			}
			if strings.Contains(string(got), "Server Name") || strings.Contains(string(got), "null-out") {
				t.Errorf("document holds output of a child: %s", got)
			}
		})
	}
}

func TestExitCodes(t *testing.T) {
	for verdict, want := range map[string]int{"ready": 0, "ready_with_warnings": 0, "not_ready": 1, "incomplete": 3} {
		if got := ExitCode(verdict); got != want {
			t.Errorf("%s: %d", verdict, got)
		}
	}
}

func TestInputNoticeIsTheContractLine(t *testing.T) {
	if got := InputNotice(2); got != "aibox-audio: reading the microphone for 2 seconds; no audio is kept." {
		t.Fatal(got)
	}
}

func TestRoutesToPulse(t *testing.T) {
	cases := map[string]bool{
		"pcm.!default {\n type pulse\n}\n": true,
		"pcm.!default pulse\n":             true,
		"pcm.!default {\n type hw\n card 0\n}\nctl.!default {\n type pulse\n}\n": false,
		"# pcm.!default { type pulse }\n":                                        false,
		"ctl.!default {\n type pulse\n}\n":                                       false,
		"pcm.!default {\n type plug\n slave.pcm {\n  type pulse\n }\n}\n":        true,
		"": false,
	}
	for text, want := range cases {
		if got := RoutesToPulse(text); got != want {
			t.Errorf("%q: %t", text, got)
		}
	}
}

// AU-063: the vectors the code can start equal executable.children and hostProbes.argv.
func TestVectorsEqualSpecification(t *testing.T) {
	raw, _ := os.ReadFile(filepath.Join(specDir(t), "interfaces.json"))
	var spec struct {
		Executable struct {
			Children struct {
				Container [][]string `json:"container"`
			} `json:"children"`
		} `json:"executable"`
		HostProbes struct {
			Argv [][]string `json:"argv"`
		} `json:"hostProbes"`
	}
	if err := json.Unmarshal(raw, &spec); err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(ChildVectors(), spec.Executable.Children.Container) {
		t.Errorf("container vectors differ: %v", ChildVectors())
	}
	got := HostProbeVectors()
	got[3][2] = "-iTCP:<port>"
	if !reflect.DeepEqual(got, spec.HostProbes.Argv) {
		t.Errorf("host vectors differ: %v", got)
	}
	forbidden := []string{"load-module", "unload-module", "set-default-sink", "set-default-source", "set-sink-volume", "set-source-volume",
		"suspend-sink", "suspend-source", "move-sink-input", "kill", "exit", "start", "stop", "load", "unload", "bootstrap", "bootout",
		"kickstart", "brew", "systemctl", "sudo", "autospawn"}
	for _, vector := range got {
		for _, word := range vector {
			for _, bad := range forbidden {
				if word == bad {
					t.Errorf("vector %v holds the forbidden verb %s", vector, bad)
				}
			}
		}
	}
}

// AU-080: plans equal the fixtures byte for byte, and the port rule gives the 4800 golden.
func TestPlansEqualSpecFixtures(t *testing.T) {
	dir := filepath.Join(specDir(t), "fixtures", "host-plan")
	cases := []struct {
		file string
		req  PlanRequest
	}{
		{"T01-pulseaudio-tcp", PlanRequest{Target: "T01"}},
		{"T02-pulseaudio-tcp", PlanRequest{Target: "T02"}},
		{"T03-pulseaudio-tcp", PlanRequest{Target: "T03"}},
		{"T04-pulseaudio-tcp", PlanRequest{Target: "T04"}},
		{"T04-pulseaudio-tcp-4800", PlanRequest{Target: "T04", Port: 4800}},
		{"T04-pipewire-tcp", PlanRequest{Target: "T04", Server: "pipewire"}},
		{"T04-pulseaudio-socket", PlanRequest{Target: "T04", Route: "socket"}},
		{"T05-pulseaudio-tcp", PlanRequest{Target: "T05"}},
		{"T05-pulseaudio-socket", PlanRequest{Target: "T05", Route: "socket"}},
		{"T06-pulseaudio-tcp", PlanRequest{Target: "T06"}},
		{"T06-pulseaudio-socket", PlanRequest{Target: "T06", Route: "socket"}},
	}
	for _, c := range cases {
		want, err := os.ReadFile(filepath.Join(dir, c.file+".json"))
		if err != nil {
			t.Fatal(err)
		}
		plan, err := BuildPlan(c.req)
		if err != nil {
			t.Fatalf("%s: %v", c.file, err)
		}
		if got := plan.JSON(); !bytes.Equal(got, want) {
			t.Errorf("%s differs from the fixture:\n%s", c.file, got)
		}
	}
	entries, _ := os.ReadDir(filepath.Join("plans"))
	for _, e := range entries {
		a, _ := os.ReadFile(filepath.Join("plans", e.Name()))
		b, err := os.ReadFile(filepath.Join(dir, e.Name()))
		if err != nil || !bytes.Equal(a, b) {
			t.Errorf("embedded copy %s differs from the fixture", e.Name())
		}
	}
}

func TestPlanUsageErrors(t *testing.T) {
	bad := []PlanRequest{
		{Target: "T99"}, {Target: "T01", Route: "socket"}, {Target: "T01", Server: "pipewire"},
		{Target: "T04", Port: 80}, {Target: "T04", Route: "socket", Port: 4800}, {Target: "T04", Server: "pipewire", Route: "socket"},
		{Target: "T04", Port: 70000}, {Target: "T04", Server: "jack"}, {},
	}
	for _, r := range bad {
		if _, err := BuildPlan(r); err == nil {
			t.Errorf("%+v: accepted", r)
		}
	}
}

// AU-081, AU-082: every plan keeps its invariants.
func TestPlanInvariants(t *testing.T) {
	for _, target := range Targets {
		for _, server := range []string{"pulseaudio", "pipewire"} {
			for _, route := range []string{"tcp", "socket"} {
				plan, err := BuildPlan(PlanRequest{Target: target, Server: server, Route: route})
				if err != nil {
					continue
				}
				text := string(plan.JSON())
				for _, bad := range []string{"auth-anonymous", "0.0.0.0/0", "::/0", "PULSE_COOKIE"} {
					if strings.Contains(text, bad) {
						t.Errorf("%s: plan holds %s", target, bad)
					}
				}
				ids := map[string]bool{}
				for _, s := range plan.Steps {
					ids[s.ID] = true
				}
				for _, s := range plan.Steps {
					if s.ExecutedByAibox || plan.Execution != "never" {
						t.Errorf("%s/%s: executed", target, s.ID)
					}
					if s.ChangesHost && s.Kind != "undo" {
						hasUndo := false
						for _, u := range plan.Steps {
							hasUndo = hasUndo || (u.Undoes != nil && *u.Undoes == s.ID)
						}
						if !hasUndo || (s.Scope != "user" && s.Scope != "system") {
							t.Errorf("%s/%s: change without scope or undo", target, s.ID)
						}
					}
					if s.Undoes != nil && !ids[*s.Undoes] {
						t.Errorf("%s/%s: undoes a missing step", target, s.ID)
					}
				}
				if plan.Verified != (target == "T04" && server == "pulseaudio") {
					t.Errorf("%s %s %s: verified %t", target, server, route, plan.Verified)
				}
			}
		}
	}
}
