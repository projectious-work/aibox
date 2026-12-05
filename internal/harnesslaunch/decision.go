// Package harnesslaunch decides and performs the launch of one harness in a
// pane (harness-state@v2, launcher.launchSemantics). The decision is a pure
// function of the projection and the file system state of the harness
// executable; the launch itself runs one path with no argument.
package harnesslaunch

import (
	"fmt"
	"path/filepath"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/harnessstate"
)

// DecisionSchemaVersion is the schemaVersion of Decision.
const DecisionSchemaVersion = "aibox.harness-launch/v1"

// AddedVariable is the one variable that a launch adds (HS-082), the
// registered v0 name AIBOX_AGENT_HARNESS.
const AddedVariable = "AIBOX_AGENT_HARNESS"

// Decision is schemas/launch-decision.schema.json.
type Decision struct {
	SchemaVersion    string   `json:"schemaVersion"`
	Harness          *string  `json:"harness"`
	Decision         string   `json:"decision"`
	Reason           string   `json:"reason"`
	Argv             []string `json:"argv"`
	Warning          *string  `json:"warning"`
	EnvironmentAdded []string `json:"environmentAdded"`
}

var details = map[string]string{
	"no_selection":          "no harness is requested for a pane",
	"not_requested":         "the harness is not requested in the project definition",
	"not_in_catalog":        "the id is not a harness of the catalog",
	"host_only":             "the harness runs on the host and has no container pane",
	"binary_missing":        "the harness executable is not installed in the image",
	"binary_not_executable": "the harness executable is not an executable regular file",
}

// WarningLine returns the stderr line of a reason (launcher.warningLine). The
// harness is a catalog id or empty; detail overrides the fixed text.
func WarningLine(code, harness, detail string) string {
	if harness == "" {
		harness = "none"
	}
	if detail == "" {
		detail = details[code]
	}
	return fmt.Sprintf("aibox-harness: %s harness=%s %s", code, harness, detail)
}

// Decide applies launchSemantics.decision in order. id is empty when the
// command line named none; binDir is harnesses.binDir.
func Decide(state *contract.HarnessState, id, binDir string) Decision {
	fallback := func(harness, reason string) Decision {
		d := Decision{SchemaVersion: DecisionSchemaVersion, Decision: "shell_fallback", Reason: reason,
			Argv: []string{}, EnvironmentAdded: []string{}}
		if harness != "" {
			d.Harness = &harness
		}
		line := WarningLine(reason, harness, "")
		d.Warning = &line
		return d
	}
	if id == "" {
		if len(state.Panes) == 0 {
			return fallback("", "no_selection")
		}
		id = state.Panes[0]
	}
	identity, known := harnessstate.Lookup(id)
	if !harnessstate.IDPattern.MatchString(id) {
		return fallback("", "not_in_catalog")
	}
	if !known {
		// A valid-looking id that is not a catalog id is named in the document
		// but never echoed into the warning line.
		d := fallback("", "not_in_catalog")
		d.Harness = &id
		return d
	}
	if identity.HostOnly {
		return fallback(id, "host_only")
	}
	inPanes := false
	for _, pane := range state.Panes {
		inPanes = inPanes || pane == id
	}
	if !inPanes {
		return fallback(id, "not_requested")
	}
	path := filepath.Join(binDir, identity.Binary)
	switch harnessstate.Executable(path) {
	case harnessstate.Missing:
		return fallback(id, "binary_missing")
	case harnessstate.NotExecutable:
		return fallback(id, "binary_not_executable")
	}
	return Decision{SchemaVersion: DecisionSchemaVersion, Harness: &id, Decision: "exec", Reason: "launched",
		Argv: []string{path}, EnvironmentAdded: []string{AddedVariable}}
}
