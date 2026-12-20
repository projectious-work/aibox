package schematest

import (
	"os"
	"strings"
	"testing"
)

func TestFrozenPathMapsTheFormerLocation(t *testing.T) {
	old := FrozenPath("spec/settings-and-logging/v1/interfaces.json") // standards-v3-paths: keep
	if !strings.HasSuffix(old, "/docs/specs/settings-and-logging/v1/interfaces.json") {
		t.Fatalf("not mapped: %s", old)
	}
	if _, err := os.Stat(old); err != nil {
		t.Fatal(err)
	}
	if FrozenPath("docs/specs/settings-and-logging/v1/interfaces.json") != old {
		t.Fatal("a path in the new location must resolve to the same file")
	}
}
