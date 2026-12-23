package main

import (
	"context"
	"errors"
	"fmt"
	"os"
	"os/signal"
	"path/filepath"
	"regexp"
	"slices"
	"syscall"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/lifecycle"
	"github.com/projectious-work/aibox/internal/migrate"
	"github.com/projectious-work/aibox/internal/operation"
	"github.com/projectious-work/aibox/internal/output"
	"github.com/projectious-work/aibox/internal/process"
	"github.com/projectious-work/aibox/internal/project"
	"github.com/projectious-work/aibox/internal/redact"
	"github.com/projectious-work/aibox/internal/settings"
)

// The commands of the migration (operator-interface@v5 cli.commands, v0-migration@v1).
const (
	commandMigratePreview  = "migrate preview"
	commandMigrateApply    = "migrate apply"
	commandMigrateRollback = "migrate rollback"
)

var migrateAll = []string{commandMigratePreview, commandMigrateApply, commandMigrateRollback}

// migrateArgs are the options of the three migrate commands.
type migrateArgs struct {
	planID, digest, decisions string
}

var (
	planIDPattern = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$`)
	digestPattern = regexp.MustCompile(`^sha256:[0-9a-f]{64}$`)
)

func isMigrate(command string) bool { return slices.Contains(migrateAll, command) }

func init() {
	// The migrate commands share the common flags and the two selectors that cli.commands lists for them: --project and
	// --request-id. They have no --config, --policy, --runtime-context, --no-input, --context or positional operand
	// (MG-029: the migration is in place; there is no --source and no --destination).
	shared := []string{"--format", "--color", "--log-level", "--log-format", "--log-file", "--timeout", "--settings-file",
		"--env-file", "--project", "--request-id"}
	for i := range extraFlags {
		if slices.Contains(shared, extraFlags[i].name) {
			extraFlags[i].commands = append(slices.Clone(extraFlags[i].commands), migrateAll...)
		}
		if extraFlags[i].name == "--yes" {
			extraFlags[i].commands = append(slices.Clone(extraFlags[i].commands), commandMigrateApply, commandMigrateRollback)
		}
	}
	extraFlags = append(extraFlags,
		flagSpec{name: "--plan-id", takesValue: true, commands: []string{commandMigrateApply, commandMigrateRollback}},
		flagSpec{name: "--digest", takesValue: true, commands: []string{commandMigrateApply, commandMigrateRollback}},
		flagSpec{name: "--decisions", takesValue: true, commands: []string{commandMigratePreview, commandMigrateApply}})
}

// applyMigrate records one of the flags that only the migrate commands have.
func (line *commandLine) applyMigrate(name, value string) bool {
	switch name {
	case "--plan-id":
		line.migrate.planID = value
	case "--digest":
		line.migrate.digest = value
	case "--decisions":
		line.migrate.decisions = value
	default:
		return false
	}
	return true
}

// checkMigrate applies the rules of cli.commands migrate: `--yes` needs `--plan-id` and `--digest` (g40), apply and
// rollback name the plan they act on, the digest has its shape and the decisions path is absolute.
func (line *commandLine) checkMigrate() *settings.Rejection {
	m := &line.migrate
	switch {
	case line.life.requestID != "" && !idPattern.MatchString(line.life.requestID):
		return settings.Usage("--request-id does not match the request ID pattern")
	case len([]rune(line.project)) > 4096 || len([]rune(m.decisions)) > 4096:
		return settings.Usage("a path is longer than 4096 characters")
	case m.decisions != "" && !filepath.IsAbs(m.decisions):
		return settings.Usage("--decisions needs an absolute path")
	case line.life.yes && (m.planID == "" || m.digest == ""):
		return settings.Usage("--yes requires --plan-id and --digest")
	case line.command != commandMigratePreview && (m.planID == "" || m.digest == ""):
		return settings.Usage(line.command + " requires --plan-id and --digest")
	case m.planID != "" && !planIDPattern.MatchString(m.planID):
		return settings.Usage("--plan-id does not match the plan identifier pattern")
	case m.digest != "" && !digestPattern.MatchString(m.digest):
		return settings.Usage("--digest must be sha256: and 64 hexadecimal digits")
	}
	return nil
}

// migrationOperation maps a command to its operation.
var migrationOperation = map[string]contract.Operation{
	commandMigratePreview:  contract.MigratePreview,
	commandMigrateApply:    contract.MigrateApply,
	commandMigrateRollback: contract.MigrateRollback,
}

// engineIdentity is the one read-only identity query that environment-lifecycle@v2 uses (MG-082): the runtime of the
// operator policy runs `info --format {{.ID}}`, and the answer is the endpoint fingerprint of LC-046. Only the operator
// policy names the program; a project cannot. Without a loadable policy there is no runtime to ask, and apply and
// rollback end with dependency_missing before any effect.
func (h host) engineIdentity(project string, load func() (*lifecycle.Policy, error)) func(context.Context) (string, error) {
	if h.migrateEngine != nil {
		return h.migrateEngine
	}
	return func(ctx context.Context) (string, error) {
		policy, err := load()
		if err != nil || policy == nil {
			return "", errors.New("no operator policy names a container runtime")
		}
		identity, err := process.ResolveExecutable(policy.Executables.Runtime, project,
			lifecycle.InterpreterSearch(policy.Executables.Runtime, false))
		if err != nil {
			return "", err
		}
		home := environValue(h.environ, "HOME")
		rt := &lifecycle.Runtime{Runner: lifecycle.ProcessRunner{}, Tools: lifecycle.Tools{
			Runtime: identity.Path, Root: project, Env: lifecycle.ChildEnvironment(identity.Path, home, h.environ, false),
		}}
		fingerprint, err := rt.EngineFingerprint(ctx)
		if err != nil || fingerprint == "" {
			return "", errors.New("the container engine does not answer")
		}
		return fingerprint, nil
	}
}

// stateUnusable is the input/output error of a state directory that the migration cannot use: the migration has its own
// closed list of codes (MG-111).
func stateUnusable(message string) *contract.Error {
	return &contract.Error{Code: "io_error", Category: "internal", Message: message, Retryable: false, NextAction: "manual_recovery"}
}

// migrationService builds the service of the three use cases, for the CLI and for the MCP tools alike. A mutating call
// also gets the operation record store and the lock directory; unavailable says why no record can be kept.
func (h host) migrationService(resolved *settings.Resolved, project string, load func() (*lifecycle.Policy, error), mutating bool) (svc *migrate.Service, release func(), unavailable *contract.Error, err error) {
	state := resolved.Paths.StateHome
	svc = &migrate.Service{StateRoot: state, Endpoint: h.engineIdentity(project, load),
		LockDir: filepath.Join(state, "aibox", "locks"), LockWait: time.Duration(resolved.Integer(settings.ExecutionLockWait)) * time.Second}
	release = func() {}
	if err := migrationSeams(h.environ, svc); err != nil {
		return nil, release, nil, err
	}
	if !mutating {
		return svc, release, nil, nil
	}
	if svc.StateRoot == "" {
		return svc, release, stateUnusable("The per-user state directory is unknown."), nil
	}
	records := filepath.Join(svc.StateRoot, "aibox", "operations")
	svc.LockDir = filepath.Join(svc.StateRoot, "aibox", "locks")
	if _, err := os.Stat(records); err != nil && migrate.StateInside(svc.StateRoot, project) {
		return svc, release, nil, nil // apply refuses before any effect: nothing is made in the project for it (MG-063)
	}
	for _, dir := range []string{records, svc.LockDir} {
		if err := os.MkdirAll(dir, 0o700); err != nil {
			return svc, release, stateUnusable("A state directory cannot be created."), nil
		}
	}
	store, err := operation.OpenOperationRecordStore(records)
	if err != nil {
		return svc, release, stateUnusable("The operation record store cannot be opened."), nil
	}
	svc.Store = store
	return svc, func() { _ = store.Close() }, nil, nil
}

// policyInProject reports an operator policy that lies inside the project (LC-080); `up` and the MCP tools refuse it too.
func (h host) policyInProject(dir string) bool {
	root, err := project.CanonicalRoot(dir)
	if err != nil {
		return false
	}
	policy, err := lifecycle.LoadPolicy(lifecycle.DefaultPolicyPath(h.environ), lifecycle.EffectiveUserName())
	return err == nil && policy != nil && policy.CheckOutsideProject(root) != nil
}

// runMigrate runs aibox migrate preview|apply|rollback: the same use cases as the MCP tools of the context operator.
func (h host) runMigrate(line commandLine, requestID string, loaded *settings.Loaded, redactor *redact.Redactor) int {
	resolved, rejection := loaded.Resolve(nil)
	if rejection != nil {
		return h.reject(line, requestID, rejection, redactor)
	}
	logger, release := h.startLogger(resolved, redactor)
	defer release()
	scope := logger.Scope(requestID)
	scope.Emit(resolvedEvent(resolved))
	logger.ReportOpenFailure(scope)
	op := migrationOperation[line.command]
	project := h.anchored(line.project)
	meta := migrate.Meta{RequestID: requestID, Initiator: "cli"}

	svc, closeService, unavailable, err := h.migrationService(resolved, project, func() (*lifecycle.Policy, error) {
		return lifecycle.LoadPolicy(lifecycle.DefaultPolicyPath(h.environ), lifecycle.EffectiveUserName())
	}, op != contract.MigratePreview)
	if err != nil {
		fmt.Fprintln(h.stderr, "aibox: migration test seam: "+redactor.All(err.Error()))
		logger.Close(scope)
		return 5
	}
	defer closeService()
	limit := settings.MutatingLimitSeconds
	if op == contract.MigratePreview {
		limit = settings.ReadClassLimitSeconds
	}
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	ctx, cancel := context.WithTimeout(ctx, time.Duration(resolved.TimeLimitSeconds(limit))*time.Second)
	var result contract.Result
	if op != contract.MigratePreview && h.policyInProject(project) {
		result = contract.NewResult(op, requestID, "cli")
		result.Outcome = contract.Refused
		result.Error = &contract.Error{Code: "not_authorized", Category: "denied", Message: "The operator policy is not usable for this project: it lies inside it. A project can never choose the program that runs.", Retryable: false, NextAction: "request_authorization"}
	} else if unavailable != nil {
		result = unavailableResult(op, requestID, "cli", unavailable)
	} else {
		result = runCrashable(func() contract.Result {
			m := line.migrate
			switch op {
			case contract.MigratePreview:
				return svc.Preview(ctx, migrate.PreviewRequest{Meta: meta, ProjectRoot: project, DecisionsPath: m.decisions})
			case contract.MigrateApply:
				return svc.Apply(ctx, migrate.ApplyRequest{Meta: meta, ProjectRoot: project, PlanID: m.planID, ExpectedInputDigest: m.digest, DecisionsPath: m.decisions, Confirmed: line.life.yes})
			}
			return svc.Rollback(ctx, migrate.RollbackRequest{Meta: meta, ProjectRoot: project, PlanID: m.planID, ExpectedInputDigest: m.digest, Confirmed: line.life.yes})
		})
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
	if err := output.Write(h.stdout, result, output.Options{Format: format, Color: color, Redactor: redactor}); err != nil {
		return 5
	}
	return result.ExitCode()
}
