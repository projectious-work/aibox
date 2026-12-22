package inspection

import (
	"strings"
	"testing"
)

// F2: inspect_workspace reads the same definition; a million brackets are rejected, not a stack overflow.
func TestFeatureRefsRejectADeepDocument(t *testing.T) {
	if _, err := featureRefs([]byte(strings.Repeat("[", 1<<20))); err == nil {
		t.Fatal("a deep document was read")
	}
}
