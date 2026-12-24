package lifecycle

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"regexp"
	"sort"
	"strings"
	"time"
)

// Label names of identity.labels and compose.identity.
const (
	LabelLocalFolder   = "devcontainer.local_folder"
	LabelConfigFile    = "devcontainer.config_file"
	LabelComposeProj   = "com.docker.compose.project"
	LabelComposeSvc    = "com.docker.compose.service"
	LabelComposeOneoff = "com.docker.compose.oneoff"
)

// Resource states of identity.states.
const (
	StateRunning = "running"
	StateStopped = "stopped"
	StateUnknown = "unknown"
	StateAbsent  = "absent"
	// StateAmbiguous is the state that inspect_environment reports for several candidates.
	StateAmbiguous = "ambiguous"
)

// EndpointFingerprint is LC-046: sha256: of `docker`, LF, the trimmed engine
// ID and LF.
func EndpointFingerprint(engineID string) string {
	sum := sha256.Sum256([]byte("docker\n" + strings.TrimSpace(engineID) + "\n"))
	return "sha256:" + hex.EncodeToString(sum[:])
}

// Engine is the runtime identity without the container: (kind, endpoint
// fingerprint, context name).
type Engine struct {
	Kind        string
	Fingerprint string
	Context     string
	Endpoint    string
}

// Probe runs, in the order of delegation.runtime.order, the version check,
// the endpoint and the engine ID, once, and applies LC-046 and LC-047. A
// podman context is refused before any call.
func (rt *Runtime) Probe(ctx context.Context, rc RuntimeContext) (Engine, error) {
	if rc.Kind == "podman" {
		return Engine{}, refuse(CodeDependencyIncompat, "the runtime context has the kind podman, which this version does not support")
	}
	if err := rt.CheckVersion(ctx); err != nil {
		return Engine{}, err
	}
	endpoint, err := rt.Endpoint(ctx)
	if err != nil {
		return Engine{}, probeFailure(ctx, err, "the runtime endpoint cannot be read")
	}
	if !strings.HasPrefix(endpoint, "unix://") {
		return Engine{}, refuse(CodeRemoteRuntime, "the runtime endpoint is not a local unix socket")
	}
	fingerprint, err := rt.EngineFingerprint(ctx)
	if err != nil {
		return Engine{}, probeFailure(ctx, err, "the runtime engine ID cannot be read")
	}
	if fingerprint != rc.EndpointFingerprint {
		return Engine{}, refuse(CodeIdentityChanged, "the runtime endpoint fingerprint differs from the operator policy")
	}
	return Engine{Kind: rc.Kind, Fingerprint: fingerprint, Context: rc.Name, Endpoint: endpoint}, nil
}

// probeFailure keeps a context error as it is (the caller maps cancellation
// and timeout) and turns every other failure of a read into dependency_missing
// when the runtime cannot start, else internal_error.
func probeFailure(ctx context.Context, err error, message string) error {
	if ctx.Err() != nil {
		return ctx.Err()
	}
	var start *StartError
	if errors.As(err, &start) {
		return refuse(CodeDependencyMissing, "the runtime executable of the operator policy cannot be started")
	}
	return refuse(CodeInternal, message)
}

// Mount is one entry of Mounts[] of a container inspection.
type Mount struct {
	Type        string
	Name        string
	Source      string
	Destination string
	ReadWrite   bool
}

// HostSettings are the members of HostConfig that forbiddenRuntime names.
type HostSettings struct {
	Privileged        bool              `json:"Privileged"`
	PidMode           string            `json:"PidMode"`
	IpcMode           string            `json:"IpcMode"`
	UTSMode           string            `json:"UTSMode"`
	UsernsMode        string            `json:"UsernsMode"`
	NetworkMode       string            `json:"NetworkMode"`
	CapAdd            []string          `json:"CapAdd"`
	SecurityOpt       []string          `json:"SecurityOpt"`
	Devices           []json.RawMessage `json:"Devices"`
	DeviceRequests    []json.RawMessage `json:"DeviceRequests"`
	DeviceCgroupRules []string          `json:"DeviceCgroupRules"`
	VolumesFrom       []string          `json:"VolumesFrom"`
}

