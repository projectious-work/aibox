package harnessstate

import (
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"runtime"
	"strings"
	"testing"
)

func specDir(t *testing.T) string {
	t.Helper()
	_, file, _, _ := runtime.Caller(0)
	return filepath.Join(filepath.Dir(file), "..", "..", "docs", "specs", "harness-state", "v2")
}

func decode(t *testing.T, data []byte) any {
	t.Helper()
	var value any
	if err := json.Unmarshal(data, &value); err != nil {
		t.Fatal(err)
	}
	return value
}

// TestPlanGoldens runs every fixtures/plan case through the projection.
func TestPlanGoldens(t *testing.T) {
	dir := filepath.Join(specDir(t), "fixtures", "plan")
	inputs, err := filepath.Glob(filepath.Join(dir, "*.devcontainer.json"))
	if err != nil || len(inputs) < 13 {
		t.Fatalf("plan fixtures: %v (%d)", err, len(inputs))
	}
	for _, input := range inputs {
		name := strings.TrimSuffix(filepath.Base(input), ".devcontainer.json")
		t.Run(name, func(t *testing.T) {
			declaration, err := os.ReadFile(input)
			if err != nil {
				t.Fatal(err)
			}
			expected, err := os.ReadFile(filepath.Join(dir, name+".expected.json"))
			if err != nil {
				t.Fatal(err)
			}
			state, err := FromDeclaration(declaration)
			if err != nil {
				t.Fatal(err)
			}
			actual, _ := json.Marshal(state)
			if !reflect.DeepEqual(decode(t, actual), decode(t, expected)) {
				t.Fatalf("projection differs\nactual:   %s\nexpected: %s", actual, expected)
			}
		})
	}
}

// TestCatalogMatchesInterfaces is the drift test of decision D1: the identity
// table equals interfaces.json harnesses.identities.
func TestCatalogMatchesInterfaces(t *testing.T) {
	data, err := os.ReadFile(filepath.Join(specDir(t), "interfaces.json"))
	if err != nil {
		t.Fatal(err)
	}
	var spec struct {
		Harnesses struct {
			Order      []string `json:"order"`
			Identities []struct {
				ID            string   `json:"id"`
				Kind          string   `json:"kind"`
				Feature       *string  `json:"feature"`
				PinnedVersion *string  `json:"pinnedVersion"`
				Binary        *string  `json:"binary"`
				BinaryPath    *string  `json:"binaryPath"`
				StateDirs     []string `json:"stateDirs"`
				MCPTarget     *string  `json:"mcpTarget"`
				HookTarget    *string  `json:"hookTarget"`
			} `json:"identities"`
			BinDir string `json:"binDir"`
		} `json:"harnesses"`
	}
	if err := json.Unmarshal(data, &spec); err != nil {
		t.Fatal(err)
	}
	if len(Catalog) != 12 || len(spec.Harnesses.Identities) != 12 || spec.Harnesses.BinDir != BinDir {
		t.Fatalf("catalog size or binDir differs")
	}
	str := func(p *string) string {
		if p == nil {
			return ""
		}
		return *p
	}
	for position, want := range spec.Harnesses.Identities {
		got := Catalog[position]
		if got.ID != want.ID || spec.Harnesses.Order[position] != want.ID || got.HostOnly != (want.Kind == "host_only") ||
			got.Feature != str(want.Feature) || got.Pin != str(want.PinnedVersion) || got.Binary != str(want.Binary) ||
			got.MCPTarget != str(want.MCPTarget) || got.HookTarget != str(want.HookTarget) ||
			!reflect.DeepEqual(got.StateDirs, want.StateDirs) {
			t.Errorf("identity %s differs from interfaces.json: %+v", want.ID, got)
		}
		if want.BinaryPath != nil && *want.BinaryPath != BinDir+"/"+got.Binary {
			t.Errorf("identity %s binaryPath differs", want.ID)
		}
	}
}

func TestPinsEqualToolCatalog(t *testing.T) {
	_, file, _, _ := runtime.Caller(0)
	data, err := os.ReadFile(filepath.Join(filepath.Dir(file), "..", "..", "docs", "specs", "tool-catalog", "v1", "catalog", "v1-05-features.json"))
	if err != nil {
		t.Fatal(err)
	}
	var catalog struct {
		Features []struct {
			ID      string `json:"id"`
			Options struct {
				Version struct {
					Enum    []string `json:"enum"`
					Default string   `json:"default"`
				} `json:"version"`
			} `json:"options"`
			Tools []struct {
				Commands []string `json:"commands"`
			} `json:"tools"`
		} `json:"features"`
	}
	if err := json.Unmarshal(data, &catalog); err != nil {
		t.Fatal(err)
	}
	byID := map[string]int{}
	for index, feature := range catalog.Features {
		byID[feature.ID] = index
	}
	for _, identity := range Catalog {
		if identity.HostOnly {
			continue
		}
		index, found := byID[identity.Feature]
		if identity.ID == "pi" {
			if found {
				t.Errorf("tool-catalog@v1 has an ai/pi row; the owned-Feature block must be retired (D18)")
			}
			continue
		}
		if !found {
			t.Errorf("tool-catalog@v1 has no %s", identity.Feature)
			continue
		}
		version := catalog.Features[index].Options.Version
		if version.Default != identity.Pin || len(version.Enum) != 1 || version.Enum[0] != identity.Pin {
			t.Errorf("%s: pin %s differs from tool-catalog@v1 %v", identity.ID, identity.Pin, version)
		}
		commands := catalog.Features[index].Tools[0].Commands
		if !reflect.DeepEqual(commands, []string{identity.Binary}) {
			t.Errorf("%s: commands %v lack %s", identity.ID, commands, identity.Binary)
		}
	}
}
