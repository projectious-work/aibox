package lifecycle

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// Review minor 2: only a link is reported as one; a word that can name no file
// names none.
func TestAWordThatCanNameNoFileIsNoLink(t *testing.T) {
	root := t.TempDir()
	if err := os.WriteFile(filepath.Join(root, "plain"), nil, 0o644); err != nil {
		t.Fatal(err)
	}
	files, refusal := hookFiles(root, root, root, "true "+strings.Repeat("a", 4000)+" plain/below ./plain")
	if refusal != nil || len(files) != 1 {
		t.Fatal(files, refusal)
	}
	if refusal := checkBelowRoot(root, root, filepath.Join(root, "plain", "below")); refusal == nil || strings.Contains(refusal.Error(), "symbolic") {
		t.Fatal(refusal)
	}
}
