package lifecycle

import (
	"context"
	"strings"
	"testing"
)

func nativeSpec() EnvSpec { return EnvSpec{Root: testRoot, ConfigPath: testConfig} }

func labelsFor(extra map[string]string) map[string]string {
	l := map[string]string{LabelLocalFolder: testRoot, LabelConfigFile: testConfig}
	for k, v := range extra {
		l[k] = v
	}
	return l
}

func TestDiscoverNative(t *testing.T) {
	f := newFakeBox()
	rt := newTestRuntime(f, testRoot, testConfig)
	ctx := context.Background()

	d, err := rt.Discover(ctx, nativeSpec())
	if err != nil || d.State() != StateAbsent || d.Err() != nil {
		t.Fatalf("empty: %v %+v", err, d)
	}
	mustEqual(t, f.callLines(), []string{"docker ps -a --no-trunc --filter label=devcontainer.local_folder=" + testRoot + " --format {{.ID}}"})

	// a container of another configuration of the same root is no candidate;
	// one without the config label is
	f.add(&fakeContainer{ID: hexID("1"), Status: "running", Labels: labelsFor(map[string]string{LabelConfigFile: "/other.json"})})
	f.add(&fakeContainer{ID: hexID("2"), Status: "exited", Labels: map[string]string{LabelLocalFolder: testRoot}})
	d, err = rt.Discover(ctx, nativeSpec())
	if err != nil || d.Primary() == nil || d.Primary().ID != hexID("2") || d.State() != StateStopped {
		t.Fatalf("one candidate: %v %+v", err, d)
	}

	// two candidates: ambiguous, none selected
	f.add(&fakeContainer{ID: hexID("3"), Status: "running", Labels: labelsFor(nil)})
	d, err = rt.Discover(ctx, nativeSpec())
	if err != nil || d.Primary() != nil || d.State() != StateAmbiguous {
		t.Fatalf("two candidates: %v %+v", err, d)
	}
	if code, _, _, _, _ := RefusalFor(d.Err()); code != CodeAmbiguous {
		t.Fatalf("err %v", d.Err())
	}
}

func TestStateMapping(t *testing.T) {
	for status, want := range map[string]string{"running": "running", "created": "stopped", "exited": "stopped", "paused": "unknown", "restarting": "unknown", "removing": "unknown", "dead": "unknown"} {
		if got := MapState(status); got != want {
			t.Errorf("%s -> %s", status, got)
		}
	}
}

func TestSignatureDetectsIdentityChange(t *testing.T) {
	f := newFakeBox()
	rt := newTestRuntime(f, testRoot, testConfig)
	f.add(&fakeContainer{ID: hexID("1"), Status: "running", Labels: labelsFor(nil)})
	a, _ := rt.Discover(context.Background(), nativeSpec())
	b, _ := rt.Discover(context.Background(), nativeSpec())
	if a.Signature() != b.Signature() {
		t.Fatal("equal discoveries differ")
	}
	delete(f.containers, hexID("1"))
	f.add(&fakeContainer{ID: hexID("2"), Status: "running", Labels: labelsFor(nil)})
	c, _ := rt.Discover(context.Background(), nativeSpec())
	if a.Signature() == c.Signature() {
		t.Fatal("a recreated container has the same signature")
	}
}

func TestRecheck(t *testing.T) {
	f := newFakeBox()
	rt := newTestRuntime(f, testRoot, testConfig)
	spec := nativeSpec()
	f.add(&fakeContainer{ID: hexID("1"), Status: "running", Labels: labelsFor(nil)})
	f.add(&fakeContainer{ID: hexID("2"), Status: "running", Labels: map[string]string{LabelLocalFolder: "/else"}})
	if _, err := rt.Recheck(context.Background(), spec, hexID("1"), true); err != nil {
		t.Fatal(err)
	}
	for _, id := range []string{hexID("2"), hexID("3")} {
		_, err := rt.Recheck(context.Background(), spec, id, true)
		if code, _, _, _, _ := RefusalFor(err); code != CodeIdentityChanged {
			t.Fatalf("%s: %v", id[:1], err)
		}
	}
}

