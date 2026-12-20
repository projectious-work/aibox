package main

import (
	"os"
	"path/filepath"
	"testing"
)

// TestLintAppliesToTheProductManifestAndToAStoreWithAProfile: GD-021 keeps the lint in the generator for the manifest of the product; the
// fixture store of operator-interface@v4 J-OI-04 (named with --source, no profile in its root) is generated without it.
func TestLintAppliesToTheProductManifestAndToAStoreWithAProfile(t *testing.T) {
	empty := t.TempDir()
	if !lintApplies(false, empty) {
		t.Fatal("the default manifest must be linted even where the profile is missing, so that the generator fails")
	}
	if lintApplies(true, empty) {
		t.Fatal("a foreign manifest without a profile in its root must not be linted")
	}
	with := t.TempDir()
	if err := os.MkdirAll(filepath.Join(with, "docs-site"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(with, "docs-site", "guide-lint.json"), []byte("{}"), 0o644); err != nil {
		t.Fatal(err)
	}
	if !lintApplies(true, with) {
		t.Fatal("a manifest with a profile in its root is linted")
	}
}
