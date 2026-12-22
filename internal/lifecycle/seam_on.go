//go:build trtest

package lifecycle

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
)

// afterInputsRead applies the replacements of AIBOX_TEST_TR_SWAP_AFTER_READ to
// the project (testSeams): a JSON array of {"path", "content"}, paths relative
// to the root. It exists in builds with the tag trtest only.
func afterInputsRead(root string, _ []string) {
	name := os.Getenv("AIBOX_TEST_TR_SWAP_AFTER_READ")
	if name == "" {
		return
	}
	data, err := os.ReadFile(name)
	if err != nil {
		return
	}
	var changes []struct{ Path, Content string }
	if json.Unmarshal(data, &changes) != nil {
		return
	}
	for _, change := range changes {
		if !filepath.IsLocal(change.Path) || strings.Contains(change.Path, "\x00") {
			continue
		}
		_ = os.WriteFile(filepath.Join(root, change.Path), []byte(change.Content), 0o644)
	}
}