// Container is the parsed `inspect --type container` of one container
// (delegation.runtime.inspectMembers.container).
type Container struct {
	ID          string
	Name        string
	Created     time.Time
	Status      string
	Running     bool
	Labels      map[string]string
	ConfigImage string
	Image       string
	Mounts      []Mount
	Networks    []string
	// State is the mapped resource state of identity.states.
	State  string
	Paused bool
	Host   HostSettings
}

// MapState is identity.states.
func MapState(status string) string {
	switch status {
	case "running":
		return StateRunning
	case "created", "exited":
		return StateStopped
	default:
		return StateUnknown
	}
}

type inspectJSON struct {
	ID      string `json:"Id"`
	Created string `json:"Created"`
	Name    string `json:"Name"`
	State   struct {
		Status  string `json:"Status"`
		Running bool   `json:"Running"`
		Paused  bool   `json:"Paused"`
	} `json:"State"`
	Config struct {
		Labels map[string]string `json:"Labels"`
		Image  string            `json:"Image"`
	} `json:"Config"`
	Image  string `json:"Image"`
	Mounts []struct {
		Type        string `json:"Type"`
		Name        string `json:"Name"`
		Source      string `json:"Source"`
		Destination string `json:"Destination"`
		RW          bool   `json:"RW"`
	} `json:"Mounts"`
	HostConfig      HostSettings `json:"HostConfig"`
	NetworkSettings struct {
		Networks map[string]json.RawMessage `json:"Networks"`
	} `json:"NetworkSettings"`
}

// ErrNotFound is a read of a container, volume or image that does not exist.
var ErrNotFound = errors.New("the resource does not exist")

// Inspect runs `inspect --type container <id>` and parses the one object. A
// container that does not exist returns ErrNotFound (the exit status is
// non-zero and `ps -a --filter id=` confirms its absence).
func (rt *Runtime) Inspect(ctx context.Context, id string) (*Container, error) {
	return rt.inspect(ctx, id, false)
}

// inspect is Inspect; listed is the case of LC-374, a container that a listing
// just named, where the answer of the engine that there is no such container is
// enough and no second listing is made.
func (rt *Runtime) inspect(ctx context.Context, id string, listed bool) (*Container, error) {
	if !ValidContainerID(id) {
		return nil, errors.New("not a full container ID")
	}
	out, err := rt.runtime(ctx, "inspect", "--type", "container", id)
	if err != nil {
		var exit *ExitError
		if errors.As(err, &exit) {
			if listed && exit.Code == 1 && strings.Contains(strings.ToLower(exit.Stderr), "no such container: "+id) {
				return nil, ErrNotFound
			}
			present, existsErr := rt.Exists(ctx, id)
			if existsErr == nil && !present {
				return nil, ErrNotFound
			}
		}
		return nil, err
	}
	var parsed []inspectJSON
	if err := json.Unmarshal([]byte(out.Stdout), &parsed); err != nil || len(parsed) != 1 {
		return nil, errors.New("the container inspection is not one JSON object")
	}
	item := parsed[0]
	if item.ID != id {
		return nil, errors.New("the container inspection names another ID")
	}
	created, err := time.Parse(time.RFC3339Nano, item.Created)
	if err != nil {
		return nil, errors.New("the container inspection has no creation time")
	}
	c := &Container{
		ID: item.ID, Name: item.Name, Created: created, Status: item.State.Status, Running: item.State.Running,
		Labels: item.Config.Labels, ConfigImage: item.Config.Image, Image: item.Image,
		Paused: item.State.Paused || item.State.Status == "paused", Host: item.HostConfig,
	}
	if c.Labels == nil {
		c.Labels = map[string]string{}
	}
	c.State = MapState(c.Status)
	for _, m := range item.Mounts {
		c.Mounts = append(c.Mounts, Mount{Type: m.Type, Name: m.Name, Source: m.Source, Destination: m.Destination, ReadWrite: m.RW})
	}
	for name := range item.NetworkSettings.Networks {
		c.Networks = append(c.Networks, name)
	}
	sort.Strings(c.Networks)
	return c, nil
}

