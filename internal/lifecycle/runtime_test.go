package lifecycle

import (
	"context"
	"errors"
	"strings"
	"testing"

	"github.com/projectious-work/aibox/internal/process"
)

const (
	testRoot   = "/work/proj"
	testConfig = "/work/proj/.devcontainer/devcontainer.json"
)

func probeContext() RuntimeContext {
	return RuntimeContext{Name: "fake", Kind: "docker", EndpointFingerprint: EndpointFingerprint(fakeEngine)}
}

func TestEndpointFingerprintGolden(t *testing.T) {
	// the fingerprint of the engine ID of the frozen scenarios
	if got := EndpointFingerprint(fakeEngine + "\n"); got != "sha256:b9330635f527b10610ae15fa472aa510fb47f552e9cf61ca27bb71d943013cee" {
		t.Fatalf("fingerprint %s", got)
	}
}

func TestChildEnvironment(t *testing.T) {
	environ := []string{"PATH=/x", "HOME=/h", "DOCKER_HOST=unix:///run/d.sock", "TERM=xterm", "AIBOX_X=1", "SSH_AUTH_SOCK=/s", "DOCKER_CONFIG=/c", "DOCKER_CONTEXT=c"}
	mustEqual(t, ChildEnvironment("/opt/rt/docker", "/home/u", environ, false),
		[]string{"PATH=/opt/rt:/usr/local/bin:/usr/bin:/bin", "HOME=/home/u", "LANG=C.UTF-8", "DOCKER_HOST=unix:///run/d.sock"})
	mustEqual(t, ChildEnvironment("/opt/rt/docker", "/home/u", environ, true),
		[]string{"PATH=/opt/rt:/usr/local/bin:/usr/bin:/bin", "HOME=/home/u", "LANG=C.UTF-8", "DOCKER_HOST=unix:///run/d.sock", "TERM=xterm"})
	remote := ChildEnvironment("/opt/rt/docker", "/home/u", []string{"DOCKER_HOST=tcp://h:1"}, false)
	for _, e := range remote {
		if strings.HasPrefix(e, "DOCKER_HOST") {
			t.Fatal("a non-unix DOCKER_HOST is passed")
		}
	}
}

func TestDelegatedArgv(t *testing.T) {
	f := newFakeBox()
	rt := newTestRuntime(f, testRoot, testConfig)
	base := []string{"--workspace-folder", testRoot, "--config", testConfig, "--docker-path", fakeRuntime}
	cases := []struct {
		command string
		opts    BuildOptions
		id      string
		want    []string
	}{
		{"build", BuildOptions{FrozenLockfile: true}, "", append(append([]string{"build"}, base...), "--frozen-lockfile")},
		{"build", BuildOptions{NoCache: true, FrozenLockfile: true}, "", append(append([]string{"build"}, base...), "--no-cache", "--frozen-lockfile")},
		{"up", BuildOptions{NoCache: true}, "", append(append([]string{"up"}, base...), "--mount-workspace-git-root", "false", "--build-no-cache")},
		{"up", BuildOptions{}, "", append(append([]string{"up"}, base...), "--mount-workspace-git-root", "false")},
		{"up", BuildOptions{Compose: true, FrozenLockfile: true}, "", append(append([]string{"up"}, base...), "--docker-compose-path", "/fake/bin/docker-compose", "--mount-workspace-git-root", "false", "--frozen-lockfile")},
		{"exec", BuildOptions{Compose: true}, hexID("a"), append(append([]string{"exec"}, base...), "--docker-compose-path", "/fake/bin/docker-compose", "--mount-workspace-git-root", "false", "--container-id", hexID("a"), "bash")},
	}
	for _, c := range cases {
		got, err := rt.DelegatedArgv(c.command, c.opts, c.id)
		if err != nil {
			t.Fatal(err)
		}
		mustEqual(t, got, c.want)
		for _, banned := range []string{"--id-label", "--remove-existing-container", "--override-config"} {
			for _, a := range got {
				if a == banned {
					t.Fatalf("%s is passed", banned)
				}
			}
		}
	}
	rt.Tools.Compose = ""
	_, err := rt.DelegatedArgv("up", BuildOptions{Compose: true}, "")
	if code, _, _, _, _ := RefusalFor(err); code != CodeDependencyMissing {
		t.Fatalf("missing compose: %v", err)
	}
	if _, err := rt.DelegatedArgv("exec", BuildOptions{}, "abc"); err == nil {
		t.Fatal("exec accepted a short ID")
	}
}

func TestProbeOrderAndRefusals(t *testing.T) {
	f := newFakeBox()
	rt := newTestRuntime(f, testRoot, testConfig)
	engine, err := rt.Probe(context.Background(), probeContext())
	if err != nil {
		t.Fatal(err)
	}
	mustEqual(t, f.callLines(), []string{"devcontainer --version", "docker context inspect --format {{.Endpoints.docker.Host}}", "docker info --format {{.ID}}"})
	if engine.Fingerprint != EndpointFingerprint(fakeEngine) || engine.Context != "fake" || engine.Kind != "docker" {
		t.Fatalf("engine %+v", engine)
	}

	code := func(err error) string { c, _, _, _, _ := RefusalFor(err); return c }
	pod := probeContext()
	pod.Kind = "podman"
	f.reset()
	_, err = rt.Probe(context.Background(), pod)
	if code(err) != CodeDependencyIncompat || len(f.callLines()) != 0 {
		t.Fatalf("podman: %v, calls %v", err, f.callLines())
	}
	f.endpoint = "tcp://host:2375"
	if _, err = rt.Probe(context.Background(), probeContext()); code(err) != CodeRemoteRuntime {
		t.Fatalf("remote: %v", err)
	}
	f.endpoint = "unix:///var/run/docker.sock"
	f.engineID = "OTHER"
	if _, err = rt.Probe(context.Background(), probeContext()); code(err) != CodeIdentityChanged {
		t.Fatalf("fingerprint: %v", err)
	}
	f.engineID = fakeEngine
	f.version = "0.88.0"
	if _, err = rt.Probe(context.Background(), probeContext()); code(err) != CodeDependencyIncompat {
		t.Fatalf("version: %v", err)
	}
	f.version = DevcontainerVersion
	rt.Runner = startFailer{}
	if _, err = rt.Probe(context.Background(), probeContext()); code(err) != CodeDependencyMissing {
		t.Fatalf("start failure: %v", err)
	}
}

