package lifecycle

import (
	"slices"
	"testing"
)

// TestProgressMapping: only the record saves validated, authorized and
// inspected, and the write-ahead of one effect, become progress messages
// (progress.mapping); every other step and status stays silent.
func TestProgressMapping(t *testing.T) {
	var got []string
	f := &flow{s: &Service{cfg: Config{Progress: func(m string) { got = append(got, m) }}}}
	f.s.cfg.Events = nil
	o := f.observer()
	for _, step := range []struct{ state, step string }{
		{"validated", StepValidated}, {"authorized", StepRevalidated}, {"authorized", StepAuthorized},
		{"executing", StepInspected}, {"inspected", StepInspected}, {"validated", StepInspected},
	} {
		func() {
			defer func() { _ = recover() }() // events are not configured in this unit test
			o.Saved(step.state, step.step)
		}()
	}
	func() {
		defer func() { _ = recover() }()
		o.Effect("c1", "stop", "unknown")
	}()
	func() {
		defer func() { _ = recover() }()
		o.Effect("c1", "stop", "succeeded")
	}()
	want := []string{StepValidated, StepAuthorized, StepInspected, "executing"}
	if !slices.Equal(got, want) {
		t.Fatalf("progress %v, want %v", got, want)
	}
}
