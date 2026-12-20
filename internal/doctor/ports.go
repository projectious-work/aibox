package doctor

import (
	"errors"
	"time"
)

// Errors of the project reader port.
var (
	ErrNotExist   = errors.New("does not exist")
	ErrEscape     = errors.New("leaves the project")
	ErrNotRegular = errors.New("is not a regular file")
	ErrTooLarge   = errors.New("is larger than the bound")
	ErrBudget     = errors.New("more files than the bound")
)

// Kind is the type of a project path.
type Kind int

// Kinds of a project path.
const (
	KindNone Kind = iota
	KindFile
	KindDir
	KindOther
)

// Project is the port to the files of the (untrusted) project. Paths are
// project-relative and slash-separated; links are followed only while the
// target stays inside the project; reads are of regular files, bounded.
type Project interface {
	// Read returns the content of a regular file.
	Read(rel string) ([]byte, error)
	// Stat follows links inside the project; ErrEscape where the target is outside.
	Stat(rel string) (Kind, error)
	// Lexists reports whether the name exists, without following a link.
	Lexists(rel string) bool
}

// Entry is one effective-configuration entry that doctor needs.
type Entry struct {
	Key, Layer, Source string
	// Overridden lists the shadowed layers from highest to lowest precedence.
	Overridden []string
}

// Failure is the first defect of the resolution of the settings.
type Failure struct{ Reason, Layer, Key, Source string }

// Settings is the effective configuration of the request.
type Settings struct {
	Entries []Entry
	Failure *Failure
}

// MarkerState is the state of a Feature marker.
type MarkerState int

// Marker states.
const (
	MarkerAbsent MarkerState = iota
	MarkerCompatible
	MarkerIncompatible
)

// Cgroup holds the readings of the cgroup of the container.
type Cgroup struct{ MemoryMiB, OOMKills, Processes int64 }

// Credential is the observed state of a host credential source.
type Credential struct {
	Path  string
	State string // present, present_fifo, missing, unreadable, unknown
}

// OperatorFacts are the probes of the operator context.
type OperatorFacts struct {
	DevcontainerCLI string // pinned, missing, other
	Engine          string // up, down
	Endpoint        string // same, changed
	Environments    int
	Drift           bool
	Interrupted     []string
	Credentials     []Credential
}

// Facts is the port to everything that is not a project file.
type Facts interface {
	Now() time.Time
	Settings() Settings
	InContainer() bool
	Marker(feature string) MarkerState
	GenerationCurrent() bool
	InstalledFeature(id string) bool
	Cgroup() (Cgroup, bool)
	// HarnessCodes returns the codes of the harness findings of the definition
	// and whether they are available (they are not on a host shell).
	HarnessCodes(definition []byte) (map[string]bool, bool)
	// Operator probes the engine and the credential sources; called at most
	// once per run and only in the context operator.
	Operator(definition []byte) OperatorFacts
	// RegistryStates compares the registry digest of each reference with the
	// lock file (operator context, online only): same, changed, unreachable
	// or auth_required.
	RegistryStates(refs []string, lock map[string]string) map[string]string
}

// Request is one doctor request.
type Request struct {
	Context string
	Checks  []string
	Offline bool
	// Config is the project-relative definition path; empty selects the default.
	Config string
}

// Result is the product of Run.
type Result struct {
	Data Data
	Exit int
}
