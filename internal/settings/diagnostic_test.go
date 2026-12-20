package settings

import "testing"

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
