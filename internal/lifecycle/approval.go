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

// authorize is the approval step of approval.order: the CLI invocation, the
// CLI confirmation or the MCP grant. A refusal here leaves no record.
func (f *flow) authorize() *contract.Result {
	if f.req.Initiator == InitiatorMCP {
		return f.authorizeGrant()
	}
	if !f.needsConfirmation() {
		f.approval, f.grantID = pathInvocation, "cli-"+f.req.RequestID
		f.announceAuthorized()
		return nil
	}
	denied := func() *contract.Result {
		return f.fail(CodeNotAuthorized, contract.Refused, "No confirmation was given for "+f.confirmWord()+"; pass --yes with the resource ID and the expected input digest, or confirm at a terminal.")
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

// confirmation is the typed word and the summary of approval.summary.
func (f *flow) confirmation() (want string, summary Summary, ok bool) {
	summary = Summary{Operation: string(f.op), Root: f.root, Config: f.config, RuntimeContext: f.rctx.Name, InputDigest: f.digest}
	primary := f.disc.Primary()
	switch f.op {
	case contract.BuildEnvironment, contract.StartEnvironment:
		want = strings.TrimPrefix(f.digest, "sha256:")[:12]
		summary.Consequence = "Builds or starts the environment although its definition holds sensitive entries."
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
		summary.Consequence = "Builds the image first, then stops and removes this container and creates a new one; this is not an atomic swap."
	}
	return want, summary, true
}

// authorizeGrant is LC-084 and LC-317.
func (f *flow) authorizeGrant() *contract.Result {
	requester := f.req.Requester
	if requester == "" {
		requester = f.s.cfg.Policy.Principal
	}
	query := GrantQuery{
		Requester: requester, ProjectRoot: f.root, ConfigPath: f.config, Operation: f.op,
		RuntimeContext: f.rctx.Name, InputDigest: f.req.ExpectedInputDigest, ResourceID: f.req.ResourceID,
		PurgeHome: f.req.PurgeHome, HomeVolume: f.req.HomeVolume, Now: f.now(),
	}
	grant, expiredOnly := f.s.cfg.Policy.MatchGrant(query)
	if grant == nil {
		if expiredOnly {
			return f.fail(CodeApprovalExpired, contract.Refused, "The grant of the operator policy has expired.")
		}
		return f.fail(CodeNotAuthorized, contract.Refused, "No grant of the operator policy matches this request.")
	}
	f.approval, f.grantID = pathGrant, grant.ID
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
