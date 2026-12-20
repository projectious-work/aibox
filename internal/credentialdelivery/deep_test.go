package credentialdelivery

import (
	"strings"
	"testing"
)

// F2: a definition of a million brackets is rejected, not a stack overflow.
func TestClassifyRejectsADeepDocument(t *testing.T) {
	if _, _, err := Classify([]byte(strings.Repeat("[", 1<<20)), func(s string) string { return s }); err == nil {
		t.Fatal("a deep document was classified")
	}
}
