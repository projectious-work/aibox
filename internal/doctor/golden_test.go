package doctor

import (
	"encoding/json"
	"os"
	"path"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
	"time"
)

const fixtures = "../../docs/specs/doctor/v3/fixtures"

type caseFile struct {
	ID      string `json:"id"`
	Context string `json:"context"`
	Project string `json:"project"`
	Request struct {
		Offline *bool    `json:"offline"`
		Checks  []string `json:"checks"`
	} `json:"request"`
	Facts struct {
		InContainer       bool                                             `json:"inContainer"`
		Markers           map[string]*struct{ Compatible bool }            `json:"markers"`
		GenerationCurrent bool                                             `json:"generationCurrent"`
		Installed         []string                                         `json:"installedFeatures"`
		SelectedIDs       []string                                         `json:"selectedFeatureIds"`
		OwnContainer      *bool                                            `json:"ownContainer"`
		Cgroup            *struct{ MemoryMiB, OomKills, Processes *int64 } `json:"cgroup"`
		HarnessFindings   *[]string                                        `json:"harnessFindings"`
		Settings          struct {
			Effective []struct {
				Key, Layer, Source string
				Overridden         []struct{ Layer string }
			} `json:"effectiveConfig"`
			Failure *struct{ Reason, Layer, Key, Source string } `json:"failure"`
		} `json:"settings"`
		Registry        map[string]string `json:"registry"`
		RegistryChanged []string          `json:"registryChanged"`
		Operator        *struct {
			DevcontainerCLI   string `json:"devcontainerCli"`
			Engine, Endpoint  string
			Environments      json.RawMessage
			CreationRecord    *bool `json:"creationRecord"`
			Records           string
			Drift             bool
			Interrupted       []string
			CredentialSources []struct{ Path, State string } `json:"credentialSources"`
		} `json:"operator"`
	} `json:"facts"`
}

type caseFacts struct{ c caseFile }

func (f caseFacts) Now() time.Time { return time.Date(2026, 12, 13, 12, 0, 0, 0, time.UTC) }
func (f caseFacts) Settings() Settings {
	var s Settings
	for _, e := range f.c.Facts.Settings.Effective {
		x := Entry{Key: e.Key, Layer: e.Layer, Source: e.Source}
		for _, o := range e.Overridden {
			x.Overridden = append(x.Overridden, o.Layer)
		}
		s.Entries = append(s.Entries, x)
	}
	if fl := f.c.Facts.Settings.Failure; fl != nil {
		s.Failure = &Failure{fl.Reason, fl.Layer, fl.Key, fl.Source}
	}
	return s
}
func (f caseFacts) InContainer() bool { return f.c.Facts.InContainer }
func (f caseFacts) Marker(n string) MarkerState {
	m := f.c.Facts.Markers[n]
	switch {
	case m == nil:
		return MarkerAbsent
	case !m.Compatible:
		return MarkerIncompatible
	}
	return MarkerCompatible
}
func (f caseFacts) GenerationCurrent() bool { return f.c.Facts.GenerationCurrent }
func (f caseFacts) OwnContainer([]byte) bool {
	return f.c.Facts.OwnContainer == nil || *f.c.Facts.OwnContainer
}
func (f caseFacts) InstalledFeature(id string) bool {
	for _, i := range f.c.Facts.Installed {
		if i == id {
			return true
		}
	}
	return false
}
func (f caseFacts) Cgroup() (Cgroup, bool) {
	c := f.c.Facts.Cgroup
	if c == nil {
		return Cgroup{}, false
	}
	metric := func(v *int64) int64 {
		if v == nil {
			return Unread
		}
		return *v
	}
	return Cgroup{metric(c.MemoryMiB), metric(c.OomKills), metric(c.Processes)}, true
}
func (f caseFacts) HarnessCodes([]byte) (map[string]bool, bool) {
	if f.c.Facts.HarnessFindings == nil {
		return nil, false
	}
	m := map[string]bool{}
	for _, c := range *f.c.Facts.HarnessFindings {
		m[c] = true
	}
	return m, true
}
func (f caseFacts) Operator([]byte) OperatorFacts {
	o := f.c.Facts.Operator
	if o == nil {
		return OperatorFacts{DevcontainerCLI: "pinned", Engine: "up", Endpoint: "same", Environments: 1}
	}
	out := OperatorFacts{DevcontainerCLI: o.DevcontainerCLI, Engine: o.Engine, Endpoint: o.Endpoint, Environments: 1, Drift: o.Drift, Interrupted: o.Interrupted,
		NoCreationRecord: o.CreationRecord != nil && !*o.CreationRecord, RecordsUnreadable: o.Records == "unreadable"}
	switch string(o.Environments) {
	case "", "null":
	case `"unreadable"`:
		out.EnvironmentsUnreadable = true
	default:
		_ = json.Unmarshal(o.Environments, &out.Environments)
	}
	for _, c := range o.CredentialSources {
		out.Credentials = append(out.Credentials, Credential{c.Path, c.State})
	}
	return out
}
func (f caseFacts) RegistryStates(refs []string, _ map[string]string) map[string]string {
	out := map[string]string{}
	for _, r := range f.c.Facts.RegistryChanged {
		out[r] = "changed"
	}
	for r, s := range f.c.Facts.Registry {
		out[r] = s
	}
	return out
}

