// Package doctorfacts holds the adapters of the ports of the doctor core: the
// files of the workspace container, the harness state, the credential sources
// of the host and the anonymous registry client. It reads only; it writes,
// starts and connects to nothing except the one registry request of
// feature.lock-current.
package doctorfacts

import (
	"bufio"
	"encoding/json"
	"io"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/doctor"
	"github.com/projectious-work/aibox/internal/doctor/seam"
	"github.com/projectious-work/aibox/internal/harnessstate"
	"github.com/projectious-work/aibox/internal/jsonc"
)

// Facts implements doctor.Facts from the container files and injected probes.
type Facts struct {
	// Root stands in for "/" in the absolute probe paths ("" means "/").
	Root string
	// Clock is the clock of observedAt.
	Clock func() time.Time
	// SettingsValue is the effective configuration of the request.
	SettingsValue doctor.Settings
	// ProjectRoot is the canonical root of the project of the request.
	ProjectRoot string
	// Home and ConfigHome are $HOME and $XDG_CONFIG_HOME of the process.
	Home, ConfigHome string
	// OperatorFn probes the engine (operator context); nil gives the facts of a healthy host.
	OperatorFn func(definition []byte) doctor.OperatorFacts
	// RegistryFn reads the registry (operator context, online); nil gives unreachable.
	RegistryFn func(refs []string, lock map[string]string) map[string]string

	inContainer *bool
}

var _ doctor.Facts = (*Facts)(nil)

func (f *Facts) path(parts ...string) string {
	return filepath.Join(append([]string{f.Root, "/"}, parts...)...)
}

// Now implements doctor.Facts.
func (f *Facts) Now() time.Time {
	if f.Clock != nil {
		return f.Clock()
	}
	return time.Now()
}

// Settings implements doctor.Facts.
func (f *Facts) Settings() doctor.Settings { return f.SettingsValue }

// InContainer is true if and only if <root>/.dockerenv exists (doctor@v3 testSeams).
func (f *Facts) InContainer() bool {
	if f.inContainer == nil {
		found := false
		for _, p := range []string{f.path(".dockerenv")} {
			if _, err := os.Lstat(p); err == nil {
				found = true
			}
		}
		f.inContainer = &found
	}
	return *f.inContainer
}

// Marker reads /usr/local/share/aibox/<feature>/feature.json (terminal-workspace TW-194).
func (f *Facts) Marker(feature string) doctor.MarkerState {
	data, ok := readSmall(f.path("usr/local/share/aibox", feature, "feature.json"))
	if !ok {
		return doctor.MarkerAbsent
	}
	var m struct {
		FeatureVersion string `json:"featureVersion"`
	}
	if json.Unmarshal(data, &m) != nil || m.FeatureVersion == "" {
		return doctor.MarkerAbsent
	}
	if strings.SplitN(m.FeatureVersion, ".", 2)[0] != "1" {
		return doctor.MarkerIncompatible
	}
	return doctor.MarkerCompatible
}

// GenerationCurrent is true where generated/current of the user config selects a generation with a manifest.
func (f *Facts) GenerationCurrent() bool {
	base := f.ConfigHome
	if base == "" {
		base = filepath.Join(f.Home, ".config")
	}
	current := filepath.Join(base, "aibox", "generated", "current")
	real, err := filepath.EvalSymlinks(current)
	if err != nil {
		return false
	}
	info, err := os.Stat(filepath.Join(real, "manifest.json"))
	return err == nil && info.Mode().IsRegular()
}

// InstalledFeature looks for /var/lib/aibox-features/<id>.
func (f *Facts) InstalledFeature(id string) bool {
	if strings.Contains(id, "..") {
		return false
	}
	_, err := os.Lstat(f.path("var/lib/aibox-features", id))
	return err == nil
}

// OwnContainer is true where the canonical project root is the workspace folder of this container
// (doctor@v3 readOnly.probes.local.ownContainer): the member workspaceFolder of the definition if it
// is an absolute path, otherwise /workspaces/<basename of the project root>, below the probe root.
func (f *Facts) OwnContainer(definition []byte) bool {
	if f.ProjectRoot == "" {
		return false
	}
	folder := "/workspaces/" + filepath.Base(f.ProjectRoot)
	var doc struct {
		WorkspaceFolder string `json:"workspaceFolder"`
	}
	if jsonc.Unmarshal(definition, &doc) == nil && filepath.IsAbs(doc.WorkspaceFolder) {
		folder = filepath.Clean(doc.WorkspaceFolder)
	}
	real, err := filepath.EvalSymlinks(f.path(folder))
	return err == nil && real == f.ProjectRoot
}

