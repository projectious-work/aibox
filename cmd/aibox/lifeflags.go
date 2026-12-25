package main

import (
	"fmt"
	"path/filepath"
	"regexp"
	"slices"

	"github.com/projectious-work/aibox/internal/settings"
)

// idPattern is ids.pattern of environment-lifecycle@v2: request IDs, resource
// IDs, operation IDs and runtime context names.
var idPattern = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$`)

// lifeArgs are the arguments of the lifecycle commands of cli.commands.
type lifeArgs struct {
	config, runtimeContext, policy, requestID string
	resourceID, digest, homeVolume, harness   string
	operationID                               string
	noInput, yes, purgeHome, noCache          bool
	frozen, noFrozen                          bool
}

// operatorArgs are the options of mcp serve that belong to the operator context.
type operatorArgs struct {
	context   string
	policy    string
	requester string
	// decisions is --migration-decisions (OI-347).
	decisions      string
	decisionsGiven bool
}

var (
	lifeAll  = []string{commandBuild, commandUp, commandStop, commandRemove, commandRebuild, commandStatus, commandOperationStatus, commandAttach}
	lifeRun  = []string{commandBuild, commandUp, commandStop, commandRemove, commandRebuild, commandStatus, commandOperationStatus}
	lifeMut  = []string{commandBuild, commandUp, commandStop, commandRemove, commandRebuild}
	lifeFrz  = []string{commandBuild, commandUp, commandRebuild}
	lifeCtl  = []string{commandBuild, commandUp, commandStop, commandRemove, commandRebuild, commandStatus}
	lifeYes  = []string{commandBuild, commandUp, commandRemove, commandRebuild}
	lifeRes  = []string{commandStop, commandRemove, commandRebuild, commandStatus, commandAttach}
	lifeFlag = []string{commandBuild, commandRebuild}
)

// extraFlags are the flags of the lifecycle commands and of mcp serve
// --context operator (environment-lifecycle@v2 cli and mcp). The flags of
// settings-and-logging@v1 stay in flagTable, which a drift test compares.
var extraFlags = []flagSpec{
	{name: "--format", takesValue: true, setting: true, commands: lifeAll},
	{name: "--color", takesValue: true, setting: true, commands: lifeAll},
	{name: "--log-level", takesValue: true, setting: true, commands: lifeAll},
	{name: "--log-format", takesValue: true, setting: true, commands: lifeAll},
	{name: "--log-file", takesValue: true, setting: true, commands: lifeAll},
	{name: "--timeout", takesValue: true, setting: true, commands: lifeRun},
	{name: "--context", takesValue: true, commands: lifeAll},
	{name: "--settings-file", takesValue: true, commands: lifeAll},
	{name: "--env-file", takesValue: true, repeatable: true, commands: lifeAll},
	{name: "--project", takesValue: true, commands: lifeAll},
	{name: "--config", takesValue: true, commands: lifeAll},
	{name: "--runtime-context", takesValue: true, commands: lifeAll},
	{name: "--policy", takesValue: true, commands: append(slices.Clone(lifeAll), commandMCPServe)},
	{name: "--requester", takesValue: true, commands: []string{commandMCPServe}},
	{name: "--migration-decisions", takesValue: true, commands: []string{commandMCPServe}},
	{name: "--request-id", takesValue: true, commands: append(slices.Clone(lifeRun), commandInspect)},
	{name: "--no-input", commands: lifeMut},
	{name: "--resource-id", takesValue: true, commands: lifeRes},
	{name: "--expected-input-digest", takesValue: true, commands: lifeCtl},
	{name: "--frozen-lockfile", commands: lifeFrz},
	{name: "--no-frozen-lockfile", commands: lifeFrz},
	{name: "--no-cache", commands: lifeFlag},
	{name: "--yes", commands: lifeYes},
	{name: "--purge-home", commands: []string{commandRemove}},
	{name: "--home-volume", takesValue: true, commands: []string{commandRemove}},
	{name: "--harness", takesValue: true, commands: []string{commandAttach}},
	{name: "--format", takesValue: true, setting: true, commands: doctorOnly},
	{name: "--color", takesValue: true, setting: true, commands: doctorOnly},
	{name: "--log-level", takesValue: true, setting: true, commands: doctorOnly},
	{name: "--log-format", takesValue: true, setting: true, commands: doctorOnly},
	{name: "--log-file", takesValue: true, setting: true, commands: doctorOnly},
	{name: "--timeout", takesValue: true, setting: true, commands: doctorOnly},
	{name: "--context", takesValue: true, commands: doctorOnly},
	{name: "--settings-file", takesValue: true, commands: doctorOnly},
	{name: "--env-file", takesValue: true, repeatable: true, commands: doctorOnly},
	{name: "--project", takesValue: true, commands: doctorOnly},
	{name: "--config", takesValue: true, commands: doctorOnly},
	{name: "--runtime-context", takesValue: true, commands: doctorOnly},
	{name: "--policy", takesValue: true, commands: doctorOnly},
	{name: "--request-id", takesValue: true, commands: doctorOnly},
	{name: "--expected-input-digest", takesValue: true, commands: doctorOnly},
	{name: "--check", takesValue: true, repeatable: true, commands: doctorOnly},
	{name: "--online", commands: doctorOnly},
}

var doctorOnly = []string{commandDoctor}

func isLifecycle(command string) bool { return slices.Contains(lifeAll, command) }

// applyExtra records a flag of extraFlags that apply does not know.
func (line *commandLine) applyExtra(name, value string) *settings.Rejection {
	l := &line.life
	switch name {
	case "--config":
		l.config = value
	case "--runtime-context":
		l.runtimeContext = value
	case "--policy":
		if line.command == commandMCPServe {
			line.operator.policy = value
		} else {
			l.policy = value
		}
	case "--requester":
		line.operator.requester = value
	case "--migration-decisions":
		line.operator.decisions, line.operator.decisionsGiven = value, true
	case "--request-id":
		l.requestID = value
	case "--no-input":
		l.noInput = true
	case "--resource-id":
		l.resourceID = value
	case "--expected-input-digest":
		l.digest = value
	case "--frozen-lockfile":
		l.frozen = true
	case "--no-frozen-lockfile":
		l.noFrozen = true
	case "--no-cache":
		l.noCache = true
	case "--yes":
		l.yes = true
	case "--purge-home":
		l.purgeHome = true
	case "--home-volume":
		l.homeVolume = value
	case "--harness":
		l.harness = value
	case "--target-policy":
		line.target.policy = value
	case "--check":
		line.doctor.checks = append(line.doctor.checks, value)
	case "--online":
		line.doctor.online = true
	default:
		if !line.applyRefresh(name, value) && !line.applyMigrate(name, value) {
			line.applyLogs(name, value)
		}
	}
	return nil
}

// check applies the flag rules of cli.flagRules and cli.purgeHome. Values of
// the settings flags are checked later, by the resolver.
func (l *lifeArgs) check(command string) *settings.Rejection {
	switch {
	case l.requestID != "" && !idPattern.MatchString(l.requestID):
		return settings.Usage("--request-id does not match the request ID pattern")
	case l.frozen && l.noFrozen:
		return settings.Usage("--frozen-lockfile and --no-frozen-lockfile are exclusive")
	case l.policy != "" && !filepath.IsAbs(l.policy):
		return settings.Usage("--policy needs an absolute path")
	case command == commandOperationStatus && l.operationID == "":
		return settings.Usage("operation status needs an OPERATION_ID")
	case command == commandOperationStatus && !idPattern.MatchString(l.operationID):
		return settings.Usage("the OPERATION_ID does not match the ID pattern")
	case l.purgeHome != (l.homeVolume != ""):
		return settings.Usage("--purge-home and --home-volume go together")
	}
	if l.yes {
		switch command {
		case commandBuild, commandUp:
			if l.digest == "" {
				return settings.Usage("--yes requires --expected-input-digest")
			}
		case commandRemove, commandRebuild:
			if l.digest == "" || l.resourceID == "" {
				return settings.Usage("--yes requires --resource-id and --expected-input-digest")
			}
		}
	}
	return nil
}

// check applies the rules of mcp.options: the operator context needs a
// policy, and the policy, the requester and the decisions file belong only to it.
func (o *operatorArgs) check() *settings.Rejection {
	if o.context != "operator" {
		if o.policy != "" || o.requester != "" || o.decisionsGiven {
			return settings.Usage("--policy, --requester and --migration-decisions belong to --context operator")
		}
		return nil
	}
	switch {
	case o.policy == "":
		return settings.Usage("--context operator requires --policy")
	case !filepath.IsAbs(o.policy):
		return settings.Usage("--policy needs an absolute path")
	case o.decisionsGiven && (!filepath.IsAbs(o.decisions) || len([]rune(o.decisions)) > 4096):
		return settings.Usage("--migration-decisions needs an absolute path")
	case o.requester != "" && !idPattern.MatchString(o.requester):
		return settings.Usage(fmt.Sprintf("--requester %q is not an ID", o.requester))
	}
	return nil
}
