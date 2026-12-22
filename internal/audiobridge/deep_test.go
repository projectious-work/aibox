package audiobridge

import (
	"strings"
	"testing"
)

// F2: a definition of a million brackets is rejected, not a stack overflow.
func TestParseRejectsADeepDocument(t *testing.T) {
	if _, err := Parse([]byte(strings.Repeat("[", 1<<20))); err == nil {
		t.Fatal("a deep document parsed")
	}
}