// composeEnv builds a Compose definition with services app and db in project
// lcproj, as the scenario s17 does.
func composeEnv(t *testing.T) (*Definition, EnvSpec) {
	t.Helper()
	root := composeRoot(t, map[string]string{
		".devcontainer/compose.yaml": "name: lcproj\nservices:\n  app:\n    image: x\n  db:\n    image: y\n",
	}, "compose.yaml")
	def, err := LoadDefinition(root, nil)
	if err != nil {
		t.Fatal(err)
	}
	if def.Compose == nil || def.Compose.ProjectName != "lcproj" {
		t.Fatalf("compose %+v", def.Compose)
	}
	return def, EnvSpec{Root: def.Root, ConfigPath: def.ConfigPath, Compose: def.Compose}
}

func composeLabels(def *Definition, service string, extra map[string]string) map[string]string {
	c := def.Compose
	l := map[string]string{
		LabelComposeProj: c.ProjectName, LabelComposeSvc: service, LabelComposeOneoff: "False",
		"com.docker.compose.project.working_dir":  c.WorkingDir,
		"com.docker.compose.project.config_files": def.Root + "/.devcontainer/compose.yaml,/var/tmp/devcontainercli/docker-compose.devcontainer.containerFeatures-1700000000000.yml",
	}
	for k, v := range extra {
		l[k] = v
	}
	return l
}

func TestDiscoverComposeMembersAndOrphans(t *testing.T) {
	def, spec := composeEnv(t)
	f := newFakeBox()
	rt := newTestRuntime(f, def.Root, def.ConfigPath)
	f.add(&fakeContainer{ID: hexID("1"), Status: "running", Labels: composeLabels(def, "app", map[string]string{LabelLocalFolder: def.Root, LabelConfigFile: def.ConfigPath})})
	f.add(&fakeContainer{ID: hexID("2"), Status: "running", Labels: composeLabels(def, "db", nil)})
	f.add(&fakeContainer{ID: hexID("d"), Status: "running", Labels: composeLabels(def, "old", nil)})
	other := composeLabels(def, "db", map[string]string{LabelComposeProj: "other"})
	f.add(&fakeContainer{ID: hexID("e"), Status: "running", Labels: other})

	d, err := rt.Discover(context.Background(), spec)
	if err != nil {
		t.Fatal(err)
	}
	if d.Primary() == nil || len(d.Members) != 1 || d.Members[0].ID != hexID("2") || len(d.Orphans) != 1 || d.Orphans[0].ID != hexID("d") || d.Shared {
		t.Fatalf("discovery %+v", d)
	}
	// the call shape of scenario s17: the primary is not inspected twice
	want := []string{
		"docker ps -a --no-trunc --filter label=devcontainer.local_folder=" + def.Root + " --format {{.ID}}",
		"docker inspect --type container " + hexID("1"),
		"docker ps -a --no-trunc --filter label=com.docker.compose.project=lcproj --format {{.ID}}",
		"docker inspect --type container " + hexID("2"),
		"docker inspect --type container " + hexID("d"),
	}
	mustEqual(t, f.callLines(), want)
}

