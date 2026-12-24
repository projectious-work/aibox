package lifecycle

import (
	"context"
	"encoding/json"
	"fmt"
	"sort"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/projectious-work/aibox/internal/process"
)

const (
	fakeRuntime = "/fake/bin/docker"
	fakeCLI     = "/fake/bin/devcontainer"
	fakeEngine  = "FAKE:ENGN:0001"
)

func hexID(c string) string { return strings.Repeat(c, 64) }

type fakeContainer struct {
	ID      string
	Name    string
	Status  string
	Labels  map[string]string
	Created time.Time
	Mounts  []Mount
	// Host and ReadOnly are HostConfig and the targets mounted read-only.
	Host     HostSettings
	ReadOnly map[string]bool
}

// fakeEngine plays a container runtime and a Dev Container CLI: it records
// the argv of every call and answers the documented vectors from its state.
type fakeBox struct {
	mu         sync.Mutex
	calls      [][]string
	containers map[string]*fakeContainer
	volumes    map[string]bool
	images     map[string]string // reference -> image ID
	endpoint   string
	engineID   string
	version    string
	// failures maps a joined argv prefix to an exit code
	fail map[string]int
	// hook runs for each call before the default answer; ok true means handled
	hook func(args []string) (stdout, stderr string, exit int, ok bool)
}

func newFakeBox() *fakeBox {
	return &fakeBox{containers: map[string]*fakeContainer{}, volumes: map[string]bool{}, images: map[string]string{},
		endpoint: "unix:///var/run/docker.sock", engineID: fakeEngine, version: DevcontainerVersion, fail: map[string]int{}}
}

func (f *fakeBox) add(c *fakeContainer) {
	if c.Created.IsZero() {
		c.Created = time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC)
	}
	f.containers[c.ID] = c
}

// callLines returns every call as a space-joined argv, without the executable.
func (f *fakeBox) callLines() []string {
	f.mu.Lock()
	defer f.mu.Unlock()
	out := make([]string, len(f.calls))
	for i, c := range f.calls {
		out[i] = strings.Join(c, " ")
	}
	return out
}

func (f *fakeBox) reset() { f.mu.Lock(); f.calls = nil; f.mu.Unlock() }

type exitErr struct{ code int }

func (e exitErr) Error() string { return fmt.Sprintf("exit status %d", e.code) }

func (f *fakeBox) Run(_ context.Context, req process.Request) (process.Output, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	args := append([]string{filepathBase(req.Executable)}, req.Arguments...)
	f.calls = append(f.calls, args)
	stdout, stderr, code := f.answer(req.Executable, req.Arguments)
	if code == 0 && len(req.Arguments) > 0 && req.Arguments[0] == "read-configuration" {
		stdout = withConfiguration(req.Arguments, stdout)
	}
	out := process.Output{Stdout: stdout, Stderr: stderr, ExitCode: code, StdoutBytes: uint64(len(stdout)), StderrBytes: uint64(len(stderr))}
	if code != 0 {
		return out, exitErr{code}
	}
	return out, nil
}

func filepathBase(p string) string { return p[strings.LastIndex(p, "/")+1:] }

