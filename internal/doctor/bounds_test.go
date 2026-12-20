package doctor

import (
	"testing"
	"time"
)

// bigProject holds a definition that the reader refuses as larger than the bound.
type bigProject struct{ err error }

func (p bigProject) Read(string) ([]byte, error) { return nil, p.err }
func (bigProject) Stat(string) (Kind, error)     { return KindNone, ErrNotExist }
func (bigProject) Lexists(string) bool           { return false }

type boundFacts struct{ caseFacts }

func (boundFacts) Now() time.Time { return time.Date(2026, 12, 13, 12, 0, 0, 0, time.UTC) }

// TestDefinitionAboveTheBoundIsUnavailableProbeFailed: doctor@v2 DR-053 reports a check that hit a file bound as unavailable probe_failed.
func TestDefinitionAboveTheBoundIsUnavailableProbeFailed(t *testing.T) {
	for _, bound := range []error{ErrTooLarge, ErrBudget} {
		result := Run(Request{Context: ContextLocal, Offline: true}, bigProject{err: bound}, boundFacts{})
		var found []Finding
		for _, f := range result.Data.Findings {
			if f.Code == "project.definition" {
				found = append(found, f)
			}
		}
		if len(found) != 1 || found[0].Status != Unavailable || found[0].Message[:14] != "[probe_failed]" {
			t.Fatalf("%v: project.definition = %+v, want one unavailable probe_failed finding", bound, found)
		}
		if result.Data.Complete {
			t.Fatalf("%v: the result must be incomplete", bound)
		}
	}
}
