package main

import (
	"bufio"
	"context"
	"fmt"
	projectpkg "github.com/projectious-work/aibox/internal/project"
	"github.com/projectious-work/aibox/internal/usecase"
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
	"github.com/projectious-work/aibox/internal/migrate"
	"github.com/projectious-work/aibox/internal/operation"
	"github.com/projectious-work/aibox/internal/output"
	"github.com/projectious-work/aibox/internal/redact"
	"github.com/projectious-work/aibox/internal/settings"
)

// lifecycleOperation maps a command to its operation (cli.commands).
var lifecycleOperation = map[string]contract.Operation{
	commandBuild:           contract.BuildEnvironment,
	commandUp:              contract.StartEnvironment,
	commandStop:            contract.StopEnvironment,
	commandRemove:          contract.RemoveEnvironment,
	commandRebuild:         contract.RebuildEnvironment,
	commandStatus:          contract.InspectEnvironment,
	commandOperationStatus: contract.InspectOperation,
}

// lifecycleConfig builds the shared configuration of the lifecycle service
// from the resolved settings: the policy is loaded once (LC-080), the record
// store and the lock directory are the per-user state directories, and the
// logger is the file sink of the N-b decision. Events is left to the caller,
// which owns the scope. A returned error is an operation_record_unavailable
// failure: no record can be kept.
func (h host) lifecycleConfig(resolved *settings.Resolved, logger *logging.Logger, policyPath string) (lifecycle.Config, *contract.Error) {
	cfg := lifecycle.Config{
		LoggingRequired: resolved.Flag(settings.LoggingRequired),
		LockWait:        time.Duration(resolved.Integer(settings.ExecutionLockWait)) * time.Second,
		Sink:            logger, Environ: h.environ, Home: resolved.Paths.Home,
		Notice: func(line string) { fmt.Fprintln(h.stderr, line) },
	}
	// protectedPaths that the process knows: itself, the log directory, the
	// settings directories and the record directory
	if self, err := os.Executable(); err == nil {
		cfg.Protected.Files = append(cfg.Protected.Files, self)
	}
	cfg.Protected.Dirs = append(cfg.Protected.Dirs, filepath.Dir(settings.SystemFile(runtime.GOOS)), filepath.Dir(resolved.Paths.UserFile()))
	if file := resolved.Text(settings.LoggingFile); file != "" {
		cfg.Protected.Dirs = append(cfg.Protected.Dirs, filepath.Dir(file))
	}
	if resolved.Paths.StateHome != "" {
		cfg.Protected.Dirs = append(cfg.Protected.Dirs, resolved.Paths.OperationRecordDirectory())
	}
	if policyPath == "" {
		policyPath = lifecycle.DefaultPolicyPath(h.environ)
	}
	// A policy that cannot be loaded leaves Policy nil: every request is then
	// not_authorized (LC-080).
	if policy, err := lifecycle.LoadPolicy(policyPath, lifecycle.EffectiveUserName()); err == nil {
		cfg.Policy = policy
	} else {
		cfg.PolicyReason = lifecycle.PolicyReason(err)
	}
	if h.seams != nil {
		h.seams(&cfg)
	}
	if cfg.Store != nil {
		return cfg, nil
	}
	state := resolved.Paths.StateHome
	if state == "" {
		return cfg, contract.OperationRecordUnavailable("The per-user state directory is unknown.")
	}
	records := resolved.Paths.OperationRecordDirectory()
	cfg.LockDir = filepath.Join(state, "aibox", "locks")
	for _, dir := range []string{records, cfg.LockDir} {
		if err := os.MkdirAll(dir, 0o700); err != nil {
			return cfg, contract.OperationRecordUnavailable("A state directory cannot be created.")
		}
	}
	store, err := operation.OpenOperationRecordStore(records)
	if err != nil {
		return cfg, contract.OperationRecordUnavailable("The operation record store cannot be opened.")
	}
	cfg.Store = store
	return cfg, nil
}

// closeStore releases the record store that lifecycleConfig opened.
func closeStore(cfg lifecycle.Config) {
	if cfg.Store != nil {
		_ = cfg.Store.Close()
	}
}

// unavailableResult is the failure of an operation whose state directories
// are unusable.
func unavailableResult(op contract.Operation, requestID, initiator string, failure *contract.Error) contract.Result {
	result := contract.NewResult(op, requestID, initiator)
	result.Outcome = contract.Failed
	result.Error = failure
	return result
}

