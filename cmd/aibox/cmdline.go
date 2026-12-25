package main

import (
	"fmt"
	"slices"
	"strings"

	"github.com/projectious-work/aibox/internal/settings"
)

// The commands of commands.inScope.
const (
	commandInspect  = "inspect"
	commandMCPServe = "mcp serve"
	commandVersion  = "version"
	commandHelp     = "help"
	commandLogs     = "logs"
	// commandRefresh is refresh_workspace of terminal-workspace@v3 (OI-330).
	commandRefresh = "refresh"
	// commandDoctor is check_workspace and check_environment of doctor@v3.
	commandDoctor = "doctor"
)

// The lifecycle commands of environment-lifecycle@v2 (cli.commands).
const (
	commandBuild           = "build"
	commandUp              = "up"
	commandStop            = "stop"
	commandRemove          = "remove"
	commandRebuild         = "rebuild"
	commandStatus          = "status"
	commandOperationStatus = "operation status"
	commandAttach          = "attach"
)

// flagSpec is one row of cli.flags or settings.selectors.
type flagSpec struct {
	name       string
	takesValue bool
	repeatable bool
	// setting is true when the flag sets a settings key at the invocation layer.
	setting  bool
	commands []string
}

var both = []string{commandInspect, commandMCPServe}
var inspectOnly = []string{commandInspect}

// flagTable drives the parser; a drift test compares it with interfaces.json.
var flagTable = []flagSpec{
	{name: "--format", takesValue: true, setting: true, commands: inspectOnly},
	{name: "--color", takesValue: true, setting: true, commands: inspectOnly},
	{name: "--log-level", takesValue: true, setting: true, commands: both},
	{name: "--log-format", takesValue: true, setting: true, commands: both},
	{name: "--log-file", takesValue: true, setting: true, commands: both},
	{name: "--timeout", takesValue: true, setting: true, commands: both},
	{name: "--effective-config", commands: inspectOnly},
	{name: "--context", takesValue: true, commands: both},
	{name: "--settings-file", takesValue: true, commands: both},
	{name: "--env-file", takesValue: true, repeatable: true, commands: both},
	{name: "--project", takesValue: true, commands: inspectOnly},
}

// commandLine is a parsed command line. When usage is set the command line
// was rejected; the rejection hints are still filled in.
type commandLine struct {
	command           string
	flags             []settings.Flag
	settingsFile      string
	settingsFileGiven bool
	envFiles          []string
	project           string
	effectiveConfig   bool
	usage             *settings.Rejection

	// life holds the arguments of a lifecycle command; operator holds the
	// options of mcp serve --context operator.
	life     lifeArgs
	operator operatorArgs
	logs     logsArgs
	doctor   doctorArgs
	refresh  refreshArgs
	migrate  migrateArgs
	target   targetArgs
	// opContext is the --context of operation status: local or operator.
	opContext string
	// valueError marks a well-formed command line whose value the operation
	// refuses: it is an invalid_request result in every format (OI-103).
	valueError bool
	// helpTopic is the command that help is asked for; empty for the overview.
	helpTopic string

	// Hints for a rejected command line (logging.rejectionFormat, OUT-006).
	logFormatJSONL bool
	logLevelOff    bool
	envelopeFormat string
}

