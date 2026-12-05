//go:build unix

package harnessstate

import (
	"bytes"
	"context"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"syscall"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
)

// ProbeConfig holds the places the probe looks at. The shipped aibox-harness
// uses BinDir and the process $HOME; only the test executable replaces them.
type ProbeConfig struct {
	BinDir string
	Home   string
}

const (
	versionTimeout  = 10 * time.Second
	versionMaxBytes = 4096
)

var runtimeSockets = []string{"/var/run/docker.sock", "/run/docker.sock", "/run/podman/podman.sock"}

// Probe adds binaryPresent, binaryVersionMatches, the probe object and the
// probe findings to a static projection (launcher.commands.plan.probe). It is
// read-only apart from running `--version` once per present harness.
func Probe(state *contract.HarnessState, config ProbeConfig) *contract.HarnessState {
	probed := *state
	probed.Probed = true
	probed.Harnesses = append([]contract.HarnessEntry(nil), state.Harnesses...)
	var found []finding
	for index := range probed.Harnesses {
		entry := &probed.Harnesses[index]
		identity, _ := Lookup(entry.ID)
		if identity.HostOnly {
			// SD-2: a host-only identity has no container executable, so neither member is present.
			continue
		}
		present := false
		entry.BinaryPresent = &present
		path := filepath.Join(config.BinDir, identity.Binary)
		switch Executable(path) {
		case executableYes:
			present = true
			matches := versionMatches(path, identity.Pin)
			entry.BinaryVersionMatches = matches
			if matches.Known && !matches.Value {
				found = append(found, finding{"binary_version_mismatch", entry.ID})
			}
		case executableNo:
			found = append(found, finding{"binary_not_executable", entry.ID})
			entry.BinaryVersionMatches = &contract.TriBool{}
		default:
			found = append(found, finding{"binary_missing", entry.ID})
			entry.BinaryVersionMatches = &contract.TriBool{}
		}
		if config.Home != "" {
			if _, err := os.Lstat(filepath.Join(config.Home, ".local", "bin", identity.Binary)); err == nil {
				found = append(found, finding{"home_copy_present", entry.ID})
			}
		}
	}
	visible := runtimeEndpointVisible()
	if visible {
		found = append(found, finding{code: "runtime_endpoint_visible"})
	}
	probed.Probe = &contract.HarnessProbe{BinDir: config.BinDir, RuntimeEndpointVisible: visible}
	probed.Findings = append(append([]contract.HarnessFinding(nil), state.Findings...), orderFindings(found, probeFindingOrder)...)
	return &probed
}

// ExecutableState is the result of looking at a path of a harness executable.
type ExecutableState int

const (
	executableMissing ExecutableState = iota
	executableNo
	executableYes
)

// Exported names of the three states.
const (
	Missing       = executableMissing
	NotExecutable = executableNo
	IsExecutable  = executableYes
)

// Executable reports whether path, with symbolic links followed (the pi
// executable is a link), is a regular file that the current user can execute.
func Executable(path string) ExecutableState {
	info, err := os.Stat(path)
	if err != nil {
		return executableMissing
	}
	if !info.Mode().IsRegular() || info.Mode().Perm()&0o111 == 0 || syscall.Access(path, 1) != nil {
		return executableNo
	}
	return executableYes
}

func runtimeEndpointVisible() bool {
	if os.Getenv("DOCKER_HOST") != "" || os.Getenv("CONTAINER_HOST") != "" {
		return true
	}
	for _, socket := range runtimeSockets {
		if _, err := os.Stat(socket); err == nil {
			return true
		}
	}
	return false
}

type limited struct {
	buffer bytes.Buffer
}

func (l *limited) Write(p []byte) (int, error) {
	if room := versionMaxBytes - l.buffer.Len(); room > 0 {
		if len(p) < room {
			room = len(p)
		}
		l.buffer.Write(p[:room])
	}
	return len(p), nil
}

// versionMatches runs `<path> --version` once under the limits of
// launcher.commands.plan.probe: stdin /dev/null, an environment of PATH, HOME
// and LANG only, 10 seconds, 4096 bytes of output. The result is unknown when
// the command timed out, failed to start or exited non-zero.
func versionMatches(path, pin string) *contract.TriBool {
	ctx, cancel := context.WithTimeout(context.Background(), versionTimeout)
	defer cancel()
	command := exec.CommandContext(ctx, path, "--version")
	command.Env = nil
	for _, name := range []string{"PATH", "HOME", "LANG"} {
		if value, ok := os.LookupEnv(name); ok {
			command.Env = append(command.Env, name+"="+value)
		}
	}
	if command.Env == nil {
		command.Env = []string{}
	}
	output := &limited{}
	command.Stdout, command.Stderr = output, output
	command.WaitDelay = time.Second
	command.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
	command.Cancel = func() error { return syscall.Kill(-command.Process.Pid, syscall.SIGKILL) }
	if err := command.Run(); err != nil {
		return &contract.TriBool{}
	}
	pattern := regexp.MustCompile(`(^|[^0-9.])` + regexp.QuoteMeta(pin) + `([^0-9]|$)`)
	return &contract.TriBool{Known: true, Value: pattern.Match(output.buffer.Bytes())}
}
