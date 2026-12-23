package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/projectious-work/aibox/internal/lifecycle"
	"github.com/projectious-work/aibox/internal/mcpserver"
	"github.com/projectious-work/aibox/internal/process"
	"github.com/projectious-work/aibox/internal/settings"
)

// probeBox answers the children of the operator doctor as the test says: a line that matches a key is
// answered by its function, every other line as a healthy engine without environments.
type probeBox struct {
	mu      sync.Mutex
	calls   []string
	answers map[string]func(ctx context.Context) (process.Output, error)
}

func (b *probeBox) Run(ctx context.Context, req process.Request) (process.Output, error) {
	line := filepath.Base(req.Executable) + " " + strings.Join(req.Arguments, " ")
	b.mu.Lock()
	b.calls = append(b.calls, line)
	b.mu.Unlock()
	for key, answer := range b.answers {
		if strings.Contains(line, key) {
			return answer(ctx)
		}
	}
	out := ""
	switch {
	case strings.HasSuffix(line, "--version"):
		out = lifecycle.DevcontainerVersion + "\n"
	case strings.Contains(line, "info --format {{.ID}}"):
		out = "FAKE:ENGN:0001\n"
	case strings.Contains(line, "context inspect"):
		out = "unix:///var/run/docker.sock\n"
	}
	return process.Output{Stdout: out, StdoutBytes: uint64(len(out))}, nil
}

func exits(code int) func(context.Context) (process.Output, error) {
	return func(context.Context) (process.Output, error) {
		return process.Output{ExitCode: code, Stderr: "boom"}, errors.New("exit status")
	}
}

func hangs(ctx context.Context) (process.Output, error) {
	<-ctx.Done()
	return process.Output{}, ctx.Err()
}

// operatorFindings runs aibox doctor --context operator with the fake children and returns the findings by code.
func operatorFindings(t *testing.T, box *probeBox, bound time.Duration, prepare func(h *harness)) (map[string][]map[string]any, map[string]any, time.Duration) {
	t.Helper()
	h, policy := lifecycleHarness(t)
	if prepare != nil {
		prepare(h)
	}
	h.stdout.Reset()
	h.stderr.Reset()
	started := time.Now()
	run(host{args: []string{"doctor", "--context", "operator", "--project", h.project, "--runtime-context", "fake", "--policy", policy, "--format", "json", "--request-id", "probes-1"},
		environ: h.environ, workDir: h.work, stdout: &h.stdout, stderr: &h.stderr, files: settings.OSFileSystem{},
		now: time.Now, goos: "linux", serveMCP: mcpserver.Serve, stdin: bytes.NewReader(nil),
		seams: func(cfg *lifecycle.Config) {
			cfg.Runner = box
			cfg.ProbeTimeout = bound
			cfg.Resolve = func(path, _ string, _ process.Search) (process.ExecutableIdentity, error) {
				sum := sha256.Sum256([]byte(path))
				return process.ExecutableIdentity{Path: path, Digest: "sha256:" + hex.EncodeToString(sum[:])}, nil
			}
		}})
	elapsed := time.Since(started)
	result := h.result()
	byCode := map[string][]map[string]any{}
	data, _ := result["data"].(map[string]any)
	list, _ := data["findings"].([]any)
	for _, f := range list {
		finding := f.(map[string]any)
		code, _ := finding["code"].(string)
		byCode[code] = append(byCode[code], finding)
	}
	return byCode, result, elapsed
}

func reasonOf(finding map[string]any) string {
	message, _ := finding["message"].(string)
	if i := strings.Index(message, "]"); strings.HasPrefix(message, "[") && i > 0 {
		return message[1:i]
	}
	return ""
}

func expect(t *testing.T, got map[string][]map[string]any, code, status, reason string) {
	t.Helper()
	list := got[code]
	if len(list) != 1 || list[0]["status"] != status || reasonOf(list[0]) != reason {
		t.Errorf("%s: %v, want %s %s", code, list, status, reason)
	}
}

