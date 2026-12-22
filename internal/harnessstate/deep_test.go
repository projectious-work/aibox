package harnessstate

import (
	"strings"
	"testing"
)

// F2: a definition of a million brackets (inside the 2 MiB bound) is rejected, not a stack overflow.
func TestParseDefinitionRejectsADeepDocument(t *testing.T) {
	if _, err := ParseDefinition([]byte(strings.Repeat("[", 1<<20))); err == nil {
		t.Fatal("a deep document parsed")
	}
}
