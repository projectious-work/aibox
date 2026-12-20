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
)

// Facts implements doctor.Facts from the container files and injected probes.
type Facts struct {
	// Root stands in for "/" in the absolute probe paths ("" means "/").
	Root string
	// Clock is the clock of observedAt.
	Clock func() time.Time
	// SettingsValue is the effective configuration of the request.
	SettingsValue doctor.Settings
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

// InContainer is true where /.dockerenv or /run/.containerenv exists.
func (f *Facts) InContainer() bool {
	if f.inContainer == nil {
		found := false
		for _, p := range []string{f.path(".dockerenv"), f.path("run/.containerenv")} {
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

// Cgroup reads memory.current, memory.events and pids.current.
func (f *Facts) Cgroup() (doctor.Cgroup, bool) {
	dir := f.path("sys/fs/cgroup")
	mem, ok1 := readInt(filepath.Join(dir, "memory.current"))
	procs, ok2 := readInt(filepath.Join(dir, "pids.current"))
	events, ok3 := readSmall(filepath.Join(dir, "memory.events"))
	if !ok1 || !ok2 || !ok3 {
		return doctor.Cgroup{}, false
	}
	var oom int64
	scanner := bufio.NewScanner(strings.NewReader(string(events)))
	for scanner.Scan() {
		if fields := strings.Fields(scanner.Text()); len(fields) == 2 && fields[0] == "oom_kill" {
			oom, _ = strconv.ParseInt(fields[1], 10, 64)
		}
	}
	return doctor.Cgroup{MemoryMiB: mem / (1 << 20), OOMKills: oom, Processes: procs}, true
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