func TestCasesMatchTheGoldens(t *testing.T) {
	paths, _ := filepath.Glob(filepath.Join(fixtures, "cases", "c*.json"))
	if len(paths) != 40 {
		t.Fatalf("%d cases", len(paths))
	}
	for _, p := range paths {
		raw, _ := os.ReadFile(p)
		var c caseFile
		if err := json.Unmarshal(raw, &c); err != nil {
			t.Fatal(err)
		}
		t.Run(c.ID, func(t *testing.T) {
			root, _ := filepath.Abs(filepath.Join(fixtures, c.Project))
			root, _ = filepath.EvalSymlinks(root)
			offline := c.Request.Offline == nil || *c.Request.Offline
			req := Request{Context: c.Context, Checks: c.Request.Checks, Offline: offline}
			var want struct {
				Exit    int
				Outcome string
				Error   string
				Unknown []string
				Data    *Data
			}
			g, _ := os.ReadFile(strings.Replace(strings.Replace(p, "cases", "results", 1), ".json", ".golden.json", 1))
			if err := json.Unmarshal(g, &want); err != nil {
				t.Fatal(err)
			}
			if want.Error != "" {
				err := ValidateChecks(c.Context, c.Request.Checks)
				var sel *CheckSelectionError
				if !asSelection(err, &sel) || !reflect.DeepEqual(sel.Unknown, want.Unknown) {
					t.Fatalf("err %v, want unknown %v", err, want.Unknown)
				}
				return
			}
			res := Run(req, recordProject{NewOSProject(root), c.Facts.SelectedIDs}, caseFacts{c})
			if res.Exit != want.Exit {
				t.Errorf("exit %d, want %d", res.Exit, want.Exit)
			}
			if res.Data.Complete != want.Data.Complete || len(res.Data.Findings) != len(want.Data.Findings) {
				t.Errorf("complete %v/%v findings %d/%d", res.Data.Complete, want.Data.Complete, len(res.Data.Findings), len(want.Data.Findings))
			}
			for i := 0; i < len(res.Data.Findings) && i < len(want.Data.Findings); i++ {
				if res.Data.Findings[i] != want.Data.Findings[i] {
					t.Errorf("finding %d:\n got %+v\nwant %+v", i, res.Data.Findings[i], want.Data.Findings[i])
				}
			}
		})
	}
}

// recordProject stands for the files of the Features that hold lib/aibox-feature.sh: the case names them in
// selectedFeatureIds (DR-077), and the fixture projects hold only the manifests.
type recordProject struct {
	*OSProject
	ids []string
}

func (p recordProject) Stat(rel string) (Kind, error) {
	if dir, ok := strings.CutSuffix(rel, "/lib/aibox-feature.sh"); ok {
		for _, id := range p.ids {
			if id == "local/"+path.Base(dir) {
				return KindFile, nil
			}
		}
	}
	return p.OSProject.Stat(rel)
}

func asSelection(err error, target **CheckSelectionError) bool {
	s, ok := err.(*CheckSelectionError)
	if ok {
		*target = s
	}
	return ok
}