// F16: a launcher that crashes is not a version mismatch; an endpoint that cannot be read is not a changed
// endpoint; a listing that fails is not an engine that is down.
func TestOperatorProbesNameTheTrueCause(t *testing.T) {
	got, _, _ := operatorFindings(t, &probeBox{answers: map[string]func(context.Context) (process.Output, error){"--version": exits(1)}}, 0, nil)
	expect(t, got, "runtime.devcontainer-cli", "unavailable", "probe_failed")

	got, _, _ = operatorFindings(t, &probeBox{answers: map[string]func(context.Context) (process.Output, error){"context inspect": exits(1)}}, 0, nil)
	expect(t, got, "runtime.engine", "passed", "ok")
	expect(t, got, "runtime.endpoint", "unavailable", "probe_failed")
	expect(t, got, "environment.state", "skipped", "prerequisite_failed")

	got, _, _ = operatorFindings(t, &probeBox{answers: map[string]func(context.Context) (process.Output, error){"ps -a": exits(1)}}, 0, nil)
	expect(t, got, "runtime.engine", "passed", "ok")
	expect(t, got, "runtime.endpoint", "passed", "ok")
	expect(t, got, "environment.state", "unavailable", "probe_failed")
	expect(t, got, "environment.drift", "skipped", "prerequisite_failed")

	got, _, _ = operatorFindings(t, &probeBox{answers: map[string]func(context.Context) (process.Output, error){"info --format": exits(1)}}, 0, nil)
	expect(t, got, "runtime.engine", "failed", "engine_unreachable")
}

// F6: a probe that hangs reaches its bound; it is unavailable with its reason, the run goes on and the findings of
// the other checks are returned.
func TestHungProbesAreUnavailableAndTheRunGoesOn(t *testing.T) {
	box := &probeBox{answers: map[string]func(context.Context) (process.Output, error){"--version": hangs, "info --format": hangs}}
	got, result, elapsed := operatorFindings(t, box, 300*time.Millisecond, nil)
	if result["outcome"] != "succeeded" {
		t.Fatalf("%v", result)
	}
	expect(t, got, "runtime.devcontainer-cli", "unavailable", "probe_failed")
	expect(t, got, "runtime.engine", "unavailable", "probe_failed")
	expect(t, got, "runtime.endpoint", "skipped", "prerequisite_failed")
	expect(t, got, "project.definition", "passed", "ok")
	expect(t, got, "operation.records", "passed", "ok")
	if elapsed > 3*time.Second {
		t.Fatalf("the run took %s", elapsed)
	}
	if data, _ := result["data"].(map[string]any); data["complete"] != false {
		t.Fatalf("complete = %v", data["complete"])
	}
}

// F3: a record store that exists and cannot be read is unavailable, never "no interrupted operation".
func TestUnreadableRecordStoreIsUnavailable(t *testing.T) {
	got, _, _ := operatorFindings(t, &probeBox{}, 0, func(h *harness) {
		// a regular file where the directory of the records belongs
		h.write(filepath.Join(h.home, ".local", "state", "aibox", "operations"), "not a directory")
	})
	expect(t, got, "operation.records", "unavailable", "probe_failed")
	got, _, _ = operatorFindings(t, &probeBox{}, 0, nil)
	expect(t, got, "operation.records", "passed", "ok")
}

// F4/F3: an environment that exists has no record of its creation here: the drift is unknown, not "none".
func TestDriftWithoutACreationRecordIsUnavailable(t *testing.T) {
	const id = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
	var root string
	box := &probeBox{answers: map[string]func(context.Context) (process.Output, error){
		"ps -a": func(context.Context) (process.Output, error) { return process.Output{Stdout: id + "\n"}, nil },
		"inspect --type container": func(context.Context) (process.Output, error) {
			return process.Output{Stdout: `[{"Id":"` + id + `","Name":"/x","Created":"2026-12-01T00:00:00Z","State":{"Status":"running","Running":true},"Config":{"Labels":{"devcontainer.local_folder":"` + root + `"}}}]`}, nil
		},
	}}
	got, _, _ := operatorFindings(t, box, 0, func(h *harness) { root, _ = filepath.EvalSymlinks(h.project) })
	expect(t, got, "environment.state", "passed", "ok")
	expect(t, got, "environment.drift", "unavailable", "probe_failed")
}

// m38: an endpoint that is not a unix socket is not the endpoint of the policy, whatever its fingerprint.
func TestEndpointThatIsNotAUnixSocketIsChanged(t *testing.T) {
	box := &probeBox{answers: map[string]func(context.Context) (process.Output, error){
		"context inspect": func(context.Context) (process.Output, error) {
			return process.Output{Stdout: "tcp://127.0.0.1:2375\n"}, nil
		},
	}}
	got, _, _ := operatorFindings(t, box, 0, nil)
	expect(t, got, "runtime.endpoint", "failed", "fingerprint_changed")
	expect(t, got, "environment.state", "skipped", "prerequisite_failed")
}