// lifecycleRequest turns a parsed command line into the one request of the use cases.
func (h host) lifecycleRequest(line commandLine, requestID, project string, confirm lifecycle.Confirmer) lifecycle.Request {
	l := line.life
	operation := lifecycleOperation[line.command]
	if line.command == commandLogs {
		operation = contract.ReadLogs
	}
	return lifecycle.Request{
		LogTail: line.logs.tail, LogSince: line.logs.since,
		Operation: operation, RequestID: requestID, Initiator: lifecycle.InitiatorCLI,
		ProjectRoot: project, SourceProject: line.project, SourceBase: h.workDir, ConfigPath: l.config, RuntimeContext: l.runtimeContext,
		ExpectedInputDigest: l.digest, ResourceID: l.resourceID,
		// The default is frozen (cli.flagRules.frozenLockfile).
		FrozenLockfile: !l.noFrozen, NoCache: l.noCache, PurgeHome: l.purgeHome, HomeVolume: l.homeVolume,
		OperationID: l.operationID, Yes: l.yes, NoInput: l.noInput, Confirm: confirm, Arguments: h.args,
	}
}

func (h host) anchored(path string) string {
	if filepath.IsAbs(path) {
		return path
	}
	return filepath.Join(h.workDir, path)
}

// runLifecycle runs one of the seven operations (or attach) of the CLI.
func (h host) runLifecycle(line commandLine, requestID string, loaded *settings.Loaded, redactor *redact.Redactor) int {
	resolved, rejection := loaded.Resolve(nil)
	if rejection != nil {
		return h.reject(line, requestID, rejection, redactor)
	}
	logger, release := h.startLogger(resolved, redactor)
	defer release()
	scope := logger.Scope(requestID)
	scope.Emit(resolvedEvent(resolved))
	logger.ReportOpenFailure(scope)
	cfg, unavailable := h.lifecycleConfig(resolved, logger, line.life.policy)
	defer closeStore(cfg)
	cfg.Events = scope
	cfg.Redactor = redactor
	project := h.anchored(line.project)
	if line.command == commandAttach {
		code, diagnostic := h.attach(line, project, cfg)
		logger.Close(scope)
		// output.attach.diagnostic: the last line of standard error, after the
		// final log event has been flushed.
		if diagnostic != "" {
			fmt.Fprintln(h.stderr, diagnostic)
		}
		return code
	}
	op := lifecycleOperation[line.command]
	if line.command == commandLogs {
		op = contract.ReadLogs
	}
	limit := settings.MutatingLimitSeconds
	if op == contract.InspectEnvironment || op == contract.InspectOperation || op == contract.ReadLogs {
		limit = settings.ReadClassLimitSeconds
	}
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	ctx, cancel := context.WithTimeout(ctx, time.Duration(resolved.TimeLimitSeconds(limit))*time.Second)
	var result contract.Result
	var notes []string
	if unavailable != nil && op != contract.ReadLogs {
		result = unavailableResult(op, requestID, lifecycle.InitiatorCLI, unavailable)
	} else {
		var confirm lifecycle.Confirmer
		if h.stdinTerminal && h.stderrTerminal && h.stdin != nil {
			confirm = &terminalConfirmer{in: bufio.NewReader(h.stdin), out: h.stderr, redactor: redactor}
		}
		request := h.lifecycleRequest(line, requestID, project, confirm)
		request.Show = func(summary lifecycle.Summary) {
			_, _ = io.WriteString(h.stderr, redactor.All(summaryText(summary)))
		}
		request.Note = func(line string) { notes = append(notes, line) }
		result = *lifecycle.New(cfg).Execute(ctx, request)
	}
	cancel()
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
	if err := output.Write(h.stdout, result, output.Options{Format: format, Color: color, Redactor: redactor, Notes: notes}); err != nil {
		return 5
	}
	return result.ExitCode()
}

// attach runs the human-only command: the child's exit status is the exit
// status of aibox, and a failure before the child started is one diagnostic
// line on standard error (output.attach).
func (h host) attach(line commandLine, project string, cfg lifecycle.Config) (int, string) {
	if cfg.Store == nil {
		return 5, "aibox: operation_record_unavailable: The operation record store cannot be opened."
	}
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGTERM)
	defer stop()
	l := line.life
	code, failure := lifecycle.New(cfg).Attach(ctx, lifecycle.AttachRequest{
		ProjectRoot: project, ConfigPath: l.config, RuntimeContext: l.runtimeContext, ResourceID: l.resourceID, Harness: l.harness,
	}, lifecycle.AttachIO{Stdin: h.stdin, Stdout: h.stdout, Stderr: h.stderr})
	if failure != nil {
		return failure.Exit, failure.Line()
	}
	return code, ""
}

