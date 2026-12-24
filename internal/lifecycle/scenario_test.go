package lifecycle

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/operation"
)

// The replay of frozen scenario files: a fake engine and a fake Dev Container
// CLI are built from the file, each step runs through Service.Execute, and its
// call list (expectCalls) and golden result are compared.

type scenarioContainer struct {
	ID, Name, Status, ImageID, CreatedAt string
	Labels                               map[string]string
	Networks                             []string
	Privileged                           bool
	Mounts                               []struct {
		Type, Name, Source, Destination string
		RW                              *bool
	}
}

type scenarioImage struct {
	ID, Architecture, OS string
	Names                []string
}

type scenarioFile struct {
	Containers       []scenarioContainer
	CreatedContainer *scenarioContainer
	Images           []scenarioImage
	BuildResultImage *scenarioImage
	Volumes          []struct {
		Name, Driver    string
		Options, Labels map[string]string
	}
	Devcontainer map[string]json.RawMessage
	Docker       struct {
		Faults []struct {
			Match       []string
			Exit, Times int
			ApplyEffect bool
		}
	}
	PriorRecord *struct {
		Operation contract.Operation
		Members   []struct{ ID, Role, Service string }
	}
	Steps []struct {
		Name   string
		Invoke struct{ Argv []string }
		Calls  [][]string `json:"expectCalls"`
		Expect struct {
			Result string
			Exit   int
		}
	}
}

type scenarioWorld struct {
	*svcFixture
	file       scenarioFile
	cancel     context.CancelFunc
	containers []*scenarioContainer
}

func (w *scenarioWorld) expand(text string) string {
	text = strings.ReplaceAll(text, "<ROOT>", w.root)
	text = strings.ReplaceAll(text, "<CONFIG>", w.config)
	return strings.ReplaceAll(text, goldenHome, HomeVolumeName(w.root, w.config))
}

func (w *scenarioWorld) find(id string) *scenarioContainer {
	for _, c := range w.containers {
		if c.ID == id {
			return c
		}
	}
	return nil
}

func lines(ids []string) string {
	slices.Sort(ids)
	if len(ids) == 0 {
		return ""
	}
	return strings.Join(ids, "\n") + "\n"
}

func (c *scenarioContainer) inspect(w *scenarioWorld) string {
	mounts := []map[string]any{}
	for _, m := range c.Mounts {
		mounts = append(mounts, map[string]any{"Type": m.Type, "Name": w.expand(m.Name), "Source": w.expand(m.Source),
			"Destination": m.Destination, "RW": m.RW == nil || *m.RW})
	}
	labels := map[string]string{}
	for k, v := range c.Labels {
		labels[k] = w.expand(v)
	}
	networks := map[string]any{}
	for _, n := range c.Networks {
		networks[n] = map[string]any{}
	}
	data, _ := json.Marshal([]any{map[string]any{
		"Id": c.ID, "Created": c.CreatedAt, "Name": c.Name, "Image": c.ImageID, "Mounts": mounts,
		"State":           map[string]any{"Status": c.Status, "Running": c.Status == "running" || c.Status == "paused", "Paused": c.Status == "paused"},
		"HostConfig":      map[string]any{"Privileged": c.Privileged},
		"Config":          map[string]any{"Labels": labels, "Image": "vsc-x"},
		"NetworkSettings": map[string]any{"Networks": networks},
	}})
	return string(data)
}

// created is what `up` creates where the scenario names no container.
func (w *scenarioWorld) created() *scenarioContainer {
	if w.file.CreatedContainer != nil {
		c := *w.file.CreatedContainer
		return &c
	}
	var c scenarioContainer
	raw := fmt.Sprintf(`{"id":%q,"name":"/lc-minimal","status":"running","imageId":%q,"createdAt":%q,"networks":["bridge"],
		"labels":{"devcontainer.local_folder":"<ROOT>","devcontainer.config_file":"<CONFIG>"},
		"mounts":[{"Type":"volume","Name":%q,"Destination":"/home/aibox"}]}`,
		cid("c1"), imgOld, time.Date(2030, 1, 1, 0, 0, 0, 0, time.UTC).Format(time.RFC3339), goldenHome)
	_ = json.Unmarshal([]byte(raw), &c)
	return &c
}

