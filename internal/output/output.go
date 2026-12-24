// Package output writes an operation result to stdout as JSON, YAML or a
// human summary (settings-and-logging@v1, output). It writes nothing else to
// stdout; diagnostics go to stderr through the logging package.
package output

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"strings"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/redact"
)

// The result formats of output.formats.
const (
	Human = "human"
	JSON  = "json"
	YAML  = "yaml"
)

// Options selects the format of one result.
type Options struct {
	// Format is output.format.
	Format string
	// Color enables ANSI colour; see ColorEnabled.
	Color bool
	// Redactor redacts the human summary, including the workspace root.
	Redactor *redact.Redactor
	// Notes are extra lines of the human summary (for example the include line of TW-016); the JSON
	// result does not carry them.
	Notes []string
	// Exit is the exit code of the command, closing the human form of doctor.
	Exit int
}

// Write writes the result in the selected format, followed by a newline.
func Write(out io.Writer, result contract.Result, options Options) error {
	encoded, err := json.Marshal(result)
	if err != nil {
		return err
	}
	switch options.Format {
	case JSON:
		_, err = out.Write(append(encoded, '\n'))
	case YAML:
		var text []byte
		text, err = ToYAML(encoded)
		if err == nil {
			_, err = out.Write(text)
		}
	default:
		// human output shows no control or format character of a value
		// (textRules.events); the breaks that aibox writes stay
		clean, cleanEncoded := cleaned(result, encoded)
		_, err = io.WriteString(out, options.Redactor.Secrets(humanSummary(clean, cleanEncoded, options.Color)+humanDoctor(result, cleanEncoded, options)+humanNotes(options.Notes)))
	}
	return err
}

// cleaned applies redact.Clean, after a first redaction, to every string of a
// result; where that fails the result is returned as it is.
func cleaned(result contract.Result, encoded []byte) (contract.Result, []byte) {
	var value any
	decoder := json.NewDecoder(bytes.NewReader(encoded))
	decoder.UseNumber()
	if decoder.Decode(&value) != nil {
		return result, encoded
	}
	var walk func(any) any
	walk = func(v any) any {
		switch typed := v.(type) {
		case string:
			return redact.Clean(typed)
		case []any:
			for i := range typed {
				typed[i] = walk(typed[i])
			}
		case map[string]any:
			for key := range typed {
				typed[key] = walk(typed[key])
			}
		}
		return v
	}
	data, err := json.Marshal(walk(value))
	var out contract.Result
	if err != nil || json.Unmarshal(data, &out) != nil {
		return result, encoded
	}
	return out, data
}

// ColorEnabled is output.colorRule: colour only in human output, only when
// NO_COLOR is unset or empty, and only when color is always, or auto with a
// terminal on stdout (OUT-005).
func ColorEnabled(format, color, noColor string, terminal bool) bool {
	return format == Human && noColor == "" && (color == "always" || color == "auto" && terminal)
}

// BootstrapDiagnostic is the one-line form of output.bootstrapDiagnostic:
// "aibox: invalid_input: <reason>: <text>", with the text redacted and the
// home prefix written as ~ (OUT-007).
func BootstrapDiagnostic(reason, message string, redactor *redact.Redactor) string {
	message = strings.Map(func(r rune) rune {
		if r < 0x20 || r == 0x7f {
			return ' '
		}
		return r
	}, redactor.All(message))
	message = strings.Join(strings.Fields(message), " ")
	if runes := []rune(message); len(runes) > 4096 {
		message = string(runes[:4096])
	}
	if message == "" {
		message = "the request was rejected"
	}
	return fmt.Sprintf("aibox: invalid_input: %s: %s\n", reason, message)
}

const (
	green  = "\x1b[32m"
	red    = "\x1b[31m"
	yellow = "\x1b[33m"
	reset  = "\x1b[0m"
)

func paint(text, color string, enabled bool) string {
	if !enabled {
		return text
	}
	return color + text + reset
}

// humanSummary is text for a person; its wording is not a contract (D6).
// It always names the operation, the outcome and, on failure, the error code.
func humanSummary(result contract.Result, encoded []byte, color bool) string {
	var b strings.Builder
	outcomeColor := red
	if result.Outcome == contract.Succeeded || result.Outcome == contract.NoChange {
		outcomeColor = green
	}
	fmt.Fprintf(&b, "%s %s\n", result.Operation, paint(string(result.Outcome), outcomeColor, color))
	fmt.Fprintf(&b, "  request: %s\n", result.RequestID)
	if result.Target != nil {
		fmt.Fprintf(&b, "  workspace: %s\n", result.Target.WorkspaceRoot)
	}
	if result.Error != nil {
		fmt.Fprintf(&b, "  error: %s (%s)\n  message: %s\n  next action: %s\n", paint(result.Error.Code, red, color),
			result.Error.Category, result.Error.Message, result.Error.NextAction)
	}
	var envelope struct {
		Data *contract.WorkspaceData `json:"data"`
	}
	if json.Unmarshal(encoded, &envelope) == nil && envelope.Data != nil {
		writeWorkspace(&b, *envelope.Data)
	}
	writeLifecycle(&b, result, encoded)
	writeMigration(&b, result, encoded)
	writeLocal(&b, result, encoded)
	if len(result.Warnings) > 0 {
		b.WriteString("  warnings:\n")
		for _, warning := range result.Warnings {
			fmt.Fprintf(&b, "    %s\n", paint(warning, yellow, color))
		}
	}
	return b.String()
}

func humanNotes(notes []string) string {
	var b strings.Builder
	for _, note := range notes {
		fmt.Fprintf(&b, "  %s\n", note)
	}
	return b.String()
}

