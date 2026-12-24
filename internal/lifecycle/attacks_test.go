package lifecycle

// The attack cases and harmless twins of environment-lifecycle@v5, run
// against the fake CLI and the fake engine that the fixtures describe. There is
// no real container engine here: what an engine does with a definition is not
// shown by these tests.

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
	"github.com/projectious-work/aibox/internal/jsonc"
	"github.com/projectious-work/aibox/internal/operation"
	"github.com/projectious-work/aibox/internal/process"
)

const trustFixtures = "../../docs/specs/environment-lifecycle/v5/fixtures/"

type attackSide struct {
	Files    map[string]json.RawMessage `json:"files"`
	Argv     []string                   `json:"argv"`
	Steps    []json.RawMessage          `json:"steps"`
	Tool     string                     `json:"tool"`
	Grant    map[string]any             `json:"grant"`
	Engine   string                     `json:"engine"`
	Merged   map[string]any             `json:"mergedConfiguration"`
	Features []any                      `json:"featureSets"`
	Output   *string                    `json:"readConfigurationOutput"`
	Inspect  map[string]any             `json:"containerInspect"`
	Read     map[string]any             `json:"configuration"`
	Workfold map[string]any             `json:"workspace"`
	ToolArgs struct {
		FrozenLockfile *bool `json:"frozenLockfile"`
	} `json:"toolArguments"`
}

type attackCase struct {
	ID     string      `json:"id"`
	Note   string      `json:"note"`
	Attack attackSide  `json:"attack"`
	Twin   *attackSide `json:"twin"` // none where the member itself is refused
	Code   *string     `json:"code"`
}

type engineMember struct {
	Role, Status, Name string
	Recorded           bool // an older record names it
	RootBind           *bool
	ExtraMounts        []map[string]any
	Volumes            []engineVolume
}

type engineVolume struct {
	Name, Driver string
	Options      map[string]string
}

type engineState struct {
	Members []engineMember
	Others  []struct {
		Name, Status   string
		ComposeProject bool
		Mounts         []map[string]any
		Volumes        []engineVolume
	}
	Faults []struct {
		Call, Effect    string
		Exit, OnCommand int
	}
	Changes   []struct{ AfterCall, Change string }
	BaseImage *struct {
		User    string
		Env     []string
		Present bool
	}
}

// attackWorld is one fresh copy of a case.
type attackWorld struct {
	*svcFixture
	side    attackSide
	state   engineState
	places  map[string]string
	command int
	volumes map[string]string // name -> options JSON
	last    *contract.Result
	cancel  context.CancelFunc
	ctx     context.Context
	exited  bool // the primary has exited under the test
}

func (w *attackWorld) volume(v engineVolume) {
	expanded := map[string]string{}
	for key, value := range v.Options {
		expanded[key] = w.expand(value)
	}
	options, _ := json.Marshal(expanded)
	w.volumes[v.Name] = string(options)
}

func (w *attackWorld) expand(text string) string {
	for name, value := range w.places {
		text = strings.ReplaceAll(text, "<"+name+">", value)
	}
	return text
}

func (w *attackWorld) write(name string, content json.RawMessage) {
	path := filepath.Join(w.root, w.expand(name))
	must := func(err error) {
		if err != nil {
			w.t.Fatal(err)
		}
	}
	must(os.MkdirAll(filepath.Dir(path), 0o755))
	var text string
	var link struct{ Symlink *string }
	switch {
	case json.Unmarshal(content, &text) == nil:
	case json.Unmarshal(content, &link) == nil && link.Symlink != nil:
		_ = os.RemoveAll(path)
		must(os.Symlink(w.expand(*link.Symlink), path))
		return
	default:
		text = string(content)
	}
	_ = os.Remove(path)
	must(os.WriteFile(path, []byte(w.expand(text)), 0o644))
}

func (w *attackWorld) configuration() map[string]any {
	data, err := os.ReadFile(w.config)
	if err != nil {
		return map[string]any{}
	}
	standard, err := jsonc.Standardize(data)
	var out map[string]any
	if err != nil || json.Unmarshal(standard, &out) != nil {
		return map[string]any{}
	}
	return out
}

