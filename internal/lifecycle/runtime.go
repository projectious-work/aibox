package lifecycle

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"path/filepath"
	"regexp"
	"slices"
	"sort"
	"strconv"
	"strings"
	"time"

	"github.com/projectious-work/aibox/internal/process"
	"github.com/projectious-work/aibox/internal/redact"
)

// DevcontainerVersion is delegation.devcontainer.version (LC-012).
const DevcontainerVersion = "0.89.0"

// stopSeconds is the argument of `stop --time` (delegation.runtime.argv.stop).
const stopSeconds = "10"

var (
	containerIDPattern = regexp.MustCompile(`^[0-9a-f]{64}$`)
	imageIDPattern     = regexp.MustCompile(`^sha256:[0-9a-f]{64}$`)
	volumeNamePattern  = regexp.MustCompile(`^aibox-home-[0-9a-v]{52}$`)
)

// ValidContainerID reports whether id is a full container ID (LC-040).
func ValidContainerID(id string) bool { return containerIDPattern.MatchString(id) }

// Runner runs one already-authorized child. process.Run is the production
// implementation; the tests substitute a fake that records argv.
type Runner interface {
	Run(ctx context.Context, req process.Request) (process.Output, error)
}

// ProcessRunner runs children through internal/process.
type ProcessRunner struct{}

// Run implements Runner.
func (ProcessRunner) Run(ctx context.Context, req process.Request) (process.Output, error) {
	return process.Run(ctx, req)
}

// ChildEvent is one child.started or child.finished observation (LC-203). The
// owner of the logger turns it into an event; no argument vector or
// environment value is part of it.
type ChildEvent struct {
	Tool       string // "devcontainer" or the base name of the runtime
	Subcommand string
	Finished   bool
	ExitCode   int
	StdoutSize uint64
	StderrSize uint64
	// StderrTail is set only for a finished child with a non-zero exit: at
	// most 2048 characters of the redacted tail.
	StderrTail string
}

// Tools are the resolved executables and the closed child environment of one
// operation (LC-013, LC-018). Paths come from the policy by ResolveExecutable
// and are never taken from a request or the project.
type Tools struct {
	Devcontainer string
	Runtime      string
	// Script is set where the launcher begins with `#!` (LC-011).
	Script *process.Script
	// Compose is policy.executables.compose resolved, "" where the policy has none.
	Compose string
	// Root is the canonical project root, the working directory of every child.
	Root string
	// Config is the canonical absolute path of the selected configuration.
	Config string
	// Env is the complete child environment; see ChildEnvironment.
	Env []string
}

// Runtime issues the fixed argument vectors of interfaces.json
// delegation.runtime and delegation.devcontainer. It decodes nothing but what
// the vectors document and decides no postcondition (LC-014).
type Runtime struct {
	Runner Runner
	Tools  Tools
	// OnChild, where set, receives child.started and child.finished.
	OnChild func(ChildEvent)
	// Redactor redacts the stderrTail; nil redacts shapes only.
	Redactor *redact.Redactor
	// Bound, where positive, is the context of each child of its own (limits.probeTimeoutSeconds): a child that
	// reaches it, or that cannot start because less than Bound remains of the run, gives ErrProbeBound.
	Bound time.Duration
}

// ErrProbeBound is the error of a probe that reached its bound or was not started for lack of time.
var ErrProbeBound = errors.New("the probe reached its bound")

// ChildEnvironment builds environment.child: PATH of the runtime directory
// then the system directories, HOME, LANG, DOCKER_HOST only where environ has
// a unix:// value, and TERM only for attach. Nothing else is passed.
func ChildEnvironment(runtimePath, home string, environ []string, attach bool) []string {
	env := []string{
		"PATH=" + strings.Join(childPath(runtimePath), ":"),
		"HOME=" + home,
		"LANG=C.UTF-8",
	}
	for _, entry := range environ {
		key, value, ok := strings.Cut(entry, "=")
		if !ok {
			continue
		}
		switch {
		case key == "DOCKER_HOST" && strings.HasPrefix(value, "unix://"):
			env = append(env, entry)
		case key == "TERM" && attach && value != "":
			env = append(env, entry)
		}
	}
	return env
}