// parseCommandLine follows cli.syntax: --name value and --name=value; an
// unknown flag, a flag on a command that does not list it, a repeated
// non-repeatable flag, a value on --effective-config and any positional
// argument are usage_error (CFG-056). It checks no setting value: the
// resolver does that at the invocation layer, after the lower layers.
func parseCommandLine(args []string) commandLine {
	line := commandLine{project: "."}
	if len(args) == 0 {
		line.command = commandHelp
		return line
	}
	var rest []string
	if topic, asked := helpRequest(args); asked {
		line.command, line.helpTopic = commandHelp, topic
		return line
	}
	switch args[0] {
	case "help", "--help", "-h":
		line.command, rest = commandHelp, args[1:]
	case "logs":
		line.command, rest = commandLogs, args[1:]
	case "refresh":
		line.command, rest = commandRefresh, args[1:]
	case "migrate":
		if len(args) < 2 || (args[1] != "preview" && args[1] != "apply" && args[1] != "rollback") {
			line.command = commandMigratePreview
			line.usage = settings.Usage("the migrate commands are migrate preview, migrate apply and migrate rollback")
			line.collectHints(args[1:])
			return line
		}
		line.command, rest = "migrate "+args[1], args[2:]
	case "target":
		if len(args) < 2 || args[1] != "verify" {
			line.command = commandTargetVerify
			line.usage = settings.Usage("the only target command is target verify")
			line.collectHints(args[1:])
			return line
		}
		line.command, rest = commandTargetVerify, args[2:]
	case "doctor":
		line.command, rest = commandDoctor, args[1:]
	case "version", "--version":
		line.command, rest = commandVersion, args[1:]
	case "inspect":
		line.command, rest = commandInspect, args[1:]
	case commandBuild, commandUp, commandStop, commandRemove, commandRebuild, commandStatus, commandAttach:
		line.command, rest = args[0], args[1:]
	case "operation":
		if len(args) < 2 || args[1] != "status" {
			line.command = commandOperationStatus
			line.usage = settings.Usage("the only operation command is operation status")
			line.collectHints(args[1:])
			return line
		}
		line.command, rest = commandOperationStatus, args[2:]
	case "mcp":
		line.command = commandMCPServe
		if len(args) < 2 || args[1] != "serve" {
			line.usage = settings.Usage("the only mcp command is mcp serve")
			line.collectHints(args[1:])
			return line
		}
		rest = args[2:]
	default:
		line.command = ""
		line.usage = settings.Usage("this command is not available in aibox v1")
		line.collectHints(args[1:])
		return line
	}
	if line.command == commandHelp || line.command == commandVersion {
		if len(rest) > 0 {
			line.usage = settings.Usage(fmt.Sprintf("%s takes no arguments", line.command))
		}
		return line
	}
	line.collectHints(rest)
	line.usage = line.parseFlags(rest)
	return line
}

func (line *commandLine) parseFlags(rest []string) *settings.Rejection {
	seen := map[string]bool{}
	for index := 0; index < len(rest); index++ {
		token := rest[index]
		if token == "--" {
			// end of options: the remaining arguments are positional
			operands := rest[index+1:]
			if line.command == commandTargetVerify && len(operands) == 1 && line.target.directory == "" {
				line.target.directory = operands[0]
				break
			}
			if line.command == commandOperationStatus && len(operands) == 1 && line.life.operationID == "" {
				line.life.operationID = operands[0]
				break
			}
			return settings.Usage("positional arguments after -- are not allowed here")
		}
		if !strings.HasPrefix(token, "--") {
			if line.command == commandOperationStatus && token != "--" && !strings.HasPrefix(token, "-") && line.life.operationID == "" {
				line.life.operationID = token
				continue
			}
			if line.command == commandTargetVerify && !strings.HasPrefix(token, "-") && line.target.directory == "" {
				line.target.directory = token
				continue
			}
			return settings.Usage(fmt.Sprintf("positional argument %q is not allowed", token))
		}
		name, value, hasValue := strings.Cut(token, "=")
		spec, ok := lookupFlag(name, line.command)
		if !ok {
			return settings.Usage(fmt.Sprintf("%s is not a flag of %s", name, line.command))
		}
		if seen[name] && !spec.repeatable {
			return settings.Usage(fmt.Sprintf("%s is given more than once", name))
		}
		seen[name] = true
		switch {
		case !spec.takesValue && hasValue:
			return settings.Usage(fmt.Sprintf("%s takes no value", name))
		case spec.takesValue && !hasValue:
			if index+1 >= len(rest) {
				return settings.Usage(fmt.Sprintf("%s needs a value", name))
			}
			index++
			value = rest[index]
		}
		if rejection := line.apply(spec, value); rejection != nil {
			return rejection
		}
	}
	if len(line.envFiles) > settings.MaxEnvFiles {
		return settings.Usage(fmt.Sprintf("at most %d environment files may be named", settings.MaxEnvFiles))
	}
	if line.command == commandAttach {
		for _, flag := range line.flags {
			if flag.Name == "--format" && (flag.Value == "json" || flag.Value == "yaml") {
				return settings.Usage("attach is a terminal session and refuses --format " + flag.Value)
			}
		}
	}
	if line.command == commandMCPServe {
		return line.operator.check()
	}
	if line.command == commandInspect && line.life.requestID != "" && !idPattern.MatchString(line.life.requestID) {
		return settings.Usage("--request-id does not match the request ID pattern")
	}
	if line.command == commandLogs {
		return line.checkLogs()
	}
	if line.command == commandRefresh {
		return line.checkRefresh()
	}
	if isMigrate(line.command) {
		return line.checkMigrate()
	}
	if line.command == commandTargetVerify {
		return line.checkTarget()
	}
	if line.command == commandDoctor {
		return line.checkDoctor()
	}
	if line.command == commandOperationStatus && line.opContext == "local" {
		return line.checkLocalOperationStatus()
	}
	if isLifecycle(line.command) {
		return line.life.check(line.command)
	}
	return nil
}

