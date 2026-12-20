package settings

import (
	"path/filepath"
	"testing"
)

// doctor@v3 DR-062 (DR-S9): a rejected layer is left out as a whole, except that a valid --format and --log-format of the
// invocation still decide the rendering, so that --format json always gives one JSON document (DR-050).
func TestRejectedInvocationLayerKeepsAValidFormat(t *testing.T) {
	w := newWorld(t)
	w.request.Flags = []Flag{{"--format", "json"}, {"--log-format", "jsonl"}, {"--log-file", "/outside/aibox.log"}, {"--log-level", "debug"}}
	diagnostic := w.diagnose()
	if diagnostic.Failure == nil || diagnostic.Fatal != nil {
		t.Fatalf("failure %v fatal %v", diagnostic.Failure, diagnostic.Fatal)
	}
	if got := diagnostic.Resolved.Text(OutputFormat); got != "json" {
		t.Errorf("output.format is %q, want json", got)
	}
	if got := diagnostic.Resolved.Text(LoggingFormat); got != "jsonl" {
		t.Errorf("logging.format is %q, want jsonl", got)
	}
	if got := diagnostic.Resolved.Get(LoggingLevel).Layer; got != BuiltIn {
		t.Errorf("logging.level comes from %v: the rejected layer is left out as a whole", got)
	}
}

func TestRejectedInvocationLayerDropsAnInvalidFormat(t *testing.T) {
	w := newWorld(t)
	w.request.Flags = []Flag{{"--format", "xml"}, {"--log-file", "/outside/aibox.log"}}
	diagnostic := w.diagnose()
	if got := diagnostic.Resolved.Get(OutputFormat).Layer; got != BuiltIn {
		t.Errorf("an invalid --format was kept (layer %v)", got)
	}
}

func (w *world) diagnose() Diagnostic {
	w.t.Helper()
	request := w.request
	for name, value := range w.env {
		request.Environ = append(request.Environ, name+"="+value)
	}
	return Load(w.fs, request).ResolveDiagnostic(ReadProject(w.project))
}

// m28 (settings.failureOrder): with two defective layers the diagnostic names the first in the order system, user,
// project, environment file, environment, invocation, not the last.
func TestFirstDefectInTheOrderOfTheLayersIsReported(t *testing.T) {
	w := newWorld(t)
	w.setSystem(`{"schemaVersion":"1","operatorPolicy":{}}`)        // unknown_key in the system file
	w.writeUser(`{"schemaVersion":"1","logging":{"verbose":true}}`) // unknown_key in the user file
	w.request.Flags = []Flag{{"--log-file", "/outside/aibox.log"}}  // a defect of the invocation
	diagnostic := w.diagnose()
	if diagnostic.Failure == nil || diagnostic.Failure.Layer != System || diagnostic.Failure.Reason != UnknownKey {
		t.Fatalf("%+v", diagnostic.Failure)
	}
	if diagnostic.Fatal != nil {
		t.Fatalf("a defect inside a file is not a defect of the selection: %+v", diagnostic.Fatal)
	}
	w = newWorld(t)
	w.writeUser(`{"schemaVersion":"1","logging":{"verbose":true}}`)
	w.request.Flags = []Flag{{"--log-file", "/outside/aibox.log"}}
	if diagnostic = w.diagnose(); diagnostic.Failure == nil || diagnostic.Failure.Layer != User {
		t.Fatalf("%+v", diagnostic.Failure)
	}
}

// m29: a --settings-file or --env-file that does not select a readable regular file fails the command; the other
// defects are findings.
func TestDefectOfTheSelectionOfAFileIsFatal(t *testing.T) {
	w := newWorld(t)
	w.request.SettingsFile, w.request.SettingsFileGiven = "missing.json", true
	diagnostic := w.diagnose()
	if diagnostic.Fatal == nil || diagnostic.Fatal.Reason != MissingSelectedFile || diagnostic.Resolved != nil {
		t.Fatalf("%+v", diagnostic)
	}
	w = newWorld(t)
	w.request.EnvFiles = []string{"missing.env"}
	if diagnostic = w.diagnose(); diagnostic.Fatal == nil || diagnostic.Fatal.Reason != MissingSelectedFile {
		t.Fatalf("%+v", diagnostic)
	}
	w = newWorld(t)
	w.request.EnvFiles = []string{"."}
	if diagnostic = w.diagnose(); diagnostic.Fatal == nil || diagnostic.Fatal.Reason != NotRegularFile {
		t.Fatalf("%+v", diagnostic)
	}
}

// m30: a rejected layer is left out as a whole, for a file layer and for an environment file alike: the keys that it holds
// before the defect keep their built-in value (an environment file keeps the assignments that it made before the defect).
func TestRejectedLayerIsLeftOutForEveryLayerKind(t *testing.T) {
	w := newWorld(t)
	w.writeUser(`{"schemaVersion":"1","output":{"color":"always"},"logging":{"verbose":true}}`)
	diagnostic := w.diagnose()
	if diagnostic.Failure == nil || diagnostic.Resolved == nil {
		t.Fatalf("%+v", diagnostic)
	}
	if got := diagnostic.Resolved.Get(OutputColor).Layer; got != BuiltIn {
		t.Errorf("output.color of a rejected user file comes from %v", got)
	}
	w = newWorld(t)
	w.write(filepath.Join(w.work, "a.env"), "AIBOX_OUTPUT__COLOR=always\nAIBOX_NOPE=1\n")
	w.request.EnvFiles = []string{"a.env"}
	diagnostic = w.diagnose()
	if diagnostic.Failure == nil || diagnostic.Failure.Layer != EnvFile || diagnostic.Resolved == nil {
		t.Fatalf("%+v", diagnostic)
	}
	if got := diagnostic.Resolved.Get(OutputColor).Layer; got != BuiltIn {
		t.Errorf("output.color of a rejected environment file comes from %v", got)
	}
}
