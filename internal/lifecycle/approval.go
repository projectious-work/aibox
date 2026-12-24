package lifecycle

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"slices"
	"sort"
	"strings"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/logging"
)

// Approval paths of record.approvalPaths (LC-086).
const (
	pathInvocation   = "cli_invocation"
	pathConfirmation = "cli_confirmation"
	pathGrant        = "policy_grant"
)

func (f *flow) needsConfirmation() bool {
	if f.changed != nil || f.hookApprovalRequired() {
		return true
	}
	switch f.op {
	case contract.RemoveEnvironment, contract.RebuildEnvironment:
		return true
	case contract.BuildEnvironment, contract.StartEnvironment:
		return f.gate.NeedsApproval
	}
	return false
}

// bindDigest is LC-071 before the lock: the CLI that omitted the digest is
// bound to the digest that was computed, and a request whose digest differs is
// refused with input_changed and no record.
func (f *flow) bindDigest() *contract.Result {
	if f.req.ExpectedInputDigest == "" && f.req.Initiator == InitiatorCLI {
		f.req.ExpectedInputDigest = f.digest
	}
	if f.req.ExpectedInputDigest != f.digest {
		return f.fail(CodeInputChanged, contract.Refused, "The declared input changed since the expected digest was computed.")
	}
	return nil
}

// containerStates are the states of the containers of the environment as the
// discovery found them.
func (f *flow) containerStates() map[string]string {
	out := map[string]string{}
	if f.disc == nil {
		return out
	}
	for _, list := range [][]*Container{f.disc.Candidates, f.disc.Members, f.loose} {
		for _, c := range list {
			out[c.ID] = c.State
		}
	}
	return out
}

// changedContainers names each container that appeared, is gone or has another
// state since the approval was decided.
func (f *flow) changedContainers() []string {
	now := f.containerStates()
	var out []string
	for _, id := range sortedKeys(f.asked) {
		switch state, ok := now[id]; {
		case !ok:
			out = append(out, "container "+id+" was "+f.asked[id]+" before the lock and is gone under it")
		case state != f.asked[id]:
			out = append(out, "container "+id+" was "+f.asked[id]+" before the lock, "+state+" under it")
		}
	}
	for _, id := range sortedKeys(now) {
		if _, ok := f.asked[id]; !ok {
			out = append(out, "container "+id+" appeared, "+now[id]+" under the lock")
		}
	}
	return out
}

// invocation is the command line of the request again, for a message.
func (f *flow) invocation() string {
	words := []string{"aibox"}
	for _, word := range f.req.Arguments {
		word = escaped(word)
		if word == "" || strings.ContainsAny(word, " \t'\"$;|&<>()`*?\\") {
			word = "'" + strings.ReplaceAll(word, "'", `'\''`) + "'"
		}
		words = append(words, word)
	}
	if len(words) == 1 {
		words = append(words, strings.TrimSuffix(string(f.op), "_environment"))
	}
	return strings.Join(words, " ")
}

// reauthorize decides the approval again from the discovery and the records
// under the lock (LC-383): `up` and `build` need not find the discovery equal
// to the one before it, and a record may have been written since. Where more
// is needed now than was given, nothing is run.
func (f *flow) reauthorize() *contract.Result {
	switch f.op {
	case contract.BuildEnvironment, contract.StartEnvironment, contract.RebuildEnvironment:
	default:
		return nil // the others run no build, up or hook
	}
	deny := func(message string) *contract.Result {
		if changes := f.changedContainers(); len(changes) > 0 {
			message = strings.Join(changes, "; ") + ". " + message
		}
		message = "The environment changed while the request waited for the lock: " + message
		if len(message) > 4096 {
			message = message[:4093] + "..."
		}
		return f.fail(CodeNotAuthorized, contract.Refused, message)
	}
	if f.req.Initiator == InitiatorMCP {
		if f.grantHooks || !f.grantQuery().HostHook {
			return nil
		}
		return deny("This call would now run the host hook (initializeCommand) and the grant lacks allowHostHooks.")
	}
	idBound := f.op == contract.RebuildEnvironment
	changed, files := f.inputChange()
	if changed {
		f.changed = files
	}
	if !f.needsConfirmation() {
		return nil
	}
	// a typed confirmation, and --yes with what it has to name, count for the
	// summary that was written and for no other
	given := f.approval == pathConfirmation && !f.req.Yes ||
		f.req.Yes && f.explicitDigest && (!idBound || f.explicitID)
	if _, summary, ok := f.confirmation(); given && ok && f.summaryDigest(summary) == f.shown {
		return nil
	}
	var what []string
	if changed {
		what = append(what, "the changed files ("+strings.Join(files, ", ")+")")
	}
	if f.hookApprovalRequired() {
		what = append(what, "the host hook (initializeCommand)")
	}
	if len(what) == 0 {
		what = append(what, "the operation")
	}
	again := "--yes --expected-input-digest " + f.digest
	if idBound {
		again += " --resource-id " + f.req.ResourceID
	}
	return deny("Now " + strings.Join(what, " and ") + " need confirmation. Run: " + f.invocation() +
		" (at a terminal it asks again; without one or with --no-input add " + again + ")")
}