func (line *commandLine) apply(spec flagSpec, value string) *settings.Rejection {
	switch {
	case spec.setting:
		line.flags = append(line.flags, settings.Flag{Name: spec.name, Value: value})
	case spec.name == "--effective-config":
		line.effectiveConfig = true
	case spec.name == "--context":
		switch {
		case line.command == commandMCPServe && (value == "knowledge" || value == "local" || value == "operator"):
			line.operator.context = value
		case line.command == commandLogs && (value == "local" || value == "operator"):
			line.logs.context = value
		case value == "local" && line.command == commandInspect:
		case value == "operator" && isLifecycle(line.command):
			line.opContext = value
		case value == "local" && line.command == commandOperationStatus:
			line.opContext = value
		case (value == "local" || value == "operator") && line.command == commandDoctor:
			line.opContext = value
		default:
			return settings.Usage("--context " + value + " is not available for " + line.command)
		}
	case spec.name == "--settings-file":
		line.settingsFile, line.settingsFileGiven = value, true
	case spec.name == "--env-file":
		line.envFiles = append(line.envFiles, value)
	case spec.name == "--project":
		line.project = value
	default:
		return line.applyExtra(spec.name, value)
	}
	return nil
}

func lookupFlag(name, command string) (flagSpec, bool) {
	for _, spec := range append(slices.Clone(flagTable), extraFlags...) {
		if spec.name == name && slices.Contains(spec.commands, command) {
			return spec, true
		}
	}
	return flagSpec{}, false
}

// collectHints reads --log-format jsonl, --log-level off and --format json
// or yaml from a command line that may be rejected, so the rejection can be
// written in the requested form (logging.rejectionFormat, OUT-006).
func (line *commandLine) collectHints(rest []string) {
	for index := 0; index < len(rest); index++ {
		name, value, hasValue := strings.Cut(rest[index], "=")
		if !hasValue && index+1 < len(rest) && (name == "--log-format" || name == "--log-level" || name == "--format") {
			value = rest[index+1]
		}
		switch name {
		case "--log-format":
			line.logFormatJSONL = line.logFormatJSONL || value == "jsonl"
		case "--log-level":
			line.logLevelOff = line.logLevelOff || value == "off"
		case "--format":
			// Reading 12: the first occurrence with a valid envelope format decides.
			if line.envelopeFormat == "" && (value == "json" || value == "yaml") {
				line.envelopeFormat = value
			}
		}
	}
}
