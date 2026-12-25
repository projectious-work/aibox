// Command aibox is the v1 Go CLI. It exposes local, read-only inspection
// through the CLI and MCP, with layered settings and diagnostic sinks
// (settings-and-logging@v1); host lifecycle operations arrive in later
// phases. This file is the composition root: it wires the adapters (files,
// environment, stdio, signals) to the use cases.
package main

import (
	"context"
	"errors"
	"fmt"
	"github.com/projectious-work/aibox/internal/terminal/featureversion"
	"io"
	"os"
	"os/signal"
	"path/filepath"
	"runtime"
	"strings"
	"syscall"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/lifecycle"
	"github.com/projectious-work/aibox/internal/logging"
	"github.com/projectious-work/aibox/internal/mcpserver"
	"github.com/projectious-work/aibox/internal/output"
	"github.com/projectious-work/aibox/internal/redact"
	"github.com/projectious-work/aibox/internal/settings"
	"github.com/projectious-work/aibox/internal/terminal/refresh"
	"github.com/projectious-work/aibox/internal/usecase"
)

// version is the Feature version of workspace/terminal: `aibox --version` equals featureVersion
// (terminal-workspace@v3 TW-020; the delivery build command sets no linker variable).
var version = featureversion.Version

const usageText = `aibox v1
Usage: aibox inspect [--context local] [--project PATH] [--effective-config]
                     [--format human|json|yaml] [--color auto|always|never]
                     [--log-level trace|debug|info|warn|error|off]
                     [--log-format plain|jsonl] [--log-file PATH] [--timeout SECONDS]
                     [--settings-file PATH] [--env-file PATH]...
       aibox logs    --source aibox|session|runtime [--context local|operator] [--tail N] [--since RFC3339]
                     [--resource-id ID] [--expected-input-digest DIGEST] [SELECTORS]
       aibox doctor  [--context local|operator] [--check CODE]... [--online] [--expected-input-digest DIGEST]
                     [--runtime-context NAME] [--policy ABSOLUTE_PATH] [--project PATH] [--config PATH]
                     [--request-id ID] [--format human|json|yaml] [--log-file PATH] [--timeout SECONDS]
       aibox mcp serve [--context knowledge|local] [--log-level LEVEL] [--log-format jsonl]
                     [--timeout SECONDS] [--log-file PATH] [--settings-file PATH] [--env-file PATH]...
       aibox mcp serve --context operator --policy ABSOLUTE_PATH [--requester ID]
                     [--migration-decisions ABSOLUTE_PATH] [--log-level LEVEL] [--log-file PATH] [--settings-file PATH] [--env-file PATH]...
       aibox build   [--expected-input-digest DIGEST] [--no-frozen-lockfile] [--no-cache] [--yes] [SELECTORS]
       aibox up      [--expected-input-digest DIGEST] [--no-frozen-lockfile] [--yes] [SELECTORS]
       aibox stop    [--resource-id ID] [--expected-input-digest DIGEST] [SELECTORS]
       aibox remove  [--resource-id ID] [--expected-input-digest DIGEST] [--yes]
                     [--purge-home --home-volume NAME] [SELECTORS]
       aibox rebuild [--resource-id ID] [--expected-input-digest DIGEST] [--no-frozen-lockfile]
                     [--no-cache] [--yes] [SELECTORS]
       aibox status  [--resource-id ID] [--expected-input-digest DIGEST] [SELECTORS]
       aibox operation status OPERATION_ID [--context local|operator] [SELECTORS]
       aibox refresh [--scope tmux|all] [--layout NAME] [--expected-input-digest DIGEST] [--project PATH]
                     [--config PATH] [--request-id ID] [--format human|json|yaml] [--timeout SECONDS]
       aibox migrate preview  [--decisions ABSOLUTE_PATH] [--project PATH] [--request-id ID]
                     [--format human|json|yaml] [--timeout SECONDS]
       aibox migrate apply    --plan-id ID --digest DIGEST --yes [--decisions ABSOLUTE_PATH] [--project PATH]
                     [--request-id ID] [--format human|json|yaml] [--timeout SECONDS]
       aibox migrate rollback --plan-id ID --digest DIGEST --yes [--project PATH] [--request-id ID]
                     [--format human|json|yaml] [--timeout SECONDS]
       aibox target verify DIRECTORY --target-policy FILE [--project PATH] [--request-id ID]
                     [--format human|json|yaml] [--timeout SECONDS]
       aibox attach  [--resource-id ID] [--harness NAME] [SELECTORS]
         SELECTORS: [--project PATH] [--config PATH] [--runtime-context NAME] [--policy ABSOLUTE_PATH]
                    [--request-id ID] [--no-input] [--format human|json|yaml] [--timeout SECONDS]
                    [--color C] [--log-level L] [--log-format F] [--log-file PATH]
                    [--settings-file PATH] [--env-file PATH]...
       aibox version
       aibox help [COMMAND]`

