package lifecycle

import (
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
		return f.fail(CodeNotAuthorized, contract.Refused, "The environment changed while the request waited for the lock: "+message)
	}
	if f.req.Initiator == InitiatorMCP {
		if f.grantHooks || !f.grantQuery().HostHook {
			return nil
		}
		return deny("this call would now run initializeCommand on this computer and the grant has no allowHostHooks. Add it to the grant, then repeat the call.")
	}
	idBound := f.op == contract.RebuildEnvironment
	// a confirmation, or --yes with what it has to name, is what was given,
	// also where the decision before the lock did not need it
	given := f.req.Yes && f.explicitDigest && (!idBound || f.explicitID)
	if f.approval == pathConfirmation {
		return nil
	}
	changed, files := f.inputChange()
	if changed {
		f.changed = files
	}
	if !f.needsConfirmation() {
		return nil
	}
	if given {
		f.showSummary() // what is approved is shown before the first call
		return nil
	}
	var what []string
	if changed {
		what = append(what, "the declared input differs from the last run ("+strings.Join(files, ", ")+")")
	}
	if f.hookApprovalRequired() {
		what = append(what, "initializeCommand would now run on this computer")
	}
	if len(what) == 0 {
		what = append(what, "a confirmation is now needed")
	}
	command := "aibox up"
	if f.op == contract.BuildEnvironment {
		command = "aibox build"
	}
	message := strings.Join(what, " and ") + ". Run " + command + " again and confirm it, or add --yes --expected-input-digest " + f.digest + "."
	if len(message) > 3900 {
		message = message[:3900] + "..."
	}
	return deny(message)
}

func (f *flow) showSummary() {
	if _, summary, ok := f.confirmation(); ok && f.req.Show != nil {
		f.req.Show(summary)
	}
}

// authorize is the approval step of approval.order: the CLI invocation, the
// CLI confirmation or the MCP grant. A refusal here leaves no record.
func (f *flow) authorize() *contract.Result {
	if f.req.Initiator == InitiatorMCP {
		return f.authorizeGrant()
	}
	if changed, files := f.inputChange(); changed {
		f.changed = files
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
		// what is approved is shown before the first call
		if f.changed != nil || f.hookApprovalRequired() || f.op == contract.RebuildEnvironment && len(f.def.HostHooks) > 0 {
			f.showSummary()
		}
	case !f.req.NoInput && f.req.Confirm != nil:
		want, summary, ok := f.confirmation()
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
	for _, list := range []*[]string{&s.VolumeContainers, &s.RetainedData, &s.HostHook, &s.HookFiles} {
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
	if len(f.def.HostHooks) > 0 && (f.hookApprovalRequired() || f.op == contract.RebuildEnvironment) {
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
