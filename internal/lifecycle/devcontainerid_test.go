package lifecycle

import (
	"encoding/json"
	"os"
	"testing"
)

func TestDevcontainerIDGolden(t *testing.T) {
	raw, err := os.ReadFile("../../docs/specs/environment-lifecycle/v2/fixtures/devcontainer-id/golden.json")
	if err != nil {
		t.Fatal(err)
	}
	var golden struct {
		Cases []struct {
			Root, ConfigPath, IDLabelsJSON, DevcontainerID, HomeVolume string
		} `json:"cases"`
	}
	if err := json.Unmarshal(raw, &golden); err != nil {
		t.Fatal(err)
	}
	if len(golden.Cases) == 0 {
		t.Fatal("no cases")
	}
	for _, c := range golden.Cases {
		t.Run(c.Root, func(t *testing.T) {
			if got := DevcontainerID(c.Root, c.ConfigPath); got != c.DevcontainerID {
				t.Fatalf("id %s, want %s", got, c.DevcontainerID)
			}
			if got := HomeVolumeName(c.Root, c.ConfigPath); got != c.HomeVolume {
				t.Fatalf("volume %s, want %s", got, c.HomeVolume)
			}
		})
	}
}