// host holds the process's adapters, so that run is testable without
// touching the real process state.
type host struct {
	args    []string
	environ []string
	// workDir is the working directory at process start; aibox never
	// changes directory (CFG-053).
	workDir        string
	stdout         io.Writer
	stderr         io.Writer
	stdoutTerminal bool
	files          settings.FileSystem
	inspect        usecase.Inspector
	now            func() time.Time
	goos           string
	// serveMCP runs the MCP server; tests replace the stdio transport.
	serveMCP func(context.Context, mcpserver.Dependencies) error
	// stdin is the terminal input of attach and of the typed confirmation,
	// which is offered only where stdin and stderr are both terminals (LC-082).
	stdin                         io.Reader
	stdinTerminal, stderrTerminal bool
	// refresh is the terminal workspace use case (RefreshWorkspace and the
	// local InspectOperation); nil selects the service of this build.
	refresh refresh.Port
	// seams lets tests replace the runner, the executable resolution, the
	// clock and the record store of the lifecycle configuration.
	seams func(*lifecycle.Config)
	// migrateEngine replaces the identity query of the container engine (MG-082) in tests.
	migrateEngine func(context.Context) (string, error)
}

func main() {
	// A write to a stdout or stderr whose reader has gone returns EPIPE
	// instead of killing the process (LOG-032).
	signal.Notify(make(chan os.Signal, 1), syscall.SIGPIPE)
	workDir, err := os.Getwd()
	if err != nil {
		fmt.Fprintln(os.Stderr, "aibox: cannot determine the working directory")
		os.Exit(5)
	}
	os.Exit(run(host{
		args: os.Args[1:], environ: os.Environ(), workDir: workDir,
		stdout: os.Stdout, stderr: os.Stderr, stdoutTerminal: output.IsTerminal(os.Stdout.Fd()),
		stdin: os.Stdin, stdinTerminal: output.IsTerminal(os.Stdin.Fd()), stderrTerminal: output.IsTerminal(os.Stderr.Fd()),
		files: recordFiles(settings.OSFileSystem{}, os.Environ()), now: time.Now, goos: runtime.GOOS, serveMCP: mcpserver.Serve,
		refresh: refresh.NewService(refresh.Deps{}),
	}))
}

// run routes one command line and returns the exit code.
func run(h host) int {
	line := parseCommandLine(h.args)
	if line.usage == nil {
		switch line.command {
		case commandHelp:
			fmt.Fprint(h.stdout, helpText(line.helpTopic))
			return 0
		case commandVersion:
			fmt.Fprintln(h.stdout, version)
			return 0
		}
	}
	redactor := redact.New(h.environ, environValue(h.environ, "HOME"))
	if line.command == commandHelp || line.command == commandVersion {
		// version and help resolve no settings and emit no event (CFG-009, LOG-006).
		_, _ = io.WriteString(h.stderr, output.BootstrapDiagnostic(string(line.usage.Reason), line.usage.Message, redactor))
		return 2
	}
	requestID, err := usecase.NewRequestID()
	if err != nil {
		fmt.Fprintln(h.stderr, "aibox: cannot create a request ID")
		return 5
	}
	if line.life.requestID != "" {
		if redactor.Secrets(line.life.requestID) != line.life.requestID {
			// A secret-shaped ID is never echoed: the request gets a generated ID.
			if line.usage == nil {
				line.usage = settings.Usage("--request-id has the shape of a secret and is not accepted")
			}
		} else {
			requestID = line.life.requestID
		}
	}
	if line.usage != nil {
		return h.reject(line, requestID, line.usage, redactor)
	}
	mode := settings.ModeCLI
	if line.command == commandMCPServe {
		mode = settings.ModeMCP
	}
	loaded := settings.Load(h.files, settings.Request{
		Mode: mode, GOOS: h.goos, Environ: h.environ, WorkDir: h.workDir,
		SettingsFile: line.settingsFile, SettingsFileGiven: line.settingsFileGiven, EnvFiles: line.envFiles, Flags: line.flags,
	})
	if line.command == commandMCPServe {
		return h.serve(line, requestID, loaded, redactor)
	}
	switch {
	case isMigrate(line.command):
		return h.runMigrate(line, requestID, loaded, redactor)
	case line.command == commandTargetVerify:
		return h.runTargetVerify(line, requestID, loaded, redactor)
	case line.command == commandRefresh:
		return h.runRefresh(line, requestID, loaded, redactor)
	case line.command == commandOperationStatus && line.opContext == "local":
		return h.runLocalOperationStatus(line, requestID, loaded, redactor)
	}
	if line.command == commandDoctor {
		return h.runDoctor(line, requestID, loaded, redactor)
	}
	if line.command == commandLogs && line.logs.context == "local" {
		return h.runLogsLocal(line, requestID, loaded, redactor)
	}
	if isLifecycle(line.command) || line.command == commandLogs {
		return h.runLifecycle(line, requestID, loaded, redactor)
	}
	return h.inspectWorkspace(line, requestID, loaded, redactor)
}