func TestNativeArgvIsExact(t *testing.T) {
	f := newFakeBox()
	rt := newTestRuntime(f, testRoot, testConfig)
	id := hexID("a")
	name := "aibox-home-" + strings.Repeat("0", 52)
	f.add(&fakeContainer{ID: id, Status: "exited", Labels: map[string]string{}})
	f.volumes[name] = true
	ctx := context.Background()
	if err := rt.Stop(ctx, id); err != nil {
		t.Fatal(err)
	}
	if err := rt.Remove(ctx, id); err != nil {
		t.Fatal(err)
	}
	if err := rt.RemoveVolume(ctx, name); err != nil {
		t.Fatal(err)
	}
	mustEqual(t, f.callLines(), []string{"docker stop --time 10 " + id, "docker rm " + id, "docker volume rm " + name})
	for _, bad := range []string{"name", id[:12], id + "x", "-f", ""} {
		if rt.Stop(ctx, bad) == nil || rt.Remove(ctx, bad) == nil {
			t.Fatalf("%q accepted as a container", bad)
		}
	}
	for _, bad := range []string{"aibox-home-x", "--all", name + "a", "aibox-home-" + strings.Repeat("w", 52)} {
		if rt.RemoveVolume(ctx, bad) == nil {
			t.Fatalf("%q accepted as a volume", bad)
		}
	}
	if len(f.callLines()) != 3 {
		t.Fatalf("a guarded call reached the runtime: %v", f.callLines())
	}
}

func TestInspectAbsentAndVolumeAbsent(t *testing.T) {
	f := newFakeBox()
	rt := newTestRuntime(f, testRoot, testConfig)
	if _, err := rt.Inspect(context.Background(), hexID("b")); !errors.Is(err, ErrNotFound) {
		t.Fatalf("absent container: %v", err)
	}
	mustEqual(t, f.callLines(), []string{"docker inspect --type container " + hexID("b"), "docker ps -a --no-trunc --filter id=" + hexID("b") + " --format {{.ID}}"})
	v, err := rt.InspectVolume(context.Background(), "aibox-home-"+strings.Repeat("0", 52))
	if v != nil || err != nil {
		t.Fatalf("absent volume: %v %v", v, err)
	}
	f.fail["docker volume inspect"] = 1
	f.volumes["aibox-home-"+strings.Repeat("0", 52)] = true
	// a failure that does not say "no such volume" is not absence
	f.hook = func(a []string) (string, string, int, bool) {
		if a[1] == "volume" {
			return "", "permission denied", 1, true
		}
		return "", "", 0, false
	}
	if v, err := rt.InspectVolume(context.Background(), "aibox-home-"+strings.Repeat("0", 52)); err == nil || v != nil {
		t.Fatal("a failed volume inspection was read as absence")
	}
}

func TestDecodeDevcontainer(t *testing.T) {
	id := hexID("c")
	mustEqual(t, decodeDevcontainer(`{"outcome":"success","imageName":["a:1","b:2"]}`), DevcontainerOutput{Outcome: "success", ImageNames: []string{"a:1", "b:2"}})
	mustEqual(t, decodeDevcontainer(`{"outcome":"success","imageName":"a:1"}`), DevcontainerOutput{Outcome: "success", ImageNames: []string{"a:1"}})
	mustEqual(t, decodeDevcontainer("log\n{\"outcome\":\"success\",\"containerId\":\""+id+"\",\"remoteUser\":\"x\"}\n"), DevcontainerOutput{Outcome: "success", ContainerID: id})
	mustEqual(t, decodeDevcontainer(`{"outcome":"success","containerId":"short"}`), DevcontainerOutput{Outcome: "success"})
	mustEqual(t, decodeDevcontainer("not json"), DevcontainerOutput{})
}

func TestChildEventsAndExitError(t *testing.T) {
	f := newFakeBox()
	rt := newTestRuntime(f, testRoot, testConfig)
	var events []ChildEvent
	rt.OnChild = func(e ChildEvent) { events = append(events, e) }
	f.fail["docker stop"] = 3
	err := rt.Stop(context.Background(), hexID("a"))
	var exit *ExitError
	if !errors.As(err, &exit) || exit.Code != 3 {
		t.Fatalf("stop error %v", err)
	}
	if len(events) != 2 || events[0].Finished || !events[1].Finished || events[1].ExitCode != 3 || events[1].StderrTail != "failed" || events[0].Subcommand != "stop" {
		t.Fatalf("events %+v", events)
	}
}

type startFailer struct{}

func (startFailer) Run(context.Context, process.Request) (process.Output, error) {
	return process.Output{}, errors.New("fork/exec: no such file")
}