// Cgroup reads memory.current, memory.events and pids.current. A metric that
// cannot be read, a missing file or a missing oom_kill line, is doctor.Unread
// and never 0 (DR-077).
func (f *Facts) Cgroup() (doctor.Cgroup, bool) {
	dir := f.path("sys/fs/cgroup")
	cg := doctor.Cgroup{MemoryMiB: doctor.Unread, OOMKills: doctor.Unread, Processes: doctor.Unread}
	if mem, ok := readInt(filepath.Join(dir, "memory.current")); ok {
		cg.MemoryMiB = mem / (1 << 20)
	}
	if procs, ok := readInt(filepath.Join(dir, "pids.current")); ok {
		cg.Processes = procs
	}
	if events, ok := readSmall(filepath.Join(dir, "memory.events")); ok {
		scanner := bufio.NewScanner(strings.NewReader(string(events)))
		for scanner.Scan() {
			if fields := strings.Fields(scanner.Text()); len(fields) == 2 && fields[0] == "oom_kill" {
				if n, err := strconv.ParseInt(fields[1], 10, 64); err == nil && n >= 0 {
					cg.OOMKills = n
				}
			}
		}
	}
	return cg, true
}

// HarnessCodes mirrors data.harnessState.findings of the inspection of the same definition,
// with the probe findings inside a container. It is unavailable on a host shell.
func (f *Facts) HarnessCodes(definition []byte) (map[string]bool, bool) {
	if !f.InContainer() || definition == nil {
		return nil, false
	}
	state, err := harnessstate.FromDeclaration(definition)
	if err != nil || state == nil {
		return nil, false
	}
	state = harnessstate.Probe(state, harnessstate.ProbeConfig{BinDir: filepath.Join(f.Root, harnessstate.BinDir), Home: f.Home})
	return CodesOf(state), true
}

// CodesOf lists the codes of the findings of a harness state.
func CodesOf(state *contract.HarnessState) map[string]bool {
	codes := map[string]bool{}
	for _, finding := range state.Findings {
		codes[finding.Code] = true
	}
	return codes
}

// Operator implements doctor.Facts.
func (f *Facts) Operator(definition []byte) doctor.OperatorFacts {
	if f.OperatorFn == nil {
		return doctor.OperatorFacts{DevcontainerCLI: "pinned", Engine: "up", Endpoint: "same", Environments: 1}
	}
	return f.OperatorFn(definition)
}

// RegistryStates implements doctor.Facts.
func (f *Facts) RegistryStates(refs []string, lock map[string]string) map[string]string {
	if f.RegistryFn == nil {
		out := map[string]string{}
		for _, r := range refs {
			out[r] = "unreachable"
		}
		return out
	}
	return f.RegistryFn(refs, lock)
}

func readSmall(path string) ([]byte, bool) {
	info, err := os.Lstat(path)
	if err != nil || !info.Mode().IsRegular() || info.Size() > 1<<20 {
		return nil, false
	}
	file, err := os.OpenFile(path, os.O_RDONLY|0x800 /* O_NONBLOCK */, 0)
	if err != nil {
		return nil, false
	}
	defer file.Close()
	data, err := io.ReadAll(io.LimitReader(file, 1<<20))
	return data, err == nil
}

func readInt(path string) (int64, bool) {
	data, ok := readSmall(path)
	if !ok {
		return 0, false
	}
	n, err := strconv.ParseInt(strings.TrimSpace(string(data)), 10, 64)
	return n, err == nil
}

// ForProcess is the facts adapter of this process: the real container files
// (or the root of the drtest seam), the clock of the seam and the user
// directories of the environment.
func ForProcess(s doctor.Settings) *Facts {
	return &Facts{Root: seam.Root(), Clock: seam.Now, SettingsValue: s, Home: os.Getenv("HOME"), ConfigHome: os.Getenv("XDG_CONFIG_HOME")}
}