func (w *scenarioWorld) run(a []string) (string, string, int, bool) {
	ok := func(out string) (string, string, int, bool) { return out, "", 0, true }
	fail := func(text string, code int) (string, string, int, bool) { return "", text, code, true }
	for i := range w.file.Docker.Faults {
		fault := &w.file.Docker.Faults[i]
		if a[0] == "docker" && fault.Times != 0 && slices.Equal(a[1:], fault.Match) {
			fault.Times--
			return fail("fault", fault.Exit)
		}
	}
	line := strings.Join(a, " ")
	if a[0] == "devcontainer" {
		reply := func(name string) string {
			var r struct{ Stdout string }
			_ = json.Unmarshal(w.file.Devcontainer[name], &r)
			return r.Stdout
		}
		switch a[1] {
		case "--version":
			return ok(DevcontainerVersion + "\n")
		case "read-configuration":
			var answer struct {
				MergedConfiguration map[string]any `json:"mergedConfiguration"`
			}
			_ = json.Unmarshal(w.file.Devcontainer["readConfiguration"], &answer)
			if answer.MergedConfiguration == nil {
				answer.MergedConfiguration = map[string]any{}
			}
			data, _ := json.Marshal(map[string]any{"mergedConfiguration": answer.MergedConfiguration,
				"featuresConfiguration": map[string]any{"featureSets": []any{}}, "workspace": map[string]any{"workspaceFolder": "/workspaces/project"}})
			return ok(string(data))
		case "build":
			if w.file.BuildResultImage != nil {
				w.file.Images = append(w.file.Images, *w.file.BuildResultImage)
			}
			var build struct{ Exit int }
			_ = json.Unmarshal(w.file.Devcontainer["build"], &build)
			return reply("build"), "", build.Exit, true
		case "up":
			if len(w.containers) == 0 {
				w.containers = append(w.containers, w.created())
			}
			w.containers[0].Status = "running"
			var up struct{ Hang bool }
			if _ = json.Unmarshal(w.file.Devcontainer["up"], &up); up.Hang {
				w.cancel() // the step is cancelled while `up` hangs
				return fail("killed", 143)
			}
			return ok(reply("up"))
		}
		return fail("unexpected", 125)
	}
	switch {
	case line == "docker context inspect --format {{.Endpoints.docker.Host}}":
		return ok("unix:///var/run/docker.sock\n")
	case line == "docker info --format {{.ID}}":
		return ok(fakeEngine + "\n")
	case line == "docker image ls --no-trunc --format {{.ID}}":
		var ids []string
		for _, image := range w.file.Images {
			ids = append(ids, image.ID)
		}
		slices.Sort(ids)
		return ok(lines(slices.Compact(ids)))
	case a[1] == "image" && a[2] == "inspect":
		for _, image := range w.file.Images {
			if slices.Contains(image.Names, a[3]) || image.ID == a[3] {
				data, _ := json.Marshal([]any{map[string]any{"Id": image.ID, "RepoTags": image.Names, "Architecture": image.Architecture, "Os": image.OS}})
				return ok(string(data))
			}
		}
		return fail("Error: No such image", 1)
	case a[1] == "volume" && a[2] == "inspect":
		for _, v := range w.file.Volumes {
			if v.Name == a[3] {
				data, _ := json.Marshal([]any{map[string]any{"Name": v.Name, "Driver": v.Driver, "Options": v.Options, "Labels": v.Labels}})
				return ok(string(data))
			}
		}
		return fail("Error: No such volume: "+a[3], 1)
	case a[1] == "ps":
		var ids []string
		for _, c := range w.containers {
			match := a[2] != "-a" && (c.Status == "running" || c.Status == "paused")
			for i, arg := range a {
				if arg != "--filter" {
					continue
				}
				kind, value, _ := strings.Cut(a[i+1], "=")
				switch kind {
				case "label":
					key, want, _ := strings.Cut(value, "=")
					match = w.expand(c.Labels[key]) == want
				case "id":
					match = c.ID == value
				}
			}
			if match {
				ids = append(ids, c.ID)
			}
		}
		return ok(lines(ids))
	}
	c := w.find(a[len(a)-1])
	if c == nil {
		return fail("Error: No such container: "+a[len(a)-1], 1)
	}
	switch a[1] {
	case "inspect":
		return ok(c.inspect(w))
	case "pause":
		c.Status = "paused"
	case "unpause":
		c.Status = "running"
	case "stop":
		c.Status = "exited"
	case "rm":
		w.containers = slices.DeleteFunc(w.containers, func(x *scenarioContainer) bool { return x == c })
	default:
		return fail("unexpected", 125)
	}
	return ok(c.ID + "\n")
}

func (w *scenarioWorld) prior() {
	prior := w.file.PriorRecord
	if prior == nil {
		return
	}
	h := header("lc-prior", prior.Operation)
	h.ProjectRoot, h.ConfigPath, h.InputDigest = w.root, w.config, w.digest()
	j, err := OpenJournal(w.store, h, newClock().now)
	if err != nil {
		w.t.Fatal(err)
	}
	var resources []operation.Resource
	for _, m := range prior.Members {
		resources = append(resources, operation.Resource{Kind: "container", ID: m.ID, Role: m.Role, State: StateRunning, Owned: true})
	}
	steps := []func() error{j.Authorize, j.Revalidated,
		func() error { return j.WriteAhead("container:unresolved", "up") }, j.Delegating,
		func() error {
			return j.Confirm("container:unresolved", "container:"+prior.Members[0].ID, "up", StepUp)
		}}
	for _, step := range steps {
		if err := step(); err != nil {
			w.t.Fatal(err)
		}
	}
	j.SetResources(resources)
	if err := j.Finish(resultFor("lc-prior", prior.Operation, contract.Succeeded)); err != nil {
		w.t.Fatal(err)
	}
}