// childPath are the folders of PATH of the child environment.
func childPath(runtimePath string) []string {
	return []string{filepath.Dir(runtimePath), "/usr/local/bin", "/usr/bin", "/bin"}
}

// InterpreterSearch is where the interpreter of an executable of the policy is
// looked up (OPC-097): in the PATH that the child gets with that runtime, and
// for the launcher in its own folder first.
func InterpreterSearch(runtimePath string, launcher bool) process.Search {
	if resolved, err := filepath.EvalSymlinks(runtimePath); err == nil {
		runtimePath = resolved
	}
	return process.Search{Launcher: launcher, PATH: childPath(runtimePath)}
}

// request is one child of the operation. A launcher that begins with `#!` is
// started by its interpreter, never through that line (OPC-098).
func (rt *Runtime) request(executable string, args []string) process.Request {
	req := process.Request{Executable: executable, Arguments: args, Directory: rt.Tools.Root, Environment: rt.Tools.Env}
	if script := rt.Tools.Script; script != nil && executable == rt.Tools.Devcontainer {
		req.Executable, req.Argument0 = script.Path, script.Arg0
		req.Arguments = []string{executable}
		if script.Word != "" {
			req.Arguments = []string{script.Word, executable}
		}
		req.Arguments = append(req.Arguments, args...)
	}
	return req
}

// ExitError is a child that ran and exited with a non-zero status.
type ExitError struct {
	Code   int
	Stderr string
}

func (e *ExitError) Error() string { return fmt.Sprintf("the child exited with status %d", e.Code) }

// StartError is a child that could not be started.
type StartError struct{ Err error }

func (e *StartError) Error() string { return "the child could not be started" }
func (e *StartError) Unwrap() error { return e.Err }

// CallResult is the redacted, bounded output of one successful child.
type CallResult struct {
	Stdout    string
	Stderr    string
	Truncated bool
	// StderrTruncated reports that standard error exceeded the retained tail.
	StderrTruncated bool
}

func toolName(path string) string { return filepath.Base(path) }

func subcommand(args []string) string {
	if len(args) == 0 {
		return ""
	}
	switch args[0] {
	case "volume", "image", "context":
		if len(args) > 1 {
			return args[0] + " " + args[1]
		}
	}
	return args[0]
}

func (rt *Runtime) call(ctx context.Context, executable string, args []string) (result CallResult, err error) {
	if rt.Bound > 0 {
		if deadline, ok := ctx.Deadline(); ok && time.Until(deadline) < rt.Bound {
			return CallResult{}, ErrProbeBound
		}
		parent := ctx
		var cancel context.CancelFunc
		ctx, cancel = context.WithTimeout(parent, rt.Bound)
		defer cancel()
		defer func() {
			if err != nil && ctx.Err() != nil && parent.Err() == nil {
				err = ErrProbeBound
			}
		}()
	}
	tool, sub := toolName(executable), subcommand(args)
	if tool == toolName(rt.Tools.Devcontainer) && executable == rt.Tools.Devcontainer {
		tool = "devcontainer"
	}
	if rt.OnChild != nil {
		rt.OnChild(ChildEvent{Tool: tool, Subcommand: sub})
	}
	out, err := rt.Runner.Run(ctx, rt.request(executable, args))
	result = CallResult{Stdout: out.Stdout, Stderr: out.Stderr, Truncated: out.StdoutTruncated, StderrTruncated: out.StderrTruncated}
	switch {
	case err == nil:
	case ctx.Err() != nil:
	case out.ExitCode != 0: // the child ran and exited; process.Run returned its ExitError
		err = &ExitError{Code: out.ExitCode, Stderr: out.Stderr}
	default:
		err = &StartError{Err: err}
	}
	if rt.OnChild != nil {
		event := ChildEvent{Tool: tool, Subcommand: sub, Finished: true, ExitCode: out.ExitCode, StdoutSize: out.StdoutBytes, StderrSize: out.StderrBytes}
		if err != nil && out.ExitCode != 0 {
			event.StderrTail = rt.Redactor.Tail(out.Stderr, 2048)
		}
		rt.OnChild(event)
	}
	return result, err
}

func (rt *Runtime) runtime(ctx context.Context, args ...string) (CallResult, error) {
	return rt.call(ctx, rt.Tools.Runtime, args)
}

