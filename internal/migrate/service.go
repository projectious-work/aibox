package migrate

import (
	"context"
	"errors"
	"io"
	"os"
	"path/filepath"
	"strings"
	"syscall"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/operation"
	"github.com/projectious-work/aibox/internal/project"
)

// Service holds the ports of the three operations (one use case each, MG-004): the CLI and the MCP adapter call it and
// implement no migration step themselves.
type Service struct {
	// StateRoot is ${XDG_STATE_HOME:-$HOME/.local/state}; the migrations live in <StateRoot>/aibox/migrations/<planId>.
	StateRoot string
	// Clock gives the instant of observations and journal records; nil is the system clock.
	Clock func() time.Time
	// Facts overlays the test seams of a build with the tag mgtest; nil in a product build.
	Facts *Facts
	// Seams are the test inputs of the durable effects (MG-141); zero in a product build.
	Seams Seams
	// Endpoint answers the read-only identity query of the container engine that the environment lock needs (MG-082); nil
	// or an error ends apply and rollback with dependency_missing before any effect.
	Endpoint func(ctx context.Context) (string, error)
	// LockDir is the directory of the environment locks; LockWait how long to wait for one (0: one attempt).
	LockDir  string
	LockWait time.Duration
	// Store keeps the operation records (MG-113); nil means that none is written.
	Store *operation.OperationRecordStore
	// Progress, where set, is called for the record saves of progress.mapping (OI-148).
	Progress func(step string)
}

// PreviewRequest is the closed request of `migrate_preview` (MG-029): the migration is in place.
type PreviewRequest struct {
	Meta            Meta
	ProjectRoot     string
	SourceRoot      string
	DestinationRoot string
	// DecisionsPath is the process option `--decisions` / `--migration-decisions`.
	DecisionsPath string
}

const decisionsLimit = 64 << 10

func invalidInput(s *Service, meta Meta, op contract.Operation, msg string) contract.Result {
	return s.envelope(meta, op, contract.Failed, nil, envelopeOpts{err: errorOf("invalid_input", "invalid_input", msg, "edit_configuration", false)})
}

func (s *Service) openSource(root string) (SourceFS, error) {
	fsys, err := OpenSource(root)
	if err != nil {
		return nil, err
	}
	if s.Facts != nil {
		return WithFacts(fsys, *s.Facts), nil
	}
	return fsys, nil
}

// readDecisions reads the decisions file (MG-065): outside the project root, at most 64 KiB, a regular file that is not a link.
func readDecisions(path, root string) (*string, string) {
	if path == "" {
		return nil, ""
	}
	if !filepath.IsAbs(path) {
		return nil, "path is not absolute"
	}
	resolved := path
	if r, err := filepath.EvalSymlinks(filepath.Dir(path)); err == nil {
		resolved = filepath.Join(r, filepath.Base(path))
	}
	if resolved == root || strings.HasPrefix(resolved, root+string(filepath.Separator)) {
		return nil, "file lies inside the project"
	}
	fd, err := syscall.Open(path, syscall.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK|syscall.O_CLOEXEC, 0)
	if err != nil {
		return nil, "file not readable"
	}
	f := os.NewFile(uintptr(fd), path)
	defer f.Close()
	fi, err := f.Stat()
	if err != nil || !fi.Mode().IsRegular() {
		return nil, "not a regular file"
	}
	b, err := io.ReadAll(io.LimitReader(f, decisionsLimit+1))
	if err != nil || len(b) > decisionsLimit {
		return nil, "file larger than 64 KiB"
	}
	s := string(b)
	return &s, ""
}

// canonicalProject resolves the project root and the in-place check of MG-029.
func canonicalProject(meta Meta, svc *Service, op contract.Operation, root, source, dest string) (string, *contract.Result) {
	canon, err := project.CanonicalRoot(root)
	if err != nil {
		r := invalidInput(svc, meta, op, "The project root is not an existing directory.")
		return "", &r
	}
	for _, other := range []string{source, dest} {
		if other == "" {
			continue
		}
		oc, err := project.CanonicalRoot(other)
		if err != nil || oc != canon {
			r := invalidInput(svc, meta, op, "The migration is in place: sourceRoot and destinationRoot must equal projectRoot.")
			return "", &r
		}
	}
	return canon, nil
}

// computePlan reads the project and the decisions and returns the plan for the root.
func (s *Service) computePlan(root, decisionsPath string) (*Plan, *PlanError, error) {
	fsys, err := s.openSource(root)
	if err != nil {
		return nil, nil, err
	}
	raw, problem := readDecisions(decisionsPath, root)
	pl, perr := ComputePlan(PlanInput{FS: fsys, DisplayRoot: root, Decisions: raw, DecisionsProblem: problem,
		OtherOpen: func(id string) bool { return len(OtherOpen(s.StateRoot, id, root)) > 0 }})
	return pl, perr, nil
}

// Preview is `migrate_preview` (MG-003): it writes no byte, writes no operation record and starts no process.
func (s *Service) Preview(ctx context.Context, req PreviewRequest) contract.Result {
	if err := ctx.Err(); err != nil {
		return s.interrupted(req.Meta, contract.MigratePreview, err)
	}
	root, bad := canonicalProject(req.Meta, s, contract.MigratePreview, req.ProjectRoot, req.SourceRoot, req.DestinationRoot)
	if bad != nil {
		return *bad
	}
	pl, perr, err := s.computePlan(root, req.DecisionsPath)
	if err != nil {
		return invalidInput(s, req.Meta, contract.MigratePreview, "The project root cannot be read.")
	}
	js := jNone
	if pl != nil {
		js = JournalState(s.StateRoot, pl.PlanID)
	}
	return s.previewResult(req.Meta, pl, perr, js)
}

func (s *Service) interrupted(meta Meta, op contract.Operation, cause error) contract.Result {
	if errors.Is(cause, context.DeadlineExceeded) {
		r := s.envelope(meta, op, contract.TimedOut, nil, envelopeOpts{err: errorOf("operation_timeout", "timeout", "The operation exceeded its time limit.", "inspect_operation", true)})
		return r
	}
	return s.envelope(meta, op, contract.Cancelled, nil, envelopeOpts{err: errorOf("operation_cancelled", "interrupted", "The operation was interrupted.", "inspect_operation", false)})
}
