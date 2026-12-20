package doctorfacts

import (
	"strings"
	"testing"
)

// F2: the credential sources of a definition of a million brackets are none, not a stack overflow.
func TestCredentialsOfADeepDocument(t *testing.T) {
	if got := Credentials([]byte(strings.Repeat("[", 1<<20)), t.TempDir()); len(got) != 0 {
		t.Fatalf("%v", got)
	}
}