var scenarioOperations = map[string]contract.Operation{"build": contract.BuildEnvironment, "up": contract.StartEnvironment,
	"status": contract.InspectEnvironment, "stop": contract.StopEnvironment, "remove": contract.RemoveEnvironment,
	"rebuild": contract.RebuildEnvironment}

// step runs the argv of one step. approve adds --yes and the digest to a line
// that has none, where the definition needs an approval.
func (w *scenarioWorld) step(argv []string, approve bool) *contract.Result {
	digest := w.digest()
	w.box.reset()
	ctx, cancel := context.WithCancel(w.t.Context())
	defer cancel()
	w.cancel = cancel
	return w.svc.Execute(ctx, w.req(scenarioOperations[argv[0]], func(r *Request) {
		for i, word := range argv {
			switch word {
			case "--yes":
				r.Yes = true
			case "--expected-input-digest":
				r.ExpectedInputDigest = digest
			case "--resource-id":
				r.ResourceID = argv[i+1]
			case "--request-id":
				r.RequestID = argv[i+1]
			}
		}
		if approve {
			r.Yes, r.ExpectedInputDigest = true, digest
		}
	}))
}

func newScenarioWorld(t *testing.T, name string) *scenarioWorld {
	t.Helper()
	matches, _ := filepath.Glob(trustFixtures + "scenarios/" + name + "-*.json")
	if len(matches) != 1 {
		t.Fatalf("no scenario %s", name)
	}
	data, err := os.ReadFile(matches[0])
	if err != nil {
		t.Fatal(err)
	}
	source := "minimal"
	switch {
	case name == "s21":
		source = "compose-env-name"
	case strings.Contains(matches[0], "compose"):
		source = "compose"
	}
	w := &scenarioWorld{svcFixture: newSvc(t, source)}
	if err := json.Unmarshal(data, &w.file); err != nil {
		t.Fatal(err)
	}
	if source == "compose" {
		// the project name of the scenario's labels
		env := "COMPOSE_PROJECT_NAME=" + w.file.Containers[0].Labels[LabelComposeProj] + "\n"
		if err := os.WriteFile(filepath.Join(w.root, ".env"), []byte(env), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	for i := range w.file.Containers {
		w.containers = append(w.containers, &w.file.Containers[i])
	}
	w.box.hook = w.run
	w.prior()
	return w
}

func (w *scenarioWorld) wantCalls(want [][]string) {
	w.t.Helper()
	var expected []string
	for _, argv := range want {
		words := []string{}
		for i, word := range argv {
			switch {
			case i == 0 && word == "<RUNTIME>":
				word = "docker"
			case i == 0 && word == "<DEVCONTAINER>":
				word = "devcontainer"
			default:
				word = strings.ReplaceAll(w.expand(word), "<RUNTIME>", fakeRuntime)
				word = strings.ReplaceAll(word, "<COMPOSE>", "/fake/bin/docker-compose")
			}
			words = append(words, word)
		}
		expected = append(expected, strings.Join(words, " "))
	}
	got := w.box.callLines()
	if !slices.Equal(got, expected) {
		short := strings.NewReplacer(w.root, "ROOT", fakeRuntime, "RUNTIME")
		w.t.Errorf("calls:\ngot  %d\n%s\nwant %d\n%s", len(got), short.Replace(strings.Join(got, "\n")), len(expected), short.Replace(strings.Join(expected, "\n")))
	}
}

func TestFrozenScenarios(t *testing.T) {
	for _, name := range []string{"s03", "s10", "s11", "s19", "s21", "s23", "s24", "s25", "s26", "s27", "s28", "s29", "s30"} {
		t.Run(name, func(t *testing.T) {
			w := newScenarioWorld(t, name)
			for _, step := range w.file.Steps {
				w.t = t
				// s26 `up`: its definition needs an approval
				res := w.step(step.Invoke.Argv, name == "s26" && step.Name == "up")
				if err := res.ValidateEnvelope(); err != nil {
					t.Fatalf("%s: %v\n%s", step.Name, err, mustJSON(res))
				}
				w.wantCalls(step.Calls)
				if res.ExitCode() != step.Expect.Exit {
					t.Errorf("%s: exit %d, want %d: %s", step.Name, res.ExitCode(), step.Expect.Exit, mustJSON(res))
				}
				t.Run(step.Name, func(t *testing.T) {
					w.matches(t, res, strings.TrimPrefix(step.Expect.Result, "results/"), nil)
				})
			}
		})
	}
}
