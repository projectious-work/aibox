package refresh

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/harnessstate"
	"github.com/projectious-work/aibox/internal/project"
	"github.com/projectious-work/aibox/internal/settings"
	"github.com/projectious-work/aibox/internal/terminal/localstore"
	"github.com/projectious-work/aibox/internal/terminal/plan"
	"github.com/projectious-work/aibox/internal/terminal/render"
	"github.com/projectious-work/aibox/internal/theme"
)

// Data is the closed payload of a refresh result (TW-190).
type Data struct {
	ChangedFiles           []string `json:"changedFiles"`
	RebuildRequired        bool     `json:"rebuildRequired"`
	SessionRestartRequired bool     `json:"sessionRestartRequired"`
}

// partState is the outcome of the theme and preview parts of one refresh.
type partState struct {
	themeRendered, previewRendered, rebuild, previewSkipped bool
	previewReason                                           string
}

// run is the state of one refresh.
type run struct {
	s        *Service
	ctx      context.Context
	req      Request
	res      contract.Result
	root     string
	config   string
	digest   string
	l        layout
	parts    *partState
	store    *localstore.Store
	j        *localstore.Journal
	finished bool
}

func (s *Service) base(op contract.Operation, id, initiator string, root string) contract.Result {
	r := contract.NewResult(op, id, initiator)
	if root != "" {
		r.Target = &contract.Target{Scope: "local", WorkspaceRoot: root}
	}
	return r
}

func fail(r contract.Result, outcome contract.Outcome, e *contract.Error) contract.Result {
	r.Outcome, r.Error = outcome, e
	r.Target, r.InputDigest = nil, ""
	return r
}

// layoutOverride picks the layout that the settings layers decide (TW-032,
// Q16): a layer above the project wins by value; the project layer is read
// by the renderer (workspace.tmux.layout before workspace.layout).
func layoutOverride(resolved *settings.Resolved, def map[string]any, invocation string) string {
	if invocation != "" {
		return invocation
	}
	setting := resolved.Get(settings.WorkspaceLayout)
	value, _ := setting.Value.(string)
	if value == "" {
		return ""
	}
	switch setting.Layer {
	case settings.Invocation, settings.Environment, settings.EnvFile, settings.User:
		return value
	case settings.System:
		if plan.SettingsLayout(def) == "" {
			return value
		}
	}
	return ""
}