func writeWorkspace(b *strings.Builder, data contract.WorkspaceData) {
	if data.State != "" {
		fmt.Fprintf(b, "  state: %s\n", data.State)
	}
	if len(data.Configuration) > 0 {
		b.WriteString("  configuration:\n")
		for _, entry := range data.Configuration {
			fmt.Fprintf(b, "    %s = %s (%s: %s)\n", entry.Key, humanValue(entry.Value), entry.Layer, entry.Source)
		}
	}
	if len(data.SettingsSources) > 0 {
		b.WriteString("  settings sources:\n")
		for _, source := range data.SettingsSources {
			fmt.Fprintf(b, "    %s: %s (%s)\n", source.Layer, source.Path, source.State)
		}
	}
	writeCredentialDelivery(b, data)
}

func writeCredentialDelivery(b *strings.Builder, data contract.WorkspaceData) {
	if data.CredentialDelivery == nil {
		return
	}
	b.WriteString("  credential delivery (review aid, read-only):\n")
	if len(*data.CredentialDelivery) == 0 {
		b.WriteString("    none requested\n")
	}
	for _, entry := range *data.CredentialDelivery {
		fmt.Fprintf(b, "    %s %s -> %s %s %s\n", entry.Class, entry.Kind, humanValue(entry.Target), entry.Access, humanValue(entry.Input))
	}
	if data.CredentialDeliveryTruncated {
		b.WriteString("    truncated at 256 entries\n")
	}
}

func humanValue(value any) string {
	if value == nil {
		return "unset"
	}
	var b bytes.Buffer
	encoder := json.NewEncoder(&b)
	encoder.SetEscapeHTML(false)
	_ = encoder.Encode(value)
	return strings.TrimSuffix(b.String(), "\n")
}

// writeLifecycle adds what a person needs of an environment-lifecycle@v2
// result: the resources with their IDs and states (the image ID of a build,
// the container ID and state of the others), the retained data and the
// operation ID of the record. Its wording is not a contract (D6).
func writeLifecycle(b *strings.Builder, result contract.Result, encoded []byte) {
	var envelope struct {
		Data struct {
			Resources []struct {
				Kind    string `json:"kind"`
				ID      string `json:"id"`
				Role    string `json:"role"`
				State   string `json:"state"`
				ImageID string `json:"imageId"`
			} `json:"resources"`
			// Images is data.images of a build: the image ID and its names.
			Images []struct {
				ID    string   `json:"id"`
				State string   `json:"state"`
				Names []string `json:"names"`
			} `json:"images"`
			RetainedData  []string `json:"retainedData"`
			PreviousState string   `json:"previousState"`
		} `json:"data"`
	}
	if json.Unmarshal(encoded, &envelope) != nil {
		return
	}
	data := envelope.Data
	if data.PreviousState != "" {
		fmt.Fprintf(b, "  previous state: %s\n", data.PreviousState)
	}
	for _, image := range data.Images {
		fmt.Fprintf(b, "  image %s", image.ID)
		if image.State != "" {
			fmt.Fprintf(b, " (%s)", image.State)
		}
		if len(image.Names) > 0 {
			fmt.Fprintf(b, " %s", strings.Join(image.Names, ", "))
		}
		b.WriteString("\n")
	}
	for _, resource := range data.Resources {
		fmt.Fprintf(b, "  %s %s", resource.Kind, resource.ID)
		if resource.State != "" {
			fmt.Fprintf(b, " (%s)", resource.State)
		}
		if resource.ImageID != "" && resource.Kind != "image" {
			fmt.Fprintf(b, " image %s", resource.ImageID)
		}
		b.WriteString("\n")
	}
	if len(data.RetainedData) > 0 {
		b.WriteString("  retained data:\n")
		for _, item := range data.RetainedData {
			fmt.Fprintf(b, "    %s\n", item)
		}
	}
	for _, reference := range result.Evidence {
		if id, found := strings.CutPrefix(reference, "operation-record:"); found {
			fmt.Fprintf(b, "  operation: %s\n", id)
		}
	}
}

// writeMigration adds what a person needs of a v0-migration@v1 result: the plan identifier and digest to confirm with,
// the manifest, and each finding with its class, code, path and message. Its wording is not a contract (D6).
func writeMigration(b *strings.Builder, result contract.Result, encoded []byte) {
	switch result.Operation {
	case contract.MigratePreview, contract.MigrateApply, contract.MigrateRollback:
	default:
		return
	}
	var envelope struct {
		Data struct {
			PlanID    string `json:"planId"`
			Manifest  string `json:"manifest"`
			Activated bool   `json:"activated"`
			Conflicts []struct {
				Code     string `json:"code"`
				Severity string `json:"severity"`
				Message  string `json:"message"`
				Path     string `json:"path"`
			} `json:"conflicts"`
		} `json:"data"`
	}
	if json.Unmarshal(encoded, &envelope) != nil || envelope.Data.PlanID == "" {
		return
	}
	data := envelope.Data
	fmt.Fprintf(b, "  plan: %s\n", data.PlanID)
	if result.InputDigest != "" {
		fmt.Fprintf(b, "  digest: %s\n", result.InputDigest)
	}
	if data.Manifest != "" {
		fmt.Fprintf(b, "  manifest: %s\n", data.Manifest)
	}
	if result.Operation != contract.MigratePreview {
		fmt.Fprintf(b, "  activated: %t\n", data.Activated)
	}
	for _, path := range result.ChangedResources {
		fmt.Fprintf(b, "  changed: %s\n", path)
	}
	for _, f := range data.Conflicts {
		line := fmt.Sprintf("  %s %s", f.Severity, f.Code)
		if f.Path != "" {
			line += " " + f.Path
		}
		fmt.Fprintf(b, "%s: %s\n", line, f.Message)
	}
}
