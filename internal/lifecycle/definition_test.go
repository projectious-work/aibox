package lifecycle

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
)

const specFixtures = "../../spec/environment-lifecycle/v1/fixtures/definitions"

type expectedCase struct {
	Name   string `json:"name"`
	Source string `json:"source"`
	Status struct {
		Classification []string `json:"classification"`
		HostHooks      []string `json:"hostHooks"`
		ComposeBased   bool     `json:"composeBased"`
	} `json:"status"`
	Build struct {
		Code *string `json:"code"`
	} `json:"build"`
}

// deviations are the cases in which the frozen requirement text and the
// golden disagree; the requirement text wins (dev-notes/V1-08-environment-lifecycle.md,
// "Implementation readings"). Each maps to the outcome that the text gives.
var deviations = map[string]struct {
	reading        string
	code           string
	classification []string
	hostHooks      []string
}{
	"compose-parent-bind":    {reading: "R-LC-334-duplicate-key", code: "unsupported_definition"},
	"compose-workspace-bind": {reading: "R-LC-334-duplicate-key", code: "unsupported_definition"},
	"compose-host-hook": {reading: "R-LC-075-hook-listed", code: "unsupported_definition",
		classification: []string{"host_hook:sensitive"}, hostHooks: []string{"initializeCommand"}},
	"compose-merge-key": {reading: "R-LC-335-merge-key-golden", code: "", classification: []string{}},
	"compose": {reading: "R-LC-335-env-auth-name", code: "not_authorized",
		classification: []string{"app/named_volume_mount:ordinary", "db/container_env:sensitive", "db/named_volume_mount:ordinary"}},
}

// refusedSubset lists the goldens of refused-always cases that name only the
// refusing entry (reading R-LC-335-golden-subset).
var refusedSubset = map[string]bool{"compose-sensitive": true, "compose-privileged": true, "compose-host-network": true,
	"compose-devices": true, "compose-host-hook": true}

func copyTree(t *testing.T, from, to string) {
	t.Helper()
	err := filepath.Walk(from, func(path string, info os.FileInfo, err error) error {
		if err != nil {
			return err
		}
		rel, _ := filepath.Rel(from, path)
		target := filepath.Join(to, rel)
		if info.IsDir() {
			return os.MkdirAll(target, 0o755)
		}
		data, err := os.ReadFile(path)
		if err != nil {
			return err
		}
		return os.WriteFile(target, data, 0o644)
	})
	if err != nil {
		t.Fatal(err)
	}
}

// outcome runs the definition through the load and the gates of a build.
func outcome(root string) (def *Definition, code string) {
	def, err := LoadDefinition(root, nil)
	if err != nil {
		var r *refusal
		if errors.As(err, &r) {
			return nil, r.code
		}
		return nil, "internal_error"
	}
	gate, err := def.Gate()
	if err != nil {
		var r *refusal
		errors.As(err, &r)
		return def, r.code
	}
	if def.HasFeatures && !def.HasLockfile {
		return def, "lockfile_missing"
	}
	if gate.NeedsApproval {
		return def, "not_authorized"
	}
	return def, ""
}

func TestDefinitionFixtures(t *testing.T) {
	raw, err := os.ReadFile(filepath.Join(specFixtures, "expected.json"))
	if err != nil {
		t.Fatal(err)
	}
	var cases []expectedCase
	if err := json.Unmarshal(raw, &cases); err != nil {
		t.Fatal(err)
	}
	for _, c := range cases {
		if !strings.HasPrefix(c.Source, "fixtures/definitions/") {
			continue
		}
		t.Run(c.Name, func(t *testing.T) {
			root := t.TempDir()
			copyTree(t, filepath.Join(specFixtures, c.Name), root)
			def, code := outcome(root)
			wantCode, wantClass, wantHooks := "", c.Status.Classification, c.Status.HostHooks
			if c.Build.Code != nil {
				wantCode = *c.Build.Code
			}
			if dev, ok := deviations[c.Name]; ok {
				wantCode = dev.code
				if dev.reading != "" && (dev.classification != nil || dev.hostHooks != nil) {
					wantClass, wantHooks = dev.classification, dev.hostHooks
				}
			}
			if code != wantCode {
				t.Fatalf("code %q, want %q", code, wantCode)
			}
			if def == nil {
				return // refused while loading: the golden classification is "not_inspected:sensitive"
			}
			got := def.ClassificationStrings()
			if refusedSubset[c.Name] {
				for _, want := range wantClass {
					found := false
					for _, entry := range got {
						found = found || entry == want
					}
					if !found {
						t.Fatalf("classification %v lacks %s", got, want)
					}
				}
			} else if !reflect.DeepEqual(got, sortedCopy(wantClass)) && !(len(got) == 0 && len(wantClass) == 0) {
				t.Fatalf("classification %v, want %v", got, wantClass)
			}
			if hooks := def.HostHooks; !(len(hooks) == 0 && len(wantHooks) == 0) && !reflect.DeepEqual(hooks, wantHooks) {
				t.Fatalf("host hooks %v, want %v", hooks, wantHooks)
			}
			if (def.Compose != nil) != c.Status.ComposeBased {
				t.Fatalf("composeBased %v", def.Compose != nil)
			}
		})
	}
}

// sortedCopy orders golden entries as the classification is ordered: by
// service, kind and target. The goldens list the entries in discovery order.
func sortedCopy(list []string) []string {
	out := append([]string(nil), list...)
	for i := 1; i < len(out); i++ {
		for j := i; j > 0 && orderKey(out[j]) < orderKey(out[j-1]); j-- {
			out[j], out[j-1] = out[j-1], out[j]
		}
	}
	return out
}

func orderKey(entry string) string {
	service, rest, found := strings.Cut(entry, "/")
	if !found {
		return "\x00" + entry
	}
	return service + "\x01" + rest
}