// CheckVersion is LC-012: `<devcontainer> --version` must print exactly the
// pinned version. A launcher that cannot start is dependency_missing, any
// other mismatch dependency_incompatible.
func (rt *Runtime) CheckVersion(ctx context.Context) error {
	out, err := rt.call(ctx, rt.Tools.Devcontainer, []string{"--version"})
	var start *StartError
	switch {
	case errors.As(err, &start):
		return refuse(CodeDependencyMissing, "the Dev Container CLI launcher of the operator policy cannot be started")
	case err != nil && ctx.Err() != nil:
		return err
	case err != nil:
		return refuse(CodeDependencyIncompat, "the Dev Container CLI launcher did not report its version")
	}
	if strings.TrimSpace(out.Stdout) != DevcontainerVersion {
		return refuse(CodeDependencyIncompat, "the Dev Container CLI is not version "+DevcontainerVersion)
	}
	return nil
}

// Version states of the launcher of the Dev Container CLI.
const (
	VersionPinned  = "pinned"
	VersionMissing = "missing"
	VersionOther   = "other"
	// VersionCrashed is a launcher that started and did not answer with a version: it exited with an error or reached the bound.
	VersionCrashed = "crashed"
)

// VersionState is CheckVersion for a reader that must tell the causes apart (doctor@v3 DR-078).
func (rt *Runtime) VersionState(ctx context.Context) string {
	out, err := rt.call(ctx, rt.Tools.Devcontainer, []string{"--version"})
	var start *StartError
	switch {
	case errors.As(err, &start):
		return VersionMissing
	case err != nil:
		return VersionCrashed
	case strings.TrimSpace(out.Stdout) != DevcontainerVersion:
		return VersionOther
	}
	return VersionPinned
}

// Endpoint runs delegation.runtime.argv.endpoint.
func (rt *Runtime) Endpoint(ctx context.Context) (string, error) {
	out, err := rt.runtime(ctx, "context", "inspect", "--format", "{{.Endpoints.docker.Host}}")
	if err != nil {
		return "", err
	}
	return strings.TrimSpace(out.Stdout), nil
}

// EngineFingerprint runs delegation.runtime.argv.engineId and returns the
// endpoint fingerprint of LC-046: sha256: of `docker`, LF, the trimmed engine
// ID and LF.
func (rt *Runtime) EngineFingerprint(ctx context.Context) (string, error) {
	out, err := rt.runtime(ctx, "info", "--format", "{{.ID}}")
	if err != nil {
		return "", err
	}
	return EndpointFingerprint(out.Stdout), nil
}

// PsByLabel runs `ps -a --no-trunc --filter label=<label> --format {{.ID}}`
// and returns the full IDs, sorted ascending and without duplicates.
func (rt *Runtime) PsByLabel(ctx context.Context, label string) ([]string, error) {
	out, err := rt.runtime(ctx, "ps", "-a", "--no-trunc", "--filter", "label="+label, "--format", "{{.ID}}")
	if err != nil {
		return nil, err
	}
	return parseIDs(out.Stdout)
}

// Exists runs delegation.runtime.argv.exists for a full ID.
func (rt *Runtime) Exists(ctx context.Context, id string) (bool, error) {
	if !ValidContainerID(id) {
		return false, errors.New("not a full container ID")
	}
	out, err := rt.runtime(ctx, "ps", "-a", "--no-trunc", "--filter", "id="+id, "--format", "{{.ID}}")
	if err != nil {
		return false, err
	}
	ids, err := parseIDs(out.Stdout)
	if err != nil {
		return false, err
	}
	for _, found := range ids {
		if found == id {
			return true, nil
		}
	}
	return false, nil
}

// VolumeReferences runs delegation.runtime.argv.volumeReferences: the full
// IDs of every container, in any state, that references the named volume.
func (rt *Runtime) VolumeReferences(ctx context.Context, name string) ([]string, error) {
	if !volumeNamePattern.MatchString(name) {
		return nil, errors.New("not an exact home volume name")
	}
	out, err := rt.runtime(ctx, "ps", "-a", "--no-trunc", "--filter", "volume="+name, "--format", "{{.ID}}")
	if err != nil {
		return nil, err
	}
	return parseIDs(out.Stdout)
}