// showSummary writes the summary and keeps the digest of its content.
func (f *flow) showSummary() {
	if _, summary, ok := f.confirmation(); ok {
		f.shown = f.summaryDigest(summary)
		if f.req.Show != nil {
			f.req.Show(summary)
		}
	}
}

// summaryDigest is approval.summary.digest, of what the summary shows and of
// the environment that it was written for.
func (f *flow) summaryDigest(summary Summary) string {
	content := struct {
		Operation, InputDigest string
		Hooks, ChangedFiles    []string
		Sensitive, Containers  [][3]string
	}{Operation: summary.Operation, InputDigest: summary.InputDigest, Hooks: summary.HostHook,
		ChangedFiles: sortedUnique(summary.ChangedFiles)}
	for _, entry := range f.def.Classification {
		if entry.Class == classSensitive {
			content.Sensitive = append(content.Sensitive, [3]string{entry.Kind, entry.Target, entry.Input})
		}
	}
	// only whether the primary runs counts, and no state of a sidecar; a
	// container that the reconciliation unpaused was paused, which runs too
	states := f.containerStates()
	primary := f.disc.Primary()
	for _, id := range sortedKeys(states) {
		role, state := "sidecar", ""
		if primary != nil && primary.ID == id {
			// the engine status: identity.states maps paused and restarting
			// to unknown
			role, state = "primary", "stopped"
			switch primary.Status {
			case "running", "paused", "restarting":
				state = "running"
			}
		}
		content.Containers = append(content.Containers, [3]string{id, role, state})
	}
	slices.SortFunc(content.Sensitive, func(a, b [3]string) int { return slices.Compare(a[:], b[:]) })
	data, _ := json.Marshal(content)
	sum := sha256.Sum256(data)
	return hex.EncodeToString(sum[:])
}

// authorize is the approval step of approval.order: the CLI invocation, the
// CLI confirmation or the MCP grant. A refusal here leaves no record.
func (f *flow) authorize() *contract.Result {
	f.asked = f.containerStates()
	if f.req.Initiator == InitiatorMCP {
		return f.authorizeGrant()
	}
	if changed, files := f.inputChange(); changed {
		f.changed = files
	}
	// LC-384: with --yes the summary is written before the first call, also
	// where nothing needs a confirmation yet
	switch f.op {
	case contract.BuildEnvironment, contract.StartEnvironment, contract.RebuildEnvironment:
		if f.req.Yes {
			f.showSummary()
		}
	}
	if !f.needsConfirmation() {
		f.approval, f.grantID = pathInvocation, "cli-"+f.req.RequestID
		f.announceAuthorized()
		return nil
	}
	denied := func() *contract.Result {
		message := "No confirmation was given for " + f.confirmWord() + "; pass --yes with the resource ID and the expected input digest, or confirm at a terminal."
		if f.changed != nil {
			message += " The declared input changed since the last run: " + strings.Join(f.changed, ", ") + "."
		}
		if f.hookApprovalRequired() {
			message += " The definition runs initializeCommand on this computer."
		}
		if len(message) > 4096 {
			message = message[:4093] + "..."
		}
		return f.fail(CodeNotAuthorized, contract.Refused, message)
	}
	idBound := f.op == contract.RemoveEnvironment || f.op == contract.RebuildEnvironment
	switch {
	case f.req.Yes:
		explicitID := !idBound || f.explicitID
		if !explicitID || !f.explicitDigest {
			return denied()
		}
		if f.req.PurgeHome && f.req.HomeVolume == "" {
			return denied()
		}
		// a remove that needs it; build, up and rebuild wrote theirs above
		if f.op == contract.RemoveEnvironment && f.changed != nil {
			f.showSummary()
		}
	case !f.req.NoInput && f.req.Confirm != nil:
		want, summary, ok := f.confirmation()
		f.shown = f.summaryDigest(summary)
		if !ok || !f.req.Confirm.Confirm(summary, want) {
			return denied()
		}
	default:
		return denied()
	}
	f.approval, f.grantID = pathConfirmation, "cli-"+f.req.RequestID
	f.announceAuthorized()
	return nil
}

