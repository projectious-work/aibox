package doctorfacts

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"strconv"
	"strings"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/doctor"
	"github.com/projectious-work/aibox/internal/logging"
	"github.com/projectious-work/aibox/internal/project"
	"github.com/projectious-work/aibox/internal/redact"
	"github.com/projectious-work/aibox/internal/settings"
)

// SettingsOf turns the diagnostic resolution into the settings facts of the
// core: the layer, source and shadowed layers of each key, and the first
// defect. Sources of the project layer are written as <PROJECT>/<relative>
// and every source passes the redaction (home prefix as ~).
func SettingsOf(diagnostic settings.Diagnostic, redactor *redact.Redactor, root string) doctor.Settings {
	var out doctor.Settings
	source := func(text string) string {
		if rel, ok := strings.CutPrefix(text, root+"/"); ok && root != "" {
			text = "<PROJECT>/" + rel
		}
		return redactor.All(text)
	}
	if diagnostic.Resolved != nil {
		for _, s := range diagnostic.Resolved.Settings {
			entry := doctor.Entry{Key: s.Key.Name, Layer: string(s.Layer), Source: source(s.Source)}
			for _, lower := range s.Overridden {
				entry.Overridden = append(entry.Overridden, string(lower.Layer))
			}
			out.Entries = append(out.Entries, entry)
		}
	}
	if f := diagnostic.Failure; f != nil {
		layer := string(f.Layer)
		if layer == "" {
			layer = "built_in"
		}
		out.Failure = &doctor.Failure{Reason: string(f.Reason), Layer: layer, Key: f.Key, Source: source(f.Source)}
	}
	return out
}

// Digest is the input digest of the project: the one inspect_workspace gives
// for the same root, or, where the definition cannot be read, the digest of
// the empty manifest of the root.
func Digest(root string) string {
	if _, digest, err := project.HashInputManifest(root, []string{doctor.DefaultConfig}, "", ""); err == nil {
		return digest
	}
	encoded, _ := json.Marshal(project.InputManifest{Version: "aibox.input-manifest/v1", ProjectRoot: root, Files: []project.ManifestFile{}})
	sum := sha256.Sum256(encoded)
	return "sha256:" + hex.EncodeToString(sum[:])
}

// ExitOf derives the exit code of the command from a finished doctor result.
func ExitOf(result contract.Result, explicit bool) int {
	if data, ok := result.Data.(doctor.Data); ok && result.Outcome == contract.Succeeded {
		return doctor.ExitClass(data.Findings, data.Complete, explicit)
	}
	return result.ExitCode()
}

// Emit writes the events doctor.check (one per finding, debug) and doctor.finished (info).
func Emit(emit func(logging.Event), operation contract.Operation, initiator string, data doctor.Data, exit int) {
	failed := 0
	for _, f := range data.Findings {
		if f.Status == doctor.Failed {
			failed++
		}
		emit(logging.Event{Severity: logging.Debug, Name: "doctor.check", Component: "doctor", Operation: string(operation), Initiator: initiator,
			Fields: map[string]string{"code": f.Code, "status": f.Status, "reason": f.Reason()}})
	}
	emit(logging.Event{Severity: logging.Info, Name: "doctor.finished", Component: "doctor", Operation: string(operation), Initiator: initiator,
		Fields: map[string]string{"findings": strconv.Itoa(len(data.Findings)), "failed": strconv.Itoa(failed),
			"complete": strconv.FormatBool(data.Complete), "exit": strconv.Itoa(exit)}})
}

// Redact passes every message and path of a result through the redaction of settings-and-logging@v1: the one
// walk of the use case of the context local and of the context operator. A nil redactor leaves the data.
func Redact(redactor *redact.Redactor, data doctor.Data) doctor.Data {
	if redactor == nil {
		return data
	}
	for i := range data.Findings {
		f := &data.Findings[i]
		f.Message, f.Path = redactor.All(f.Message), redactor.All(f.Path)
	}
	return data
}