func TestDiscoverComposeShared(t *testing.T) {
	def, spec := composeEnv(t)
	f := newFakeBox()
	rt := newTestRuntime(f, def.Root, def.ConfigPath)
	f.add(&fakeContainer{ID: hexID("1"), Status: "running", Labels: composeLabels(def, "app", map[string]string{LabelLocalFolder: def.Root, LabelConfigFile: def.ConfigPath})})
	f.add(&fakeContainer{ID: hexID("2"), Status: "running", Labels: composeLabels(def, "db", nil)})
	// s18: another workspace's container in the same project
	f.add(&fakeContainer{ID: hexID("d"), Status: "running", Labels: composeLabels(def, "app2", map[string]string{LabelLocalFolder: "/other/project", LabelConfigFile: "/other/project/.devcontainer/devcontainer.json"})})
	d, err := rt.Discover(context.Background(), spec)
	if err != nil || !d.Shared || d.State() != StateAmbiguous {
		t.Fatalf("%v %+v", err, d)
	}
	if code, _, _, _, _ := RefusalFor(d.Err()); code != CodeAmbiguous {
		t.Fatalf("err %v", d.Err())
	}

	// a container that carries a service of this environment but fails LC-351
	delete(f.containers, hexID("d"))
	f.add(&fakeContainer{ID: hexID("f"), Status: "running", Labels: composeLabels(def, "db", map[string]string{"com.docker.compose.project.working_dir": "/elsewhere"})})
	d, _ = rt.Discover(context.Background(), spec)
	if !d.Shared {
		t.Fatal("a failing label set that carries a service of the environment is not shared")
	}
	// a member of another recorded environment
	delete(f.containers, hexID("f"))
	spec.RecordedElsewhere = func(id string) bool { return id == hexID("2") }
	d, _ = rt.Discover(context.Background(), spec)
	if !d.Shared || len(d.SharedWith) != 1 {
		t.Fatalf("recorded elsewhere: %+v", d)
	}
}

func TestComposePrimaryLabelsLC349(t *testing.T) {
	def, spec := composeEnv(t)
	for name, mutate := range map[string]func(map[string]string){
		"project missing": func(l map[string]string) { delete(l, LabelComposeProj) },
		"service missing": func(l map[string]string) { delete(l, LabelComposeSvc) },
		"project differs": func(l map[string]string) { l[LabelComposeProj] = "other" },
		"service differs": func(l map[string]string) { l[LabelComposeSvc] = "db" },
	} {
		f := newFakeBox()
		rt := newTestRuntime(f, def.Root, def.ConfigPath)
		labels := composeLabels(def, "app", map[string]string{LabelLocalFolder: def.Root, LabelConfigFile: def.ConfigPath})
		mutate(labels)
		f.add(&fakeContainer{ID: hexID("1"), Status: "running", Labels: labels})
		_, err := rt.Discover(context.Background(), spec)
		code, _, message, _, _ := RefusalFor(err)
		if code != CodeUnsupportedDefinition || !strings.Contains(message, "com.docker.compose.") {
			t.Errorf("%s: %v", name, err)
		}
	}
}

func TestPreUpCheckLC350(t *testing.T) {
	def, spec := composeEnv(t)
	f := newFakeBox()
	rt := newTestRuntime(f, def.Root, def.ConfigPath)
	// a checkout of the same directory name owns the project containers (s19)
	foreign := composeLabels(def, "app", map[string]string{LabelLocalFolder: "/OTHER/ROOT", LabelConfigFile: "/OTHER/ROOT/.devcontainer/devcontainer.json"})
	f.add(&fakeContainer{ID: hexID("2"), Status: "running", Labels: foreign})
	_, err := rt.PreUpCheck(context.Background(), spec)
	if code, _, _, _, _ := RefusalFor(err); code != CodeAmbiguous {
		t.Fatalf("foreign: %v", err)
	}
	// the same container is proven by an ID of a record of this environment
	spec.RecordedIDs = map[string]bool{hexID("2"): true}
	if _, err := rt.PreUpCheck(context.Background(), spec); err != nil {
		t.Fatalf("recorded: %v", err)
	}
	// no container: nothing to refuse
	delete(f.containers, hexID("2"))
	spec.RecordedIDs = nil
	if _, err := rt.PreUpCheck(context.Background(), spec); err != nil {
		t.Fatal(err)
	}
	// a native definition has no pre-up check and runs no call
	f.reset()
	if _, err := rt.PreUpCheck(context.Background(), nativeSpec()); err != nil || len(f.callLines()) != 0 {
		t.Fatal("native pre-up check ran")
	}
}