// Image is the parsed `image inspect`.
type Image struct {
	ID           string
	RepoTags     []string
	Architecture string
	OS           string
	// User and Env are Config of the image, for LC-390 only: they are never
	// saved, logged or shown.
	User    string
	Env     []string
	OnBuild []string
}

// InspectImage runs `image inspect <reference>`; the reference is one of the
// imageName values of a build.
func (rt *Runtime) InspectImage(ctx context.Context, reference string) (*Image, error) {
	if reference == "" || strings.HasPrefix(reference, "-") {
		return nil, errors.New("not an image reference")
	}
	out, err := rt.runtime(ctx, "image", "inspect", reference)
	if err != nil {
		var exit *ExitError
		if errors.As(err, &exit) {
			return nil, ErrNotFound
		}
		return nil, err
	}
	var parsed []struct {
		ID           string   `json:"Id"`
		RepoTags     []string `json:"RepoTags"`
		Architecture string   `json:"Architecture"`
		OS           string   `json:"Os"`
		Config       struct {
			User    string   `json:"User"`
			Env     []string `json:"Env"`
			OnBuild []string `json:"OnBuild"`
		} `json:"Config"`
	}
	if json.Unmarshal([]byte(out.Stdout), &parsed) != nil || len(parsed) != 1 || !imageIDPattern.MatchString(parsed[0].ID) {
		return nil, errors.New("the image inspection is not one object with an image ID")
	}
	return &Image{ID: parsed[0].ID, RepoTags: parsed[0].RepoTags, Architecture: parsed[0].Architecture, OS: parsed[0].OS,
		User: parsed[0].Config.User, Env: parsed[0].Config.Env,
		OnBuild: parsed[0].Config.OnBuild}, nil
}

// Pull runs delegation.runtime.argv.pull, for LC-390 only.
func (rt *Runtime) Pull(ctx context.Context, reference string) error {
	if !formImage.MatchString(reference) {
		return errors.New("not an image reference")
	}
	_, err := rt.runtime(ctx, "pull", reference)
	return err
}

// ImageIDs runs delegation.runtime.argv.imageList: every image ID, sorted.
func (rt *Runtime) ImageIDs(ctx context.Context) ([]string, error) {
	out, err := rt.runtime(ctx, "image", "ls", "--no-trunc", "--format", "{{.ID}}")
	if err != nil {
		return nil, err
	}
	seen := map[string]bool{}
	var ids []string
	for _, line := range strings.Split(out.Stdout, "\n") {
		line = strings.TrimSpace(line)
		if imageIDPattern.MatchString(line) && !seen[line] {
			seen[line] = true
			ids = append(ids, line)
		}
	}
	sort.Strings(ids)
	return ids, nil
}

// Volume is the parsed `volume inspect`.
type Volume struct {
	Name       string
	Driver     string
	Options    map[string]string
	Labels     map[string]string
	Mountpoint string
}

// InspectVolume runs `volume inspect <name>`; nil, nil means the volume is
// absent (a non-zero exit whose message says no such volume).
func (rt *Runtime) InspectVolume(ctx context.Context, name string) (*Volume, error) {
	if !volumeNamePattern.MatchString(name) {
		return nil, errors.New("not an exact home volume name")
	}
	out, err := rt.runtime(ctx, "volume", "inspect", name)
	if err != nil {
		var exit *ExitError
		if errors.As(err, &exit) && strings.Contains(strings.ToLower(exit.Stderr), "no such volume") {
			return nil, nil
		}
		return nil, err
	}
	var parsed []struct {
		Name       string            `json:"Name"`
		Driver     string            `json:"Driver"`
		Options    map[string]string `json:"Options"`
		Labels     map[string]string `json:"Labels"`
		Mountpoint string            `json:"Mountpoint"`
	}
	if json.Unmarshal([]byte(out.Stdout), &parsed) != nil || len(parsed) != 1 || parsed[0].Name != name {
		return nil, errors.New("the volume inspection is not one object of the named volume")
	}
	p := parsed[0]
	return &Volume{Name: p.Name, Driver: p.Driver, Options: p.Options, Labels: p.Labels, Mountpoint: p.Mountpoint}, nil
}

