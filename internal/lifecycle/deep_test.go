package lifecycle

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// F2: a definition of a million brackets is refused, not a stack overflow.
func TestLoadDefinitionRefusesADeepDocument(t *testing.T) {
	root := t.TempDir()
	dir := filepath.Join(root, ".devcontainer")
	if err := os.MkdirAll(dir, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, "devcontainer.json"), []byte(strings.Repeat("[", 1<<20)), 0o644); err != nil {
		t.Fatal(err)
	}
	if _, err := LoadDefinition(root, nil); err == nil {
		t.Fatal("a deep document was loaded")
	}
}
