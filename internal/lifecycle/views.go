package lifecycle

import (
	"sort"

	"github.com/projectious-work/aibox/internal/contract"
)

// ResourceView is the `resource` $def of operation-result.schema.json.
type ResourceView struct {
	Kind         string   `json:"kind"`
	ID           string   `json:"id"`
	Role         string   `json:"role"`
	State        string   `json:"state"`
	Owned        bool     `json:"owned"`
	ImageID      string   `json:"imageId,omitempty"`
	Names        []string `json:"names,omitempty"`
	Architecture string   `json:"architecture,omitempty"`
	OS           string   `json:"os,omitempty"`
	Service      string   `json:"service,omitempty"`
}

// MemberView is one member of data.compose.
type MemberView struct {
	Service string `json:"service"`
	ID      string `json:"id"`
	State   string `json:"state"`
	Role    string `json:"role"`
}

// ComposeView is data.compose (LC-339).
type ComposeView struct {
	Project string       `json:"project"`
	Service string       `json:"service"`
	Files   []string     `json:"files"`
	Members []MemberView `json:"members"`
}

// RebuildView is data.rebuild (LC-135).
type RebuildView struct {
	Reason              string `json:"reason"`
	RecordedInputDigest string `json:"recordedInputDigest"`
	CurrentInputDigest  string `json:"currentInputDigest"`
}

type buildData struct {
	Images []ResourceView `json:"images"`
}

type startData struct {
	Resources    []ResourceView `json:"resources"`
	RetainedData []string       `json:"retainedData"`
	Rebuild      *RebuildView   `json:"rebuild,omitempty"`
	Compose      *ComposeView   `json:"compose,omitempty"`
}

type stopData struct {
	Resources     []ResourceView `json:"resources"`
	RetainedData  []string       `json:"retainedData"`
	PreviousState string         `json:"previousState"`
	Compose       *ComposeView   `json:"compose,omitempty"`
}

type removeData struct {
	Resources     []ResourceView `json:"resources"`
	RetainedData  []string       `json:"retainedData"`
	PreviousState string         `json:"previousState"`
	Purged        []string       `json:"purged"`
	Compose       *ComposeView   `json:"compose,omitempty"`
}

type rebuildData struct {
	Resources          []ResourceView `json:"resources"`
	RetainedData       []string       `json:"retainedData"`
	PreviousResourceID string         `json:"previousResourceId"`
	PreflightImages    []ResourceView `json:"preflightImages"`
	Rebuild            *RebuildView   `json:"rebuild,omitempty"`
	Compose            *ComposeView   `json:"compose,omitempty"`
}

func containerView(c *Container, role string, owned bool, state string) ResourceView {
	v := ResourceView{Kind: "container", ID: c.ID, Role: role, State: state, Owned: owned, ImageID: c.Image, Service: c.Labels[LabelComposeSvc]}
	if c.Name != "" {
		v.Names = []string{c.Name}
	}
	return v
}

func imageArtifact(id string) ResourceView {
	return ResourceView{Kind: "image", ID: id, Role: "artifact", State: "built", Owned: false}
}

// environmentResources lists the primary, the owned members and the orphans of
// a discovery (LC-339, LC-346). stateOf overrides the observed state.
func environmentResources(d *Discovery, stateOf func(*Container) string, withImage bool) []ResourceView {
	if stateOf == nil {
		stateOf = func(c *Container) string { return c.State }
	}
	var out []ResourceView
	primary := d.Primary()
	if primary != nil {
		out = append(out, containerView(primary, "primary", true, stateOf(primary)))
	}
	for _, c := range d.Members {
		out = append(out, containerView(c, "sidecar", true, stateOf(c)))
	}
	others := append(append([]*Container{}, d.Orphans...), d.SharedWith...)
	sort.SliceStable(others, func(i, j int) bool {
		a, b := others[i], others[j]
		if a.Labels[LabelComposeSvc] != b.Labels[LabelComposeSvc] {
			return a.Labels[LabelComposeSvc] < b.Labels[LabelComposeSvc]
		}
		return a.ID < b.ID
	})
	seen := map[string]bool{}
	for _, c := range others {
		if !seen[c.ID] {
			seen[c.ID] = true
			out = append(out, containerView(c, "sidecar", false, stateOf(c)))
		}
	}
	if withImage && primary != nil && primary.Image != "" {
		out = append(out, imageArtifact(primary.Image))
	}
	return out
}

// composeView is data.compose for a Compose definition, nil otherwise.
func (f *flow) composeView(d *Discovery, stateOf func(*Container) string) *ComposeView {
	c := f.def.Compose
	if c == nil {
		return nil
	}
	if stateOf == nil {
		stateOf = func(x *Container) string { return x.State }
	}
	view := &ComposeView{Project: c.ProjectName, Service: c.Service, Files: append([]string{}, c.Files...), Members: []MemberView{}}
	if p := d.Primary(); p != nil {
		view.Members = append(view.Members, MemberView{Service: c.Service, ID: p.ID, State: stateOf(p), Role: "primary"})
	}
	for _, m := range d.Members {
		view.Members = append(view.Members, MemberView{Service: m.Labels[LabelComposeSvc], ID: m.ID, State: stateOf(m), Role: "sidecar"})
	}
	return view
}

// sidecarView is data.compose where the primary does not exist: the members
// that the operation acted on (LC-355; golden r44).
func (f *flow) sidecarView(containers []*Container, stateOf func(*Container) string) *ComposeView {
	view := f.composeView(&Discovery{}, nil)
	if view == nil {
		return nil
	}
	for _, c := range containers {
		view.Members = append(view.Members, MemberView{Service: c.Labels[LabelComposeSvc], ID: c.ID, State: stateOf(c), Role: "sidecar"})
	}
	return view
}

// ownedContainers are the primary and the owned members, in the order of
// LC-341: the primary first, then the sidecars by service name.
func ownedContainers(d *Discovery) []*Container {
	var out []*Container
	if p := d.Primary(); p != nil {
		out = append(out, p)
	}
	return append(out, d.Members...)
}

func effectsOf(list []contract.Effect) []contract.Effect {
	if list == nil {
		return []contract.Effect{}
	}
	return list
}