var anyVolumePattern = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_.-]{0,254}$`)

// VolumeOptions runs `volume inspect <name>` of any volume and reports its
// driver and driver options.
func (rt *Runtime) VolumeOptions(ctx context.Context, name string) (driver string, options map[string]string, err error) {
	if !anyVolumePattern.MatchString(name) {
		return "", nil, errors.New("not a volume name")
	}
	out, err := rt.runtime(ctx, "volume", "inspect", name)
	if err != nil {
		var exit *ExitError
		if errors.As(err, &exit) && strings.Contains(strings.ToLower(exit.Stderr), "no such volume") {
			return "", nil, ErrNotFound
		}
		return "", nil, err
	}
	var parsed []struct {
		Name    string            `json:"Name"`
		Driver  string            `json:"Driver"`
		Options map[string]string `json:"Options"`
	}
	if json.Unmarshal([]byte(out.Stdout), &parsed) != nil || len(parsed) != 1 || parsed[0].Name != name {
		return "", nil, errors.New("the volume inspection is not one object of the named volume")
	}
	return parsed[0].Driver, parsed[0].Options, nil
}

// EnvSpec is the environment that a discovery looks for.
type EnvSpec struct {
	Root       string // canonical root
	ConfigPath string // canonical configuration path
	Compose    *Compose
	// RecordedIDs are the container IDs that records of this environment
	// list (LC-044, LC-350); they count as proven members.
	RecordedIDs map[string]bool
	// RecordedElsewhere reports whether a container is a member of another
	// recorded environment (LC-338).
	RecordedElsewhere func(id string) bool
}

// Discovery is the result of LC-041 and, for Compose, LC-337 and LC-338.
type Discovery struct {
	// Candidates are the containers that carry the labels of LC-041, by ID.
	Candidates []*Container
	// Members are the sidecars of a Compose environment (role sidecar, owned),
	// sorted by service name, then ID. Empty without exactly one primary.
	Members []*Container
	// Orphans are the other containers of the Compose project (owned false).
	Orphans []*Container
	// Shared is true where LC-338 makes the membership shared.
	Shared bool
	// SharedWith are the containers that make it shared (owned false).
	SharedWith []*Container
}

// Primary is the single candidate, nil where there are none or several.
func (d *Discovery) Primary() *Container {
	if len(d.Candidates) == 1 {
		return d.Candidates[0]
	}
	return nil
}

// State is the environment state: absent, the state of the primary, or
// ambiguous for several candidates or a shared membership.
func (d *Discovery) State() string {
	switch {
	case len(d.Candidates) > 1 || d.Shared:
		return StateAmbiguous
	case len(d.Candidates) == 0:
		return StateAbsent
	default:
		return d.Candidates[0].State
	}
}

// Err is the refusal that an operation needing the container gets (LC-042,
// LC-338): ambiguous_environment, or nil.
func (d *Discovery) Err() error {
	switch {
	case len(d.Candidates) > 1:
		return refuse(CodeAmbiguous, fmt.Sprintf("%d containers carry the labels of this environment; none is selected", len(d.Candidates)))
	case d.Shared:
		return refuse(CodeAmbiguous, "the Compose project is shared with another environment; no member is acted on")
	}
	return nil
}

// Signature identifies what a discovery saw: the IDs and states of the
// candidates and of the members, and whether the membership is shared. Two
// discoveries that differ in it are an identity_changed (LC-043).
func (d *Discovery) Signature() string { return d.SignatureIgnoring(nil) }

// SignatureIgnoring is Signature without the states of the named containers.
func (d *Discovery) SignatureIgnoring(ids map[string]bool) string {
	var parts []string
	add := func(kind string, list []*Container) {
		for _, c := range list {
			state := c.State
			if ids[c.ID] {
				state = ""
			}
			parts = append(parts, kind+":"+c.ID+":"+state)
		}
	}
	add("c", d.Candidates)
	add("m", d.Members)
	if d.Shared {
		parts = append(parts, "shared")
	}
	sum := sha256.Sum256([]byte(strings.Join(parts, "\n")))
	return hex.EncodeToString(sum[:])
}

// Discover runs LC-041: the discovery `ps`, then `inspect` of each ID in
// ascending order, keeping the candidates whose labels match. For a Compose
// definition with exactly one primary it lists the project (LC-337, LC-338)
// and inspects the containers that it has not inspected yet. A primary that
// lacks or contradicts the Compose labels is refused unsupported_definition
// naming the label (LC-349). Discovery reads only.
func (rt *Runtime) Discover(ctx context.Context, spec EnvSpec) (*Discovery, error) {
	cache := map[string]*Container{}
	inspect := func(id string) (*Container, error) {
		if c, ok := cache[id]; ok {
			return c, nil
		}
		c, err := rt.Inspect(ctx, id)
		if err != nil {
			return nil, err
		}
		cache[id] = c
		return c, nil
	}
	ids, err := rt.PsByLabel(ctx, LabelLocalFolder+"="+spec.Root)
	if err != nil {
		return nil, err
	}
	d := &Discovery{}
	for _, id := range ids {
		c, err := inspect(id)
		if errors.Is(err, ErrNotFound) {
			continue // removed between the listing and the inspection
		}
		if err != nil {
			return nil, err
		}
		if IsCandidate(c, spec.Root, spec.ConfigPath) {
			d.Candidates = append(d.Candidates, c)
		}
	}
	if spec.Compose == nil || len(d.Candidates) != 1 {
		return d, nil
	}
	primary := d.Candidates[0]
	if err := checkPrimaryLabels(spec.Compose, primary); err != nil {
		return nil, err
	}
	project, err := rt.PsByLabel(ctx, LabelComposeProj+"="+spec.Compose.ProjectName)
	if err != nil {
		return nil, err
	}
	for _, id := range project {
		if id == primary.ID {
			continue
		}
		c, err := inspect(id)
		if errors.Is(err, ErrNotFound) {
			continue
		}
		if err != nil {
			return nil, err
		}
		classify(d, spec, primary, c)
	}
	sort.SliceStable(d.Members, func(i, j int) bool {
		a, b := d.Members[i], d.Members[j]
		if sa, sb := a.Labels[LabelComposeSvc], b.Labels[LabelComposeSvc]; sa != sb {
			return sa < sb
		}
		return a.ID < b.ID
	})
	if spec.RecordedElsewhere != nil {
		for _, c := range append([]*Container{primary}, d.Members...) {
			if spec.RecordedElsewhere(c.ID) {
				d.Shared = true
				d.SharedWith = append(d.SharedWith, c)
			}
		}
	}
	return d, nil
}

// IsCandidate is the label rule of LC-041.
func IsCandidate(c *Container, root, configPath string) bool {
	if c.Labels[LabelLocalFolder] != root {
		return false
	}
	config, present := c.Labels[LabelConfigFile]
	return !present || config == configPath
}

func checkPrimaryLabels(compose *Compose, primary *Container) error {
	for _, label := range []string{LabelComposeProj, LabelComposeSvc} {
		if _, present := primary.Labels[label]; !present {
			return refuse(CodeUnsupportedDefinition, "the primary container lacks the label "+label)
		}
	}
	if primary.Labels[LabelComposeProj] != compose.ProjectName {
		return refuse(CodeUnsupportedDefinition, "the primary container carries another value of the label "+LabelComposeProj)
	}
	if primary.Labels[LabelComposeSvc] != compose.Service {
		return refuse(CodeUnsupportedDefinition, "the primary container carries another value of the label "+LabelComposeSvc)
	}
	return nil
}

// classify places one container of the Compose project (LC-337, LC-338).
func classify(d *Discovery, spec EnvSpec, primary, c *Container) {
	compose := spec.Compose
	foreignLabels := false
	if folder, ok := c.Labels[LabelLocalFolder]; ok && folder != spec.Root {
		foreignLabels = true
	}
	if config, ok := c.Labels[LabelConfigFile]; ok && config != spec.ConfigPath {
		foreignLabels = true
	}
	servesService := false
	for _, name := range compose.Services {
		if name == c.Labels[LabelComposeSvc] {
			servesService = true
		}
	}
	switch {
	case foreignLabels:
		d.Shared = true
		d.SharedWith = append(d.SharedWith, c)
	case compose.MemberLabels(c.Labels):
		d.Members = append(d.Members, c)
	case servesService && c.Labels[LabelComposeOneoff] != "True":
		// carries a service of this environment but fails the labels of LC-351
		d.Shared = true
		d.SharedWith = append(d.SharedWith, c)
	default:
		d.Orphans = append(d.Orphans, c)
	}
}

// PreUpCheck is LC-350: for a Compose environment without a primary, list the
// project and inspect every container; one that is not proven to belong to
// this environment is ambiguous_environment, before any build, up or stop. It
// returns the containers that are also members by their labels (LC-376).
func (rt *Runtime) PreUpCheck(ctx context.Context, spec EnvSpec) ([]*Container, error) {
	if spec.Compose == nil {
		return nil, nil
	}
	ids, err := rt.PsByLabel(ctx, LabelComposeProj+"="+spec.Compose.ProjectName)
	if err != nil {
		return nil, err
	}
	var members []*Container
	// Every listed ID is inspected, then an unproven one is refused (LC-350).
	unproven := false
	for _, id := range ids {
		c, err := rt.Inspect(ctx, id)
		if errors.Is(err, ErrNotFound) {
			continue
		}
		if err != nil {
			return nil, err
		}
		belongs := spec.RecordedIDs[id] || (IsCandidate(c, spec.Root, spec.ConfigPath) && c.Labels[LabelLocalFolder] == spec.Root && spec.Compose.MemberLabels(c.Labels))
		if !belongs {
			unproven = true
		}
		if spec.Compose.MemberLabels(c.Labels) {
			members = append(members, c)
		}
	}
	if unproven {
		return nil, refuse(CodeAmbiguous, "a container of the derived Compose project is not proven to belong to this environment")
	}
	sort.SliceStable(members, func(i, j int) bool { return members[i].Labels[LabelComposeSvc] < members[j].Labels[LabelComposeSvc] })
	return members, nil
}

// Recheck is LC-043 and LC-045 for one container named by the request: it
// inspects the full ID and requires that it exists and still carries the
// labels of the environment (or, for a Compose member, the labels of LC-351).
// The endpoint fingerprint is compared by Probe, once per operation.
func (rt *Runtime) Recheck(ctx context.Context, spec EnvSpec, id string, primary bool) (*Container, error) {
	c, err := rt.Inspect(ctx, id)
	if errors.Is(err, ErrNotFound) {
		return nil, refuse(CodeIdentityChanged, "the container of the request no longer exists")
	}
	if err != nil {
		return nil, err
	}
	ok := false
	switch {
	case primary:
		ok = IsCandidate(c, spec.Root, spec.ConfigPath)
		if ok && spec.Compose != nil {
			ok = spec.Compose.ProjectLabelIsPrimary(c.Labels)
		}
	case spec.Compose != nil:
		ok = spec.Compose.MemberLabels(c.Labels)
	}
	if !ok {
		return nil, refuse(CodeIdentityChanged, "the container of the request no longer carries the labels of this environment")
	}
	return c, nil
}