// reject reports a failure before the operation starts: one settings.rejected
// event on stderr (LOG-006), then either the invalid_request envelope
// (OUT-006) or the bootstrap diagnostic as the last stderr line (OUT-007).
func (h host) reject(line commandLine, requestID string, rejection *settings.Rejection, redactor *redact.Redactor) int {
	format := logging.Plain
	if line.logFormatJSONL || line.command == commandMCPServe {
		format = logging.JSONL
	}
	if !line.logLevelOff {
		logging.WriteRejection(h.stderr, format, requestID, rejection.Fields(), redactor, h.now())
	}
	if (line.command == commandInspect || line.command == commandDoctor || line.command == commandLogs || line.command == commandTargetVerify || isMigrate(line.command) || (isLifecycle(line.command) && line.command != commandAttach)) && (line.envelopeFormat != "" || line.valueError) {
		format := line.envelopeFormat
		if format == "" {
			format = output.Human
		}
		result := contract.InvalidRequestResult(requestID, "cli", boundMessage(redactor.All(rejectionMessage(rejection))))
		if result.ValidateEnvelope() == nil {
			if err := output.Write(h.stdout, result, output.Options{Format: format, Redactor: redactor}); err != nil {
				return 5
			}
			return result.ExitCode()
		}
	}
	_, _ = io.WriteString(h.stderr, output.BootstrapDiagnostic(string(rejection.Reason), rejectionMessage(rejection), redactor))
	return 2
}

func rejectionMessage(rejection *settings.Rejection) string {
	message := rejection.Message
	if rejection.Suggestion != "" {
		message += "; did you mean " + rejection.Suggestion + "?"
	}
	return message
}

// startLogger opens the file sink, if logging.file is set and logging.level
// is not off (LOG-005), and the logger.
func (h host) startLogger(resolved *settings.Resolved, redactor *redact.Redactor) (*logging.Logger, func()) {
	config := logging.Config{
		Level: resolved.Text(settings.LoggingLevel), Format: logging.Format(resolved.Text(settings.LoggingFormat)),
		Stderr: h.stderr, Redactor: redactor, Now: h.now, Limits: logging.DefaultLimits,
	}
	release := func() {}
	// Level off emits nothing, so no file is opened (LOG-005).
	if path := resolved.Text(settings.LoggingFile); path != "" && config.Level != "off" {
		sink, failure := logging.OpenFileSink(logging.FileSinkConfig{
			Path: path, RotationMiB: resolved.Integer(settings.LoggingRotationMiB),
			RetentionFiles: resolved.Integer(settings.LoggingRetentionFiles), RetentionDays: resolved.Integer(settings.LoggingRetentionDays),
			LockWait: logging.DefaultLimits.Flush, Now: h.now,
		})
		config.FileFailure = failure
		if sink != nil {
			config.File = sink
			release = func() { _ = sink.Close() }
		}
	}
	return logging.Start(config), release
}

func resolvedEvent(resolved *settings.Resolved) logging.Event {
	layers := make([]string, 0, len(resolved.LayersSet))
	for _, layer := range resolved.LayersSet {
		layers = append(layers, string(layer))
	}
	return logging.Event{Severity: logging.Debug, Name: "settings.resolved", Component: "settings",
		Fields: map[string]string{"layers": strings.Join(layers, ",")}}
}