// terminalConfirmer is the typed confirmation of LC-082: it shows the summary
// on standard error and accepts exactly the wanted text.
type terminalConfirmer struct {
	in       *bufio.Reader
	out      io.Writer
	redactor *redact.Redactor
}

// Confirm implements lifecycle.Confirmer.
func (c *terminalConfirmer) Confirm(summary lifecycle.Summary, want string) bool {
	_, _ = io.WriteString(c.out, c.redactor.All(summaryText(summary)+"Type "+want+" to continue: "))
	text, _ := c.in.ReadString('\n')
	return strings.TrimRight(text, "\r\n") == want
}

// summaryText is approval.summary as lines.
func summaryText(summary lifecycle.Summary) string {
	var b strings.Builder
	row := func(name, value string) {
		if value != "" {
			fmt.Fprintf(&b, "  %-16s %s\n", name+":", value)
		}
	}
	fmt.Fprintf(&b, "%s, to be confirmed:\n", summary.Operation)
	row("project", summary.Root)
	row("configuration", summary.Config)
	row("runtime context", summary.RuntimeContext)
	row("container", summary.ContainerID)
	row("name", summary.ContainerName)
	row("state", summary.ContainerState)
	row("image", summary.ImageID)
	for _, member := range summary.Members {
		row("member", member.Service+" "+member.ID+" "+member.State)
	}
	for _, entry := range summary.Sensitive {
		row("sensitive", entry)
	}
	row("input digest", summary.InputDigest)
	row("home volume", summary.Volume)
	row("volume driver", summary.VolumeDriver)
	row("volume users", strings.Join(summary.VolumeContainers, ", "))
	row("retained data", strings.Join(summary.RetainedData, "; "))
	for _, file := range summary.ChangedFiles {
		row("changed file", file)
	}
	for _, line := range summary.HostHook {
		row("host command", line)
	}
	if summary.HookSentence != "" {
		row("note", summary.HookSentence)
		files := strings.Join(summary.HookFiles, ", ")
		if files == "" {
			files = "none found"
		}
		row("command files", files)
	}
	fmt.Fprintf(&b, "%s\n", summary.Consequence)
	return b.String()
}

// operatorDependencies prepares the operator context of mcp serve: the
// policy is loaded once (LC-080) and the requester is a launch option.
func (h host) operatorDependencies(line commandLine, resolved *settings.Resolved, logger *logging.Logger) *mcpserver.Operator {
	cfg, unavailable := h.lifecycleConfig(resolved, logger, line.operator.policy)
	// the migrate tools ask the engine that the policy of this server names, loaded once (LC-080)
	policy := cfg.Policy
	migration := &mcpserver.Migration{Run: runCrashable, DecisionsPath: line.operator.decisions,
		Open: func(projectRoot string, mutating bool) (*migrate.Service, func(), *contract.Error, error) {
			return h.migrationService(resolved, projectRoot, func() (*lifecycle.Policy, error) { return policy, nil }, mutating)
		}}
	return &mcpserver.Operator{
		Migration: migration,
		Config:    cfg, Requester: line.operator.requester, Unavailable: unavailable,
		ReadLimit:     time.Duration(resolved.TimeLimitSeconds(settings.ReadClassLimitSeconds)) * time.Second,
		MutatingLimit: time.Duration(resolved.TimeLimitSeconds(settings.MutatingLimitSeconds)) * time.Second,
	}
}

// runLogsLocal runs aibox logs with the source aibox: the same use case as the
// MCP tool read_logs of the local context.
func (h host) runLogsLocal(line commandLine, requestID string, loaded *settings.Loaded, redactor *redact.Redactor) int {
	project := h.anchored(line.project)
	if root, err := projectpkg.CanonicalRoot(project); err == nil {
		project = root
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
	logs := usecase.Logs{Health: logger, Redactor: redactor, Paths: loaded.Paths(), Now: h.now}
	result := logs.ReadAibox(ctx, resolved, usecase.ReadLogsRequest{
		RequestID: requestID, Initiator: "cli", ProjectRoot: project, Tail: line.logs.tail, Since: line.logs.since,
		ExpectedInputDigest: line.life.digest, Source: line.logs.source}, scope)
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