func (f *fakeBox) answer(exe string, a []string) (string, string, int) {
	line := strings.Join(a, " ")
	if f.hook != nil {
		if stdout, stderr, code, ok := f.hook(append([]string{filepathBase(exe)}, a...)); ok {
			return stdout, stderr, code
		}
	}
	for prefix, code := range f.fail {
		if strings.HasPrefix(filepathBase(exe)+" "+line, prefix) {
			return "", "failed", code
		}
	}
	if filepathBase(exe) == "devcontainer" {
		if len(a) == 1 && a[0] == "--version" {
			return f.version + "\n", "", 0
		}
		if len(a) > 0 && a[0] == "read-configuration" {
			return `{"mergedConfiguration":{},"featuresConfiguration":{"featureSets":[]},"workspace":{"workspaceFolder":"/workspaces/project"}}`, "", 0
		}
		return "", "", 0
	}
	switch {
	case line == "info --format {{.ID}}":
		return f.engineID + "\n", "", 0
	case line == "context inspect --format {{.Endpoints.docker.Host}}":
		return f.endpoint + "\n", "", 0
	case line == "ps --no-trunc --format {{.ID}}":
		var ids []string
		for id, c := range f.containers {
			if c.Status == "running" || c.Status == "paused" {
				ids = append(ids, id)
			}
		}
		sort.Strings(ids)
		return strings.Join(ids, "\n") + "\n", "", 0
	case len(a) == 2 && (a[0] == "pause" || a[0] == "unpause"):
		c, ok := f.containers[a[1]]
		want, next := "running", "paused"
		if a[0] == "unpause" {
			want, next = next, want
		}
		if !ok || c.Status != want {
			return "", "cannot " + a[0], 1
		}
		c.Status = next
		return a[1] + "\n", "", 0
	case len(a) >= 5 && a[0] == "ps":
		return f.ps(a), "", 0
	case len(a) == 4 && a[0] == "inspect" && a[1] == "--type" && a[2] == "container":
		c, ok := f.containers[a[3]]
		if !ok {
			return "", "Error: No such container: " + a[3], 1
		}
		return c.inspectJSON(), "", 0
	case len(a) == 4 && a[0] == "stop" && a[1] == "--time" && a[2] == "10":
		c, ok := f.containers[a[3]]
		if !ok {
			return "", "no such container", 1
		}
		c.Status = "exited"
		return a[3] + "\n", "", 0
	case len(a) == 2 && a[0] == "rm":
		c, ok := f.containers[a[1]]
		if !ok || c.Status == "running" {
			return "", "cannot remove", 1
		}
		delete(f.containers, a[1])
		return a[1] + "\n", "", 0
	case len(a) == 3 && a[0] == "volume" && a[1] == "inspect":
		if !f.volumes[a[2]] {
			return "[]", "Error: No such volume: " + a[2], 1
		}
		return fmt.Sprintf(`[{"Name":%q,"Driver":"local","Options":null,"Labels":null,"Mountpoint":"/x"}]`, a[2]), "", 0
	case len(a) == 3 && a[0] == "volume" && a[1] == "rm":
		delete(f.volumes, a[2])
		return a[2] + "\n", "", 0
	case len(a) == 3 && a[0] == "image" && a[1] == "inspect":
		id, ok := f.images[a[2]]
		if !ok {
			return "[]", "Error: No such image", 1
		}
		return fmt.Sprintf(`[{"Id":%q,"RepoTags":[%q],"Architecture":"amd64","Os":"linux"}]`, id, a[2]), "", 0
	}
	return "", "unexpected argv", 125
}

func (f *fakeBox) ps(a []string) string {
	var ids []string
	for _, c := range f.containers {
		match := false
		for i := 0; i+1 < len(a); i++ {
			if a[i] != "--filter" {
				continue
			}
			kind, value, _ := strings.Cut(a[i+1], "=")
			switch kind {
			case "label":
				k, v, _ := strings.Cut(value, "=")
				match = c.Labels[k] == v
			case "id":
				match = c.ID == value
			}
		}
		if match {
			ids = append(ids, c.ID)
		}
	}
	sort.Strings(ids)
	if len(ids) == 0 {
		return ""
	}
	return strings.Join(ids, "\n") + "\n"
}

func (c *fakeContainer) inspectJSON() string {
	mounts := []map[string]any{}
	for _, m := range c.Mounts {
		mounts = append(mounts, map[string]any{"Type": m.Type, "Name": m.Name, "Source": m.Source, "Destination": m.Destination, "RW": !c.ReadOnly[m.Destination]})
	}
	obj := map[string]any{
		"Id": c.ID, "Created": c.Created.Format(time.RFC3339Nano), "Name": c.Name,
		"State":           map[string]any{"Status": c.Status, "Running": c.Status == "running" || c.Status == "paused", "Paused": c.Status == "paused"},
		"HostConfig":      c.Host,
		"Config":          map[string]any{"Labels": c.Labels, "Image": "vsc-x"},
		"Image":           "sha256:" + strings.Repeat("e", 64),
		"Mounts":          mounts,
		"NetworkSettings": map[string]any{"Networks": map[string]any{"bridge": map[string]any{}}},
	}
	data, _ := json.Marshal([]any{obj})
	return string(data)
}

func newTestRuntime(f *fakeBox, root, config string) *Runtime {
	return &Runtime{Runner: f, Tools: Tools{Devcontainer: fakeCLI, Runtime: fakeRuntime, Compose: "/fake/bin/docker-compose", Root: root, Config: config, Env: []string{"PATH=/fake/bin"}}}
}

func mustEqual(t *testing.T, got, want any) {
	t.Helper()
	g, _ := json.Marshal(got)
	w, _ := json.Marshal(want)
	if string(g) != string(w) {
		t.Fatalf("got  %s\nwant %s", g, w)
	}
}