func (s *Service) refresh(ctx context.Context, resolved *settings.Resolved, req Request) contract.Result {
	r := s.base(contract.RefreshWorkspace, req.RequestID, req.Initiator, "")
	if !idPattern.MatchString(req.RequestID) {
		return fail(r, contract.Failed, contract.InvalidInput("the request ID is not valid"))
	}
	if req.Scope != "tmux" && req.Scope != "all" {
		return fail(r, contract.Refused, errUnsupported("scope "+req.Scope+" is not available in this version; use tmux or all"))
	}
	if req.Layout != "" && !plan.ValidLayout(req.Layout) {
		return fail(r, contract.Failed, contract.InvalidInput("unknown layout; the layouts are "+strings.Join(plan.Layouts, ", ")))
	}
	marker, err := s.readMarker()
	if err != nil {
		return fail(r, contract.Refused, errUnsupported(err.Error()))
	}
	root, digest, _, err := s.d.Inspect(ctx, req.ProjectRoot)
	if err != nil {
		return fail(r, contract.Failed, contract.InvalidInput("cannot inspect the native project declaration"))
	}
	if req.ExpectedInputDigest != "" && req.ExpectedInputDigest != digest {
		return fail(r, contract.Refused, errInputChanged())
	}
	configPath, err := s.configPath(root, req.ConfigPath, marker)
	if err != nil {
		return fail(r, contract.Failed, contract.InvalidInput("the Dev Container definition cannot be read inside the project"))
	}
	data, err := readBounded(filepath.Dir(configPath), filepath.Base(configPath))
	var def map[string]any
	if err == nil {
		def, err = harnessstate.ParseDefinition(data)
	}
	if err != nil {
		return fail(r, contract.Failed, contract.InvalidInput("the Dev Container definition cannot be parsed"))
	}
	if err := s.checkItems(ctx, marker); err != nil {
		return fail(r, contract.Refused, errUnsupported(err.Error()))
	}
	themeFiles, themeRendered, themeRebuild, terr := s.themePart(resolved, def)
	if terr != nil {
		var te *theme.Error
		if errors.As(terr, &te) {
			return fail(r, contract.Failed, contract.InvalidInput(te.Message))
		}
		return fail(r, contract.Failed, contract.InvalidInput("the theme intent cannot be rendered"))
	}
	previewFiles, previewRendered, previewRebuild, previewSkipped, previewReason := s.previewPart(ctx, def)
	// A part that is rendered writes into yazi/; the theme file and the preview assets never share a path (TW-290)
	for _, pf := range previewFiles {
		for _, tf := range themeFiles {
			if pf.Path == tf.Path {
				previewFiles, previewRendered, previewSkipped, previewReason = nil, false, true, "assets_unverified"
			}
		}
	}
	pt := &partState{themeRendered: themeRendered, previewRendered: previewRendered, rebuild: themeRebuild || previewRebuild,
		previewSkipped: previewSkipped, previewReason: previewReason}
	intent, err := render.NewIntent(def, render.IntentOptions{ProjectRoot: root, Layout: layoutOverride(resolved, def, req.Layout), FeatureVersion: marker.FeatureVersion,
		Parts: append(themeFiles, previewFiles...), ThemePart: themeRendered})
	if err != nil {
		var invalid *render.ValidationError
		if errors.As(err, &invalid) {
			return fail(r, contract.Failed, contract.InvalidInput(invalid.Path+": "+invalid.Message))
		}
		return fail(r, contract.Failed, contract.InvalidInput("the workspace configuration cannot be rendered"))
	}
	gen, err := render.Generate(intent)
	if err != nil {
		return fail(r, contract.Failed, contract.InvalidInput("the workspace configuration cannot be rendered"))
	}
	l, err := s.preflight()
	if err == nil {
		if _, serr := os.Lstat(filepath.Join(l.generated, gen.ID)); serr == nil {
			_, err = verifyGeneration(l.generated, gen.ID)
		}
	}
	if err != nil {
		return fail(r, contract.Refused, notOwnedError(err))
	}
	fingerprint, err := localstore.Fingerprint(map[string]any{"operation": "refresh_workspace", "scope": req.Scope,
		"layout": req.Layout, "projectRoot": root, "configPath": configPath})
	if err != nil {
		return fail(r, contract.Failed, contract.InvalidInput("the request cannot be normalized"))
	}
	u := &run{s: s, ctx: ctx, req: req, res: s.base(contract.RefreshWorkspace, req.RequestID, req.Initiator, root), root: root, config: configPath, digest: digest, l: l, parts: pt}
	u.res.InputDigest = digest
	stateDir := localstore.Dir(s.d.Home, s.d.StateHome)

	// Replay and reuse need no lock (TW-198).
	if existing, oerr := localstore.Open(stateDir, false); oerr == nil {
		reply, done := u.replay(existing, fingerprint)
		existing.Close()
		if done {
			return reply
		}
	} else if !errors.Is(oerr, localstore.ErrAbsent) {
		return fail(r, contract.Refused, errRecordUnavailable("the local operation store cannot be opened; nothing was changed"))
	}
	store, err := localstore.Open(stateDir, true)
	if err != nil {
		return fail(r, contract.Refused, errRecordUnavailable("the local operation store cannot be opened; nothing was changed"))
	}
	defer store.Close()
	u.store = store
	wait := s.d.LockWait
	if wait == 0 {
		wait = time.Duration(resolved.Integer(settings.ExecutionLockWait)) * time.Second
	}
	lock, err := store.AcquireRefresh(ctx, root, configPath, wait)
	if err != nil {
		if errors.Is(err, localstore.ErrBusy) {
			return fail(r, contract.Refused, errBusy())
		}
		if ctx.Err() != nil {
			return u.res
		}
		return fail(r, contract.Refused, errRecordUnavailable("the refresh lock cannot be taken; nothing was changed"))
	}
	defer lock.Release()

	s.retain(ctx, store)
	s.reconcileAll(ctx, store, u.l, root, configPath)
	if reply, done := u.replay(store, fingerprint); done {
		return reply
	}
	// Revalidate after the lock (the lock is not a grant).
	if _, now, _, derr := s.d.Inspect(ctx, root); derr != nil || now != digest {
		return fail(r, contract.Refused, errInputChanged())
	}
	if ctx.Err() != nil {
		return u.res
	}
	j, err := store.Open(localstore.Header{OperationID: req.RequestID, RequestFingerprint: fingerprint, ProjectRoot: root, ConfigPath: configPath, InputDigest: digest}, s.d.Now)
	if err != nil {
		return fail(r, contract.Refused, errRecordUnavailable("the local operation record cannot be saved; nothing was changed"))
	}
	u.j = j
	afterStep(localstore.StepValidated)
	return u.execute(resolved, intent, gen)
}

func notOwnedError(err error) *contract.Error {
	var n *notOwned
	if errors.As(err, &n) {
		e := errNotOwned(n.msg)
		if n.removable != "" {
			e.NextAction = "manual_recovery" // the damage is the link `current`; editing the configuration does not repair it
		}
		return e
	}
	return errNotOwned("a managed path is not owned by aibox")
}

func (s *Service) configPath(root, given string, marker Marker) (string, error) {
	if given == "" {
		for _, rel := range []string{".devcontainer/devcontainer.json", ".devcontainer.json"} {
			if path, err := project.ConfinedRegularFile(root, filepath.Join(root, rel)); err == nil {
				return path, nil
			}
		}
		return "", errors.New("no definition")
	}
	return project.ConfinedRegularFile(root, given)
}

// replay answers a request ID that the store already knows (TW-198, TW-228).
func (u *run) replay(store *localstore.Store, fingerprint string) (contract.Result, bool) {
	rec, err := store.Records().Read(u.req.RequestID)
	switch {
	case err == nil:
		if rec.RequestFingerprint != fingerprint || rec.InputDigest != u.digest {
			return fail(u.res, contract.Refused, errReused()), true
		}
		if !localstore.Terminal(rec.State) || rec.Result == nil {
			return contract.Result{}, false
		}
		saved := *rec.Result
		saved.AddWarning("replayed_result")
		return saved, true
	case errors.Is(err, os.ErrNotExist):
		if _, ok := store.ReadTombstone(u.req.RequestID); ok {
			return fail(u.res, contract.Refused, errReused()), true
		}
		return contract.Result{}, false
	default:
		return fail(u.res, contract.Refused, errRecordUnavailable("the local operation record cannot be read; nothing was changed")), true
	}
}

// retain applies the retention under the store lock; a failure of the
// retention never stops the refresh (the records stay).
func (s *Service) retain(ctx context.Context, store *localstore.Store) {
	lock, err := store.AcquireStore(ctx, 2*time.Second)
	if err != nil {
		return
	}
	defer lock.Release()
	_, _ = store.Retain(s.d.Now())
}

func sortedUnique(in []string) []string {
	sort.Strings(in)
	out := in[:0]
	for i, v := range in {
		if i == 0 || v != in[i-1] {
			out = append(out, v)
		}
	}
	return out
}
