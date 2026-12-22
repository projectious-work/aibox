package settings

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// F2: a project definition of a million brackets gives no project layer, not a stack overflow.
func TestReadProjectOfADeepDocument(t *testing.T) {
	root := t.TempDir()
	path := filepath.Join(root, filepath.FromSlash(projectDeclarationPath))
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(strings.Repeat("[", 1<<20)), 0o644); err != nil {
		t.Fatal(err)
	}
	if ReadProject(root) != nil {
		t.Fatal("a deep document gave a layer")
	}
}