func parseIDs(text string) ([]string, error) {
	var ids []string
	seen := map[string]bool{}
	for _, line := range strings.Split(text, "\n") {
		line = strings.TrimSpace(line)
		if line == "" {
			continue
		}
		if !ValidContainerID(line) {
			return nil, errors.New("the runtime listed something that is not a full container ID")
		}
		if !seen[line] {
			seen[line] = true
			ids = append(ids, line)
		}
	}
	sort.Strings(ids)
	return ids, nil
}

// Stop is the native effect `stop --time 10 <ID>` (LC-031).
func (rt *Runtime) Stop(ctx context.Context, id string) error {
	if !ValidContainerID(id) {
		return errors.New("not a full container ID")
	}
	_, err := rt.runtime(ctx, "stop", "--time", stopSeconds, id)
	return err
}

// Remove is the native effect `rm <ID>` with no option (LC-031).
func (rt *Runtime) Remove(ctx context.Context, id string) error {
	if !ValidContainerID(id) {
		return errors.New("not a full container ID")
	}
	_, err := rt.runtime(ctx, "rm", id)
	return err
}

// RemoveVolume is the native effect `volume rm <NAME>` of a proven purge.
func (rt *Runtime) RemoveVolume(ctx context.Context, name string) error {
	if !volumeNamePattern.MatchString(name) {
		return errors.New("not an exact home volume name")
	}
	_, err := rt.runtime(ctx, "volume", "rm", name)
	return err
}

// BuildOptions are the two flags of the delegated `build` and `up`.
type BuildOptions struct {
	NoCache        bool
	FrozenLockfile bool
	// Compose is true for a Compose definition (LC-352).
	Compose bool
}

// DelegatedArgv builds delegation.devcontainer.argv for build, up and exec
// without the executable. For exec the container ID is required and the flags
// are ignored.
func (rt *Runtime) DelegatedArgv(command string, opts BuildOptions, containerID string) ([]string, error) {
	argv := []string{command, "--workspace-folder", rt.Tools.Root, "--config", rt.configPath(), "--docker-path", rt.Tools.Runtime}
	if opts.Compose {
		if rt.Tools.Compose == "" {
			return nil, refuse(CodeDependencyMissing, "the definition selects Compose and the operator policy names no executables.compose")
		}
		argv = append(argv, "--docker-compose-path", rt.Tools.Compose)
	}
	if command != "build" {
		// the workspace mount is the project root, never the Git root above it
		argv = append(argv, "--mount-workspace-git-root", "false")
	}
	switch command {
	case "build":
		if opts.NoCache {
			argv = append(argv, "--no-cache")
		}
		if opts.FrozenLockfile {
			argv = append(argv, "--frozen-lockfile")
		}
	case "up":
		if opts.NoCache {
			argv = append(argv, "--build-no-cache")
		}
		if opts.FrozenLockfile {
			argv = append(argv, "--frozen-lockfile")
		}
	case "exec":
		if !ValidContainerID(containerID) {
			return nil, errors.New("not a full container ID")
		}
		argv = append(argv, "--container-id", containerID, "bash")
	default:
		return nil, errors.New("not a delegated command")
	}
	return argv, nil
}

func (rt *Runtime) configPath() string { return rt.Tools.Config }

// DevcontainerOutput is what aibox reads of a delegated call (LC-014): the
// documented members `outcome`, `imageName` and `containerId`.
type DevcontainerOutput struct {
	Outcome     string
	ImageNames  []string
	ContainerID string
}

// Build runs the delegated `build`. A non-zero exit returns the *ExitError
// with the decoded output where there is any; the caller decides the outcome
// by inspection.
func (rt *Runtime) Build(ctx context.Context, opts BuildOptions) (DevcontainerOutput, error) {
	return rt.delegated(ctx, "build", opts)
}

// Up runs the delegated `up`.
func (rt *Runtime) Up(ctx context.Context, opts BuildOptions) (DevcontainerOutput, error) {
	return rt.delegated(ctx, "up", opts)
}

func (rt *Runtime) delegated(ctx context.Context, command string, opts BuildOptions) (DevcontainerOutput, error) {
	argv, err := rt.DelegatedArgv(command, opts, "")
	if err != nil {
		return DevcontainerOutput{}, err
	}
	out, err := rt.call(ctx, rt.Tools.Devcontainer, argv)
	return decodeDevcontainer(out.Stdout), err
}