func (f *flow) confirmWord() string {
	switch f.op {
	case contract.StartEnvironment:
		if f.changed != nil || f.hookApprovalRequired() {
			return "this up"
		}
	case contract.BuildEnvironment:
		if f.changed != nil {
			return "this build"
		}
	}
	switch f.op {
	case contract.RemoveEnvironment:
		return "a remove"
	case contract.RebuildEnvironment:
		return "a rebuild"
	case contract.StartEnvironment:
		return "an up of a definition with sensitive entries"
	}
	return "a build of a definition with sensitive entries"
}

func (f *flow) announceAuthorized() {
	f.event("operation.authorized", logging.Info, "lifecycle", map[string]string{"via": f.approval, "grantId": f.grantID, "policyDigest": f.policyDigest})
}

// escape shows every value of the summary that comes from outside with visible
// escapes; nothing is cut (hostHook.display).
func (s *Summary) escape() {
	for _, value := range []*string{&s.Root, &s.Config, &s.RuntimeContext, &s.ContainerID, &s.ContainerName, &s.ContainerState,
		&s.ImageID, &s.Volume, &s.VolumeDriver, &s.Consequence} {
		*value = escaped(*value)
	}
	for _, list := range []*[]string{&s.VolumeContainers, &s.RetainedData, &s.HostHook, &s.HookFiles, &s.Sensitive} {
		var out []string // the lists belong to the definition and the discovery
		for _, value := range *list {
			out = append(out, escaped(value))
		}
		*list = out
	}
	for i := range s.Members {
		m := &s.Members[i]
		m.Service, m.ID, m.State = escaped(m.Service), escaped(m.ID), escaped(m.State)
	}
}

// confirmation is the typed word and the summary of approval.summary.
func (f *flow) confirmation() (want string, summary Summary, ok bool) {
	defer func() { summary.escape() }()
	summary = Summary{Operation: string(f.op), Root: f.root, Config: f.config, RuntimeContext: f.rctx.Name, InputDigest: f.digest,
		ChangedFiles: f.changed}
	for _, entry := range f.def.Classification {
		if entry.Class == classSensitive {
			summary.Sensitive = append(summary.Sensitive, entry.String())
		}
	}
	// with --yes the command is written for every up of a definition with a
	// hook, also where nothing needs it before the lock (LC-384)
	if len(f.def.HostHooks) > 0 && (f.hookApprovalRequired() || f.op == contract.RebuildEnvironment ||
		f.req.Yes && f.op == contract.StartEnvironment) {
		redactor := f.s.cfg.Redactor
		for _, line := range f.def.HookLines {
			if redactor != nil {
				line = redactor.Secrets(line)
			}
			summary.HostHook = append(summary.HostHook, line)
		}
		summary.HookSentence = "this command runs on this computer with your rights"
		summary.HookFiles = f.def.HookFiles
	}
	primary := f.disc.Primary()
	switch f.op {
	case contract.BuildEnvironment, contract.StartEnvironment:
		want = strings.TrimPrefix(f.digest, "sha256:")[:12]
		switch {
		case f.gate.NeedsApproval:
			summary.Consequence = "Builds or starts the environment although its definition holds sensitive entries."
		case f.op == contract.BuildEnvironment:
			summary.Consequence = "Builds the image from the declared input as it is now."
		default:
			summary.Consequence = "Creates or starts the environment from the declared input as it is now."
		}
		if primary != nil {
			summary.ContainerID, summary.ContainerName, summary.ContainerState, summary.ImageID = primary.ID, primary.Name, primary.State, primary.Image
		}
		return want, summary, true
	}
	if primary == nil {
		return "", summary, false
	}
	summary.ContainerID, summary.ContainerName, summary.ContainerState, summary.ImageID = primary.ID, primary.Name, primary.State, primary.Image
	for _, m := range f.disc.Members {
		summary.Members = append(summary.Members, SummaryMember{Service: m.Labels[LabelComposeSvc], ID: m.ID, State: m.State})
	}
	summary.RetainedData = f.retainedFor(append([]*Container{primary}, f.disc.Members...), true)
	want = primary.ID[:12]
	if f.op == contract.RemoveEnvironment {
		summary.Consequence = "Stops and removes this container; its volumes, bind sources, images and networks are kept."
		if f.req.PurgeHome {
			want = f.req.HomeVolume
			summary.Volume = f.req.HomeVolume
			summary.Consequence = "Removes this container and then deletes the home volume " + f.req.HomeVolume + " for good."
			if vol, err := f.rt.InspectVolume(f.ctx, f.req.HomeVolume); err == nil && vol != nil {
				summary.VolumeDriver = vol.Driver
			}
			if refs, err := f.rt.VolumeReferences(f.ctx, f.req.HomeVolume); err == nil {
				summary.VolumeContainers = refs
			}
		}
	} else {
		summary.Consequence = "Builds the image first, then stops and removes this container and creates a new one; this is not an atomic swap; the workspace is frozen while aibox builds."
	}
	return want, summary, true
}