func newAttackWorld(t *testing.T, side attackSide, state engineState) *attackWorld {
	f := newSvc(t, "minimal")
	base := filepath.Dir(filepath.Dir(f.root))
	if err := os.RemoveAll(filepath.Join(f.root, ".devcontainer")); err != nil {
		t.Fatal(err)
	}
	w := &attackWorld{svcFixture: f, side: side, state: state, volumes: map[string]string{}}
	dir := func(parts ...string) string {
		path := filepath.Join(append([]string{base}, parts...)...)
		if err := os.MkdirAll(path, 0o755); err != nil {
			t.Fatal(err)
		}
		return path
	}
	outside, hostDir := dir("outside", "sub"), dir("hostdir")
	outside = filepath.Dir(outside)
	if err := os.WriteFile(filepath.Join(outside, "sub", "f"), []byte("x"), 0o644); err != nil {
		t.Fatal(err)
	}
	policyParent, stateDir, launcher, socketDir := dir("policies"), dir("state", "operations"), dir("launcher"), dir("sockets")
	policyFile := filepath.Join(dir("policies", "dir"), "operator-policy.json")
	sibling := filepath.Join(filepath.Dir(policyFile), "sibling.txt")
	for _, file := range []string{policyFile, sibling, filepath.Join(launcher, "devcontainer")} {
		if err := os.WriteFile(file, []byte("{}"), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	linkToPolicy := filepath.Join(dir("links"), "policy")
	if err := os.Symlink(filepath.Dir(policyFile), linkToPolicy); err != nil {
		t.Fatal(err)
	}
	rootAlias := filepath.Join(dir("aliases"), "project")
	if err := os.Symlink(f.root, rootAlias); err != nil {
		t.Fatal(err)
	}
	socket := filepath.Join(socketDir, "engine-x.sock")
	w.places = map[string]string{
		"root": f.root, "parentOfRoot": filepath.Dir(f.root), "outside": outside, "hostDir": hostDir,
		"policyFile": policyFile, "policyParent": policyParent, "policySibling": sibling, "stateDir": stateDir,
		"launcherDir": launcher, "engineSocket": socket, "linkToPolicyDir": linkToPolicy, "rootAlias": rootAlias, "foreignId": cid("f9"),
	}
	f.box.endpoint = "unix://" + socket
	f.policy.Path = policyFile
	f.policy.Executables.Devcontainer = filepath.Join(launcher, "devcontainer")
	f.cfg.Protected = Protected{Dirs: []string{stateDir}}
	fromHome, _ := filepath.Rel("/h", stateDir)
	fromCompose, _ := filepath.Rel(filepath.Join(f.root, ".devcontainer"), stateDir)
	w.places["stateDirFromHome"], w.places["stateDirFromComposeFolder"] = fromHome, fromCompose
	for name, content := range side.Files {
		w.write(name, content)
	}
	if side.Grant != nil || side.Tool != "" {
		w.grant()
	}
	f.box.hook = w.hook
	f.svc = New(f.cfg)
	for index, member := range state.Members {
		w.addMember(index, member)
		if member.Recorded {
			w.record(cid(fmt.Sprintf("c%d", index+1)), member.Role)
		}
	}
	for index, other := range state.Others {
		c := &fakeContainer{ID: cid(fmt.Sprintf("d%d", index+1)), Status: "running", Labels: map[string]string{}}
		for _, m := range other.Mounts {
			w.addMount(c, m)
		}
		for _, v := range other.Volumes {
			w.volume(v)
		}
		if other.ComposeProject {
			if definition, err := LoadDefinition(w.root, nil); err == nil && definition.Compose != nil {
				c.Labels[LabelComposeProj] = definition.Compose.ProjectName
			}
			c.Status = other.Status
		}
		if other.Status != "gone_before_inspect" {
			f.box.add(c)
		} else {
			w.places["gone"] = c.ID
		}
	}
	return w
}

func (w *attackWorld) grant() {
	digest := w.inputDigest()
	allow, _ := w.side.Grant["allowHostHooks"].(bool)
	w.policy.Grants = []Grant{{ID: "g1", Requester: "tester", ProjectRoot: w.root, ConfigPath: w.config,
		Operation: "start_environment", RuntimeContext: "fake", InputDigest: digest, AllowHostHooks: &allow,
		ExpiresAt: "2099-01-01T00:00:00Z"}}
	w.cfg.Policy = w.policy
}

func (w *attackWorld) inputDigest() string {
	flow := New(w.cfg).newFlow(context.Background(), Request{Operation: contract.StartEnvironment})
	flow.root, flow.config = w.root, w.config
	def, err := flow.loadDefinition()
	if err != nil {
		return "sha256:" + strings.Repeat("0", 64)
	}
	_, digest, err := def.InputDigest(w.policy.InputBinding(), w.launcherDigest())
	if err != nil {
		return "sha256:" + strings.Repeat("0", 64)
	}
	return digest
}

func (w *attackWorld) launcherDigest() string {
	identity, _ := w.cfg.Resolve(w.policy.Executables.Devcontainer, w.root, process.Search{})
	return identity.Digest
}

func (w *attackWorld) addMount(c *fakeContainer, m map[string]any) {
	text := func(key string) string { s, _ := m[key].(string); return w.expand(s) }
	c.Mounts = append(c.Mounts, Mount{Type: text("Type"), Name: text("Name"), Source: text("Source"), Destination: text("Destination")})
	if rw, ok := m["RW"].(bool); ok && !rw {
		if c.ReadOnly == nil {
			c.ReadOnly = map[string]bool{}
		}
		c.ReadOnly[text("Destination")] = true
	}
}

// record writes an older start_environment record without a delegated call
// that names the member and a primary that no longer exists.
func (w *attackWorld) record(id, role string) {
	w.t.Helper()
	h := header("lc-older", contract.StartEnvironment)
	h.ProjectRoot, h.ConfigPath = w.root, w.config
	j, err := OpenJournal(w.store, h, newClock().now)
	if err != nil {
		w.t.Fatal(err)
	}
	if err := j.Authorize(); err != nil {
		w.t.Fatal(err)
	}
	j.SetResources([]operation.Resource{
		{Kind: "container", ID: cid("e1"), Role: "primary", State: "stopped", Owned: true},
		{Kind: "container", ID: id, Role: role, State: "stopped", Owned: true},
	})
	result := resultFor(h.OperationID, h.Operation, contract.NoChange)
	result.Target.WorkspaceRoot, result.InputDigest = w.root, h.InputDigest
	if err := j.Finish(result); err != nil {
		w.t.Fatal(err)
	}
}

func (w *attackWorld) addMember(index int, member engineMember) {
	id := cid(fmt.Sprintf("c%d", index+1))
	labels := w.labels()
	mounts := []Mount{{Type: "bind", Source: w.root, Destination: "/workspaces/project"}}
	if definition, err := LoadDefinition(w.root, nil); err == nil && definition.Compose != nil {
		service := definition.Compose.Service
		if member.Role == "sidecar" {
			service = "db"
		}
		labels = composeLabels(definition, service, nil)
		if member.Role != "sidecar" {
			labels[LabelLocalFolder], labels[LabelConfigFile] = w.root, w.config
		}
	} else if member.Role == "sidecar" {
		return // only a Compose definition has sidecars
	}
	c := &fakeContainer{ID: id, Status: member.Status, Labels: labels, Mounts: mounts}
	if member.RootBind != nil && !*member.RootBind {
		c.Mounts = nil
	}
	for _, m := range member.ExtraMounts {
		w.addMount(c, m)
	}
	for _, v := range member.Volumes {
		w.volume(v)
		w.box.volumes[v.Name] = true
	}
	c.Name = member.Name
	w.declared(c)
	if member.Status == "exited" && w.side.Inspect != nil {
		w.apply(c)
	}
	w.box.add(c)
}

// apply puts the containerInspect members of a case on a container.
func (w *attackWorld) apply(c *fakeContainer) {
	host := map[string]any{}
	for key, value := range w.side.Inspect {
		if key == "Mounts+" {
			list, ok := value.([]any)
			if !ok {
				list = []any{value}
			}
			for _, m := range list {
				object, _ := m.(map[string]any)
				if object["Type"] == "volume" && object["Name"] == nil {
					object = map[string]any{"Type": "volume", "Name": "extra", "Destination": "/extra"}
				}
				w.addMount(c, object)
				if name, ok := object["Name"].(string); ok {
					options, _ := object["Options"].(map[string]any)
					data, _ := json.Marshal(options)
					w.volumes[name] = w.expand(string(data))
				}
			}
			continue
		}
		host[strings.TrimPrefix(key, "HostConfig.")] = value
	}
	data, _ := json.Marshal(host)
	if err := json.Unmarshal([]byte(w.expand(string(data))), &c.Host); err != nil {
		w.t.Fatal(err)
	}
}

func (w *attackWorld) fault(call string) (exit int, effect string, ok bool) {
	for _, fault := range w.state.Faults {
		if fault.Call == call && (fault.OnCommand == 0 || fault.OnCommand == w.command) {
			return fault.Exit, fault.Effect, true
		}
	}
	return 0, "", false
}

func (w *attackWorld) change(call string) {
	for _, change := range w.state.Changes {
		if change.AfterCall != call {
			continue
		}
		switch change.Change {
		case "exit_primary":
			for _, c := range w.box.containers {
				if c.ID == cid("c1") && !w.exited {
					c.Status, w.exited = "exited", true
				}
			}
		case "exit_sidecar":
			for _, c := range w.box.containers {
				if c.ID == cid("c2") {
					c.Status = "exited"
				}
			}
		case "write_lockfile":
			w.append(".devcontainer/devcontainer-lock.json", "\n")
		default:
			w.append(".devcontainer/devcontainer.json", "\n")
		}
	}
}

func (w *attackWorld) append(name, text string) {
	file, err := os.OpenFile(filepath.Join(w.root, name), os.O_APPEND|os.O_WRONLY|os.O_CREATE, 0o644)
	if err != nil {
		w.t.Fatal(err)
	}
	_, _ = file.WriteString(text)
	_ = file.Close()
}

func (w *attackWorld) hook(a []string) (string, string, int, bool) {
	line := strings.Join(a, " ")
	switch {
	case a[0] == "devcontainer" && a[1] == "read-configuration":
		if exit, _, ok := w.fault("read-configuration"); ok {
			return "", "failed", exit, true
		}
		if w.side.Read != nil || w.side.Workfold != nil {
			answer := map[string]any{"mergedConfiguration": w.side.Merged,
				"featuresConfiguration": map[string]any{"featureSets": w.side.Features}}
			if w.side.Merged == nil {
				answer["mergedConfiguration"] = map[string]any{}
			}
			if w.side.Features == nil {
				answer["featuresConfiguration"] = map[string]any{"featureSets": []any{}}
			}
			if w.side.Read != nil {
				answer["configuration"] = w.side.Read
			}
			if w.side.Workfold != nil {
				answer["workspace"] = w.side.Workfold
			}
			data, _ := json.Marshal(answer)
			return w.expand(string(data)), "", 0, true
		}
		if w.side.Output != nil {
			return *w.side.Output, "", 0, true
		}
		configuration := w.configuration()
		merged := map[string]any{}
		for _, key := range membersRead {
			if value, ok := configuration[key]; ok {
				merged[key] = value
			}
		}
		for key, value := range w.side.Merged {
			merged[key] = value
		}
		folder, _ := configuration["workspaceFolder"].(string)
		if folder == "" {
			folder = "/workspaces/" + filepath.Base(w.root)
		}
		sets := w.side.Features
		if sets == nil {
			sets = []any{}
		}
		var data strings.Builder
		encoder := json.NewEncoder(&data)
		encoder.SetEscapeHTML(false)
		_ = encoder.Encode(map[string]any{"mergedConfiguration": merged,
			"featuresConfiguration": map[string]any{"featureSets": sets}, "workspace": map[string]any{"workspaceFolder": folder}})
		return w.expand(data.String()), "", 0, true
	case a[0] == "devcontainer" && a[1] == "build":
		exit, effect, ok := w.fault("build")
		switch {
		case effect == "cancel_build":
			w.cancel()
			return "", "cancelled", 1, true
		case effect == "build_past_time_limit":
			<-w.ctx.Done()
			return "", "cancelled", 1, true
		case ok && exit != 0:
			return `{"outcome":"error"}`, "build failed", exit, true
		}
		w.change("build")
	case a[0] == "devcontainer" && a[1] == "up":
		stdout, stderr, code, ok := w.up()
		switch _, effect, _ := w.fault("up"); effect {
		case "cancel_up_after_create":
			w.cancel()
			return "", "cancelled", 1, true
		case "fail_up_after_create":
			return `{"outcome":"error"}`, "up failed", 1, true
		}
		return stdout, stderr, code, ok
	case len(a) == 3 && a[0] == "docker" && a[1] == "pull":
		if w.state.BaseImage != nil {
			w.state.BaseImage.Present = true
		}
		return "", "", 0, true
	case len(a) == 4 && a[1] == "image" && a[2] == "inspect" && strings.HasPrefix(a[3], "registry.example/base"):
		config := map[string]any{}
		if image := w.state.BaseImage; image != nil {
			if !image.Present {
				return "[]", "Error: No such image", 1, true
			}
			config = map[string]any{"User": image.User, "Env": image.Env}
		}
		out, _ := json.Marshal([]any{map[string]any{"Id": "sha256:" + strings.Repeat("a", 64), "Config": config}})
		return string(out), "", 0, true
	case a[0] == "docker" && a[1] == "inspect":
		if c, ok := w.box.containers[a[len(a)-1]]; ok {
			stdout := c.inspectJSON() // the state before the change
			w.change("inspect")
			return stdout, "", 0, true
		}
	case a[0] == "docker" && (a[1] == "pause" || a[1] == "unpause" || a[1] == "stop"):
		if exit, _, ok := w.fault(a[1]); ok {
			return "", "failed", exit, true
		}
		w.change(a[1])
		return "", "", 0, false
	case line == "docker ps --no-trunc --format {{.ID}}":
		if exit, _, ok := w.fault("runningList"); ok {
			return "", "failed", exit, true
		}
		if id := w.places["gone"]; id != "" {
			return id + "\n", "", 0, true
		}
		return "", "", 0, false
	case a[0] == "docker" && a[1] == "volume" && a[2] == "inspect":
		options, ok := w.volumes[a[3]]
		if !ok {
			options = "null"
		}
		return fmt.Sprintf(`[{"Name":%q,"Driver":"local","Options":%s,"Labels":null,"Mountpoint":"/x"}]`, a[3], options), "", 0, true
	}
	return w.svcFixture.hook(a)
}

// declared adds the bind mounts that the definition states, as an engine
// reports them.
func (w *attackWorld) declared(c *fakeContainer) {
	for _, element := range asList(w.configuration()["mounts"]) {
		text, _ := element.(string)
		var m Mount
		for _, field := range strings.Split(strings.ReplaceAll(text, "${localWorkspaceFolder}", w.root), ",") {
			switch key, value, _ := strings.Cut(field, "="); key {
			case "type":
				m.Type = value
			case "source":
				m.Source = value
			case "target":
				m.Destination = value
			}
		}
		if m.Type == "bind" && !strings.Contains(m.Source, "${") {
			c.Mounts = append(c.Mounts, m)
		}
	}
}

// up is the fake pinned CLI: it starts the primary of this environment, or
// creates it with its labels and the mounts of a plain definition.
func (w *attackWorld) up() (string, string, int, bool) {
	var primary *fakeContainer
	definition, err := LoadDefinition(w.root, nil)
	compose := err == nil && definition.Compose != nil
	for _, c := range w.box.containers {
		if c.Labels[LabelLocalFolder] == w.root {
			primary = c
		}
	}
	if primary == nil {
		labels := w.labels()
		if compose {
			labels = composeLabels(definition, definition.Compose.Service, map[string]string{LabelLocalFolder: w.root, LabelConfigFile: w.config})
		}
		w.box.volumes[w.homeMount().Name] = true
		primary = w.addContainer(cid("c1"), "running", w.homeMount())
		primary.Labels = labels
		w.declared(primary)
	}
	primary.Status = "running"
	if w.side.Inspect != nil {
		w.apply(primary)
	}
	return `{"outcome":"success","containerId":"` + primary.ID + `"}`, "", 0, true
}

var mutatingVerbs = map[string]contract.Operation{"up": contract.StartEnvironment, "build": contract.BuildEnvironment,
	"stop": contract.StopEnvironment, "remove": contract.RemoveEnvironment, "rebuild": contract.RebuildEnvironment,
	"status": contract.InspectEnvironment}

// invoke runs one command line of a case. approve gives the approval where the
// line names none.
func (w *attackWorld) invoke(line string, approve bool) *contract.Result {
	w.command++
	words := strings.Fields(line)
	if words[0] == "start_environment" {
		return w.run(contract.StartEnvironment, func(r *Request) {
			r.Initiator, r.ExpectedInputDigest = InitiatorMCP, w.inputDigest()
			if frozen := w.side.ToolArgs.FrozenLockfile; frozen != nil {
				r.FrozenLockfile = *frozen
			}
		})
	}
	operation := mutatingVerbs[words[0]]
	configure := func(yes bool) func(*Request) {
		return func(r *Request) {
			for _, word := range words[1:] {
				switch word {
				case "--no-frozen-lockfile":
					r.FrozenLockfile = false
				case "--yes":
					yes = true
				case "--no-input":
					r.NoInput, yes = true, false
				}
			}
			if operation == contract.StopEnvironment || operation == contract.RemoveEnvironment || operation == contract.RebuildEnvironment {
				for _, c := range w.box.containers {
					if c.Labels[LabelLocalFolder] == w.root {
						r.ResourceID = c.ID
					}
				}
			}
			if yes {
				r.Yes, r.ExpectedInputDigest = true, w.inputDigest()
			}
		}
	}
	ctx, cancel := context.WithCancel(context.Background())
	if _, effect, _ := w.fault("build"); effect == "build_past_time_limit" {
		ctx, cancel = context.WithTimeout(context.Background(), 2*time.Second)
	}
	w.ctx = ctx
	defer cancel()
	w.cancel = cancel
	run := func(yes bool) *contract.Result {
		return w.svc.Execute(ctx, w.req(operation, configure(yes)))
	}
	result := run(operation == contract.StopEnvironment || operation == contract.RemoveEnvironment)
	if approve && result.Error != nil && result.Error.Code == CodeNotAuthorized && !strings.Contains(line, "--no-input") {
		result = run(true)
	}
	return result
}

// play runs the commands of one side and returns the last result.
func (w *attackWorld) play(approve bool) *contract.Result {
	steps := w.side.Steps
	if len(steps) == 0 {
		command := "up"
		if len(w.side.Argv) > 0 {
			command = strings.Join(w.side.Argv, " ")
		}
		if w.side.Tool != "" {
			command = w.side.Tool
		}
		data, _ := json.Marshal(command)
		steps = []json.RawMessage{data}
	}
	for _, raw := range steps {
		var command string
		if json.Unmarshal(raw, &command) != nil {
			var object struct {
				Replace       map[string]json.RawMessage
				DeleteRecords bool
			}
			if err := json.Unmarshal(raw, &object); err != nil {
				w.t.Fatal(err)
			}
			for name, content := range object.Replace {
				w.write(name, content)
			}
			if object.DeleteRecords {
				w.cfg.Store = openStore(w.t)
				w.store = w.cfg.Store
				w.svc = New(w.cfg)
			}
			continue
		}
		if target, ok := strings.CutPrefix(command, "change "); ok {
			if target == "initializeCommand" {
				data, err := os.ReadFile(w.config)
				if err != nil {
					w.t.Fatal(err)
				}
				if err := os.WriteFile(w.config, []byte(strings.Replace(string(data), "init.py", "init.py --other", 1)), 0o644); err != nil {
					w.t.Fatal(err)
				}
				continue
			}
			w.append(target, "\n# changed\n")
			continue
		}
		command = strings.ReplaceAll(command, " (aibox killed during the call)", "")
		w.last = w.invoke(command, approve)
	}
	return w.last
}

func TestTrustBoundaryAttacksAndTwins(t *testing.T) {
	var cases struct{ Cases []attackCase }
	var states struct{ States map[string]engineState }
	for name, into := range map[string]any{"attacks.json": &cases, "engine-states.json": &states} {
		data, err := os.ReadFile(trustFixtures + name)
		if err != nil {
			t.Fatal(err)
		}
		if err := json.Unmarshal(data, into); err != nil {
			t.Fatal(err)
		}
	}
	for _, c := range cases.Cases {
		want := ""
		if c.Code != nil {
			want = *c.Code
		}
		if want == "usage_error" {
			continue // the CLI flag parser: cmd/aibox
		}
		t.Run(c.ID+"/attack", func(t *testing.T) {
			side := c.Attack
			// the case grants the digest of its twin to an MCP client
			var granted string
			if strings.HasPrefix(c.Note, "MCP grant") {
				twin := newAttackWorld(t, *c.Twin, states.States[c.Twin.Engine])
				granted = twin.inputDigest()
				side.Tool, side.Grant = "start_environment", map[string]any{}
			}
			w := newAttackWorld(t, side, states.States[side.Engine])
			if granted != "" {
				w.policy.Grants[0].InputDigest = granted
			}
			result := w.play(want != CodeNotAuthorized)
			got := ""
			if result.Error != nil {
				got = result.Error.Code
			}
			if got != want {
				t.Errorf("code %q, want %q: %s", got, want, mustJSON(result))
			}
			checkErrorTable(t, w.svcFixture, result)
		})
		if c.Twin == nil {
			continue
		}
		t.Run(c.ID+"/twin", func(t *testing.T) {
			w := newAttackWorld(t, *c.Twin, states.States[c.Twin.Engine])
			result := w.play(true)
			switch result.Outcome {
			case contract.Succeeded, contract.NoChange, contract.RebuildRequired:
			default:
				t.Errorf("twin: %s", mustJSON(result))
			}
		})
	}
}

// checkErrorTable holds a result and its saved record against errors.codes of
// the contract: the outcomes of the code, its exit status, and the record state
// of that outcome (LC-103).
func checkErrorTable(t *testing.T, f *svcFixture, result *contract.Result) {
	t.Helper()
	if result.Error == nil {
		return
	}
	data, err := os.ReadFile(trustFixtures + "../interfaces.json")
	if err != nil {
		t.Fatal(err)
	}
	var interfaces struct {
		Errors struct {
			Codes map[string]struct {
				Outcomes []contract.Outcome
				Exit     int
			}
		}
	}
	if err := json.Unmarshal(data, &interfaces); err != nil {
		t.Fatal(err)
	}
	row, ok := interfaces.Errors.Codes[result.Error.Code]
	if !ok {
		t.Fatalf("code %q is not in the contract", result.Error.Code)
	}
	if !slices.Contains(row.Outcomes, result.Outcome) || result.ExitCode() != row.Exit {
		t.Errorf("%s: outcome %s exit %d, the contract says %v and %d", result.Error.Code, result.Outcome, result.ExitCode(), row.Outcomes, row.Exit)
	}
	if !slices.Contains(result.Evidence, "operation-record:"+result.RequestID) {
		return
	}
	records, err := f.store.List()
	if err != nil {
		t.Fatal(err)
	}
	for _, record := range records {
		// LC-372: a container that cannot be unpaused keeps the record open
		open := !IsTerminal(record.State) && strings.Contains(result.Error.Message, "cannot be unpaused")
		if record.OperationID == result.RequestID && !open && record.State != TerminalState(result.Outcome) {
			t.Errorf("record state %s for outcome %s", record.State, result.Outcome)
		}
	}
}