// decodeDevcontainer reads the one JSON object of a delegated call; where the
// output is several lines the last non-empty line is the object. Anything
// else decodes to the zero value.
func decodeDevcontainer(stdout string) DevcontainerOutput {
	text := strings.TrimSpace(stdout)
	if text == "" {
		return DevcontainerOutput{}
	}
	var raw struct {
		Outcome     string          `json:"outcome"`
		ImageName   json.RawMessage `json:"imageName"`
		ContainerID string          `json:"containerId"`
	}
	decode := func(candidate string) bool {
		raw.Outcome, raw.ImageName, raw.ContainerID = "", nil, ""
		return json.NewDecoder(bytes.NewReader([]byte(candidate))).Decode(&raw) == nil
	}
	if !decode(text) {
		lines := strings.Split(text, "\n")
		if !decode(strings.TrimSpace(lines[len(lines)-1])) {
			return DevcontainerOutput{}
		}
	}
	out := DevcontainerOutput{Outcome: raw.Outcome}
	if ValidContainerID(raw.ContainerID) {
		out.ContainerID = raw.ContainerID
	}
	var one string
	var many []string
	if json.Unmarshal(raw.ImageName, &one) == nil && one != "" {
		out.ImageNames = []string{one}
	} else if json.Unmarshal(raw.ImageName, &many) == nil {
		for _, name := range many {
			if name != "" {
				out.ImageNames = append(out.ImageNames, name)
			}
		}
	}
	for _, name := range out.ImageNames {
		if strings.HasPrefix(name, "-") { // LC-387: not passed on
			return DevcontainerOutput{}
		}
	}
	return out
}

// ReadConfigurationOfExistingArgv is the vector
// readConfigurationOfExisting without the executable.
func (rt *Runtime) ReadConfigurationOfExistingArgv(operationID string, compose bool) []string {
	argv := rt.ReadConfigurationArgv(operationID, "", compose)
	return slices.DeleteFunc(argv, func(word string) bool { return word == "--include-merged-configuration" })
}

// ReadConfigurationArgv is delegation.devcontainer.argv.readConfiguration
// without the executable. override is the private pinned copy, "" without one.
func (rt *Runtime) ReadConfigurationArgv(operationID, override string, compose bool) []string {
	argv := []string{"read-configuration", "--include-merged-configuration", "--mount-workspace-git-root", "false",
		"--id-label", "aibox.preflight=" + operationID, "--workspace-folder", rt.Tools.Root, "--config", rt.configPath()}
	if override != "" {
		argv = append(argv, "--override-config", override)
	}
	argv = append(argv, "--docker-path", rt.Tools.Runtime)
	if compose {
		argv = append(argv, "--docker-compose-path", rt.Tools.Compose)
	}
	return argv
}

// Pause is the native effect `pause <ID>` (LC-031).
func (rt *Runtime) Pause(ctx context.Context, id string) error { return rt.freeze(ctx, "pause", id) }

// Unpause is the native effect `unpause <ID>`.
func (rt *Runtime) Unpause(ctx context.Context, id string) error {
	return rt.freeze(ctx, "unpause", id)
}

func (rt *Runtime) freeze(ctx context.Context, verb, id string) error {
	if !ValidContainerID(id) {
		return errors.New("not a full container ID")
	}
	_, err := rt.runtime(ctx, verb, id)
	return err
}

// RunningList runs delegation.runtime.argv.runningList.
func (rt *Runtime) RunningList(ctx context.Context) ([]string, error) {
	out, err := rt.runtime(ctx, "ps", "--no-trunc", "--format", "{{.ID}}")
	if err != nil {
		return nil, err
	}
	if out.Truncated {
		return nil, errors.New("the list of running containers is longer than aibox reads")
	}
	return parseIDs(out.Stdout)
}

// Logs reads the log of one container: `<runtime> logs --tail <n> [--since S]
// --timestamps <id>` (readLogs.sources.runtime.argv).
func (rt *Runtime) Logs(ctx context.Context, id string, tail int, since string) (CallResult, error) {
	args := []string{"logs", "--tail", strconv.Itoa(tail)}
	if since != "" {
		args = append(args, "--since", since)
	}
	args = append(args, "--timestamps", id)
	return rt.runtime(ctx, args...)
}