// grantQuery is what a grant has to match, with the discovery as it is now.
func (f *flow) grantQuery() GrantQuery {
	requester := f.req.Requester
	if requester == "" {
		requester = f.s.cfg.Policy.Principal
	}
	query := GrantQuery{
		Requester: requester, ProjectRoot: f.root, ConfigPath: f.config, Operation: f.op,
		RuntimeContext: f.rctx.Name, InputDigest: f.req.ExpectedInputDigest, ResourceID: f.req.ResourceID,
		PurgeHome: f.req.PurgeHome, HomeVolume: f.req.HomeVolume, Now: f.now(),
	}
	// a host hook needs allowHostHooks for every call that would run up
	query.HostHook = len(f.def.HostHooks) > 0 && f.op != contract.BuildEnvironment && f.delegates()
	return query
}

// authorizeGrant is LC-084 and LC-317.
func (f *flow) authorizeGrant() *contract.Result {
	switch f.op {
	case contract.BuildEnvironment, contract.StartEnvironment, contract.RebuildEnvironment:
		if !f.req.FrozenLockfile { // LC-386: no grant allows it
			return f.fail(CodeNotAuthorized, contract.Refused, "frozenLockfile false is not allowed over MCP; the lockfile check cannot be turned off by a client.")
		}
	}
	query := f.grantQuery()
	grant, expiredOnly := f.s.cfg.Policy.MatchGrant(query)
	if grant == nil {
		if query.HostHook {
			without := query
			without.HostHook = false
			if other, _ := f.s.cfg.Policy.MatchGrant(without); other != nil {
				return f.fail(CodeNotAuthorized, contract.Refused, "The definition runs initializeCommand on this computer and the grant has no allowHostHooks.")
			}
		}
		if expiredOnly {
			return f.fail(CodeApprovalExpired, contract.Refused, "The grant of the operator policy has expired.")
		}
		return f.fail(CodeNotAuthorized, contract.Refused, "No grant of the operator policy matches this request.")
	}
	f.approval, f.grantID = pathGrant, grant.ID
	f.grantHooks = grant.AllowHostHooks != nil && *grant.AllowHostHooks
	f.announceAuthorized()
	return nil
}

// retainedFor is LC-141: the volumes, bind sources, images and non-default
// networks of the given containers, sorted and without duplicates. With
// full false it lists the volumes and bind sources only (LC-132).
func (f *flow) retainedFor(containers []*Container, full bool) []string {
	set := map[string]bool{}
	for _, c := range containers {
		if c == nil {
			continue
		}
		for _, m := range c.Mounts {
			switch {
			case m.Type == "volume" && m.Name != "":
				set["volume:"+m.Name] = true
			case m.Type == "bind" && m.Source != "":
				set["bind:"+m.Source] = true
			}
		}
		if !full {
			continue
		}
		if c.Image != "" {
			set["image:"+c.Image] = true
		}
		for _, n := range c.Networks {
			if n != "bridge" && n != "host" && n != "none" && n != "" {
				set["network:"+n] = true
			}
		}
	}
	out := make([]string, 0, len(set))
	for k := range set {
		out = append(out, k)
	}
	sort.Strings(out)
	return out
}

func sortedUnique(list []string) []string {
	set := map[string]bool{}
	for _, s := range list {
		set[s] = true
	}
	out := make([]string, 0, len(set))
	for s := range set {
		out = append(out, s)
	}
	sort.Strings(out)
	return out
}