// inspectWorkspace runs aibox inspect: settings first (CFG-006), then the
// operation under SIGINT and SIGTERM handling, then the result on stdout.
func (h host) inspectWorkspace(line commandLine, requestID string, loaded *settings.Loaded, redactor *redact.Redactor) int {
	project := line.project
	if !filepath.IsAbs(project) {
		project = filepath.Join(h.workDir, project)
	}
	resolved, rejection := loaded.Resolve(settings.ReadProject(project))
	if rejection != nil {
		return h.reject(line, requestID, rejection, redactor)
	}
	logger, release := h.startLogger(resolved, redactor)
	defer release()
	scope := logger.Scope(requestID)
	scope.Emit(resolvedEvent(resolved))
	logger.ReportOpenFailure(scope)
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	workspace := usecase.Workspace{Inspect: h.inspect, Health: logger, Redactor: redactor}
	result := workspace.InspectWorkspace(ctx, resolved, usecase.InspectRequest{
		RequestID: requestID, Initiator: "cli", ProjectRoot: project, EffectiveConfig: line.effectiveConfig,
	}, scope)
	stop()
	logger.Close(scope)
	if logger.FileSinkFailed() || resolved.Flag(settings.LoggingRequired) && !logger.FileSinkOpen() {
		result.AddWarning(contract.WarningLogSinkDegraded)
	}
	if err := result.ValidateEnvelope(); err != nil {
		fmt.Fprintf(h.stderr, "aibox: invalid operation result: %v\n", err)
		return 5
	}
	format := resolved.Text(settings.OutputFormat)
	color := output.ColorEnabled(format, resolved.Text(settings.OutputColor), environValue(h.environ, "NO_COLOR"), h.stdoutTerminal)
	if err := output.Write(h.stdout, result, output.Options{Format: format, Color: color, Redactor: redactor}); err != nil {
		return 5
	}
	return result.ExitCode()
}

// serve runs mcp serve with the settings resolved at start (CFG-055).
func (h host) serve(line commandLine, requestID string, loaded *settings.Loaded, redactor *redact.Redactor) int {
	resolved, rejection := loaded.Resolve(nil)
	var rejectedUser *settings.Rejection
	if rejection != nil {
		reducedResolved, userRejection, reduced := loaded.ReducedStart()
		if !reduced {
			return h.reject(line, requestID, rejection, redactor)
		}
		resolved, rejectedUser = reducedResolved, userRejection
		if !line.logLevelOff {
			logging.WriteRejection(h.stderr, logging.JSONL, "process-"+requestID, rejectedUser.Fields(), redactor, h.now())
		}
	}
	logger, release := h.startLogger(resolved, redactor)
	defer release()
	process := logger.Scope("process-" + requestID)
	process.Emit(logging.Event{Severity: logging.Info, Name: "process.started", Component: "mcp"})
	process.Emit(resolvedEvent(resolved))
	logger.ReportOpenFailure(process)
	deps := mcpserver.Dependencies{
		Version: version, Settings: loaded, Logger: logger,
		Workspace: usecase.Workspace{Inspect: h.inspect, Health: logger, Redactor: redactor},
	}
	deps.Refresh = h.refresh
	deps.RejectedUserLayer = rejectedUser
	deps.Context = line.operator.context
	if deps.Context == "" {
		deps.Context = mcpserver.ContextKnowledge
	}
	deps.Logs = usecase.Logs{Health: logger, Redactor: redactor, Paths: loaded.Paths()}
	deps.Process = process
	deps.LoggingRequired = resolved.Flag(settings.LoggingRequired)
	deps.ReadLimit = time.Duration(resolved.TimeLimitSeconds(settings.ReadClassLimitSeconds)) * time.Second
	if line.operator.context == "operator" {
		deps.Operator = h.operatorDependencies(line, resolved, logger)
		if reason := deps.Operator.Config.PolicyReason; reason != "" {
			process.Emit(logging.Event{Severity: logging.Error, Name: "policy.rejected", Component: "mcp", Fields: map[string]string{"reason": reason}})
		}
		defer closeStore(deps.Operator.Config)
	}
	if err := applySeams(h.environ, &deps); err != nil {
		fmt.Fprintln(h.stderr, "aibox: MCP server failed: "+redactor.All(err.Error()))
		logger.Close(process)
		return 5
	}
	err := h.serveMCP(context.Background(), deps)
	process.Emit(logging.Event{Severity: logging.Info, Name: "process.finished", Component: "mcp"})
	logger.Close(process)
	var registry *mcpserver.RegistryError
	switch {
	case errors.As(err, &registry):
		_, _ = io.WriteString(h.stderr, output.BootstrapDiagnostic("registry_collision", registry.Message, redactor))
		return 5
	case errors.Is(err, mcpserver.ErrSignal):
		return 130
	case err != nil:
		fmt.Fprintln(h.stderr, "aibox: MCP server failed: "+redactor.All(err.Error()))
		return 5
	}
	return 0
}

func environValue(environ []string, name string) string {
	for _, entry := range environ {
		if key, value, found := strings.Cut(entry, "="); found && key == name {
			return value
		}
	}
	return ""
}

// boundMessage drops control characters and cuts a message to 4096 characters
// (OI-255).
func boundMessage(message string) string {
	message = strings.Map(func(r rune) rune {
		if r < 0x20 || r == 0x7f {
			return ' '
		}
		return r
	}, message)
	if runes := []rune(message); len(runes) > 4096 {
		message = string(runes[:4096])
	}
	return message
}
