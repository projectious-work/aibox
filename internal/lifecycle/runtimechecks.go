package lifecycle

import (
	"context"
	"errors"
	"slices"
	"strings"

	"github.com/projectious-work/aibox/internal/credentialdelivery"
	"github.com/projectious-work/aibox/internal/operation"
)

// expected is what a member of the environment may hold (expectedMounts).
type expected struct {
	sources map[string]bool // resolved bind sources
	volumes map[string]bool // accepted volume names
	gpu     bool
}

// expectedMounts collects the accepted mounts. container is the workspace
// folder in the container that the sources of the definition are read with.
func (f *flow) expectedMounts(container string) expected {
	def := f.def
	sub := def.sub.withFolder(container)
	found := sources{}
	d := *def
	d.sub, d.found = sub, found
	d.collectSources(f.configDir())
	out := expected{sources: map[string]bool{}, volumes: map[string]bool{}, gpu: def.wantsGPU()}
	all := append(append([]hostSource{}, d.found.list...), def.composeSources...)
	all = append(all, f.mergedSources...)
	for _, source := range all {
		if source.build || source.linksOnly {
			continue
		}
		if abs, ok := source.lexical(sub.env["HOME"]); ok {
			out.sources[resolvedPath(abs)] = true
		}
	}
	// the engine reports the name that the pinned CLI substitutes
	id := DevcontainerID(f.root, f.config)
	hold := func(name string) { out.volumes[strings.ReplaceAll(name, "${devcontainerId}", id)] = true }
	for _, names := range []map[string]string{f.mergedVolumes, def.volumeNames(), d.volumeNames()} {
		for name := range names {
			hold(name)
		}
	}
	return out
}

// forbidden is forbiddenRuntime: the name of the first property of a member
// that no approval allows, or "".
func forbidden(c *Container, members []*Container, gpu bool) string {
	h := c.Host
	namespace := func(value string) bool {
		if value == "host" {
			return true
		}
		id, ok := strings.CutPrefix(value, "container:")
		return ok && !slices.ContainsFunc(members, func(m *Container) bool { return m.ID == id })
	}
	switch {
	case h.Privileged:
		return "Privileged"
	case namespace(h.PidMode):
		return "PidMode"
	case namespace(h.IpcMode):
		return "IpcMode"
	case namespace(h.UTSMode):
		return "UTSMode"
	case namespace(h.UsernsMode):
		return "UsernsMode"
	case namespace(h.NetworkMode):
		return "NetworkMode"
	case len(h.CapAdd) > 0:
		return "CapAdd"
	case len(h.SecurityOpt) > 0:
		return "SecurityOpt"
	case len(h.DeviceCgroupRules) > 0:
		return "DeviceCgroupRules"
	case len(h.VolumesFrom) > 0:
		return "VolumesFrom"
	case len(h.Devices) > 0:
		return "Devices"
	case len(h.DeviceRequests) > 0 && !gpu:
		return "DeviceRequests"
	}
	return ""
}

var errMount = errors.New("a mount is not expected")

// checkMount applies LC-072, LC-366 and expectedMounts to one mount that the
// engine reports.
func (f *flow) checkMount(ctx context.Context, m Mount, want expected) error {
	switch m.Type {
	case "tmpfs":
		return nil
	case "bind":
		if r := checkBelowRoot(f.root, f.root, m.Source); r != nil {
			return r
		}
		if f.protected().meets(m.Source) {
			return errMount
		}
		if _, refused := credentialdelivery.RefusedMount(resolvedPath(m.Source), m.Destination); refused {
			return errMount
		}
		if !want.sources[resolvedPath(m.Source)] {
			return errMount
		}
		return nil
	case "volume":
		if want.volumes[m.Name] {
			return nil
		}
		driver, options, err := f.rt.VolumeOptions(ctx, m.Name)
		if err != nil {
			return err
		}
		if driver != "local" || len(options) > 0 {
			return errMount
		}
		return nil
	}
	return errMount
}

// memberViolation checks one member and names what it holds: a property of
// forbiddenRuntime or the target of a mount that is not expected.
func (f *flow) memberViolation(ctx context.Context, c *Container, members []*Container, want expected) (property, target string, err error) {
	if property = forbidden(c, members, want.gpu); property != "" {
		return property, "", nil
	}
	for _, m := range c.Mounts {
		err := f.checkMount(ctx, m, want)
		var link *refusal
		if errors.Is(err, errMount) || errors.As(err, &link) {
			target = visible(m.Destination)
			if target == "" {
				target = "an unnamed target"
			}
			if link != nil {
				return "", target, link
			}
			return "", target, nil
		}
		if err != nil {
			return "", "", err
		}
	}
	return "", "", nil
}

// after puts a further sentence behind a message, where there is one.
func after(sentence string) string {
	if sentence == "" {
		return ""
	}
	return " " + sentence
}

// checkStopped is LC-365: no stopped member is started that holds what
// aibox would not create.
func (f *flow) checkStopped() error {
	members := f.members()
	want := f.expectedMounts(placeholderFolder)
	for _, c := range members {
		if c.Running || c.Paused {
			continue
		}
		property, target, err := f.memberViolation(f.ctx, c, members, want)
		detail := func() string { return after(violationDetail(f.s.cfg.Redactor, c, want, property, target)) }
		var link *refusal
		switch {
		case f.ctx.Err() != nil:
			return f.ctx.Err()
		case errors.As(err, &link):
			return refuse(link.code, "a stopped container mounts a source at "+target+" that is absent or has a symbolic link below the project root; run `aibox rebuild`")
		case err != nil:
			return refuse(CodeInternal, "a volume of a stopped container cannot be inspected")
		case property != "":
			return refuse(CodeSensitiveRefused, "a stopped container holds "+property+", which aibox does not start; run `aibox rebuild`."+detail())
		case target != "":
			return refuse(CodeSensitiveRefused, "a stopped container holds a mount at "+target+" that the definition does not allow; run `aibox rebuild`."+detail())
		}
	}
	return nil
}

// runningWriter is LC-371: no member that can write the root runs while up
// runs.
func (f *flow) runningWriter() error {
	var writers []*Container
	for _, c := range f.members() {
		if !c.Running || c.Paused {
			continue
		}
		writes, err := f.memberWrites(f.ctx, c)
		if f.ctx.Err() != nil {
			return f.ctx.Err()
		}
		if err != nil {
			return refuse(CodeUnsupportedState, "a volume of a running container cannot be inspected: "+c.ID)
		}
		if writes {
			writers = append(writers, c)
		}
	}
	if len(writers) == 0 {
		return nil
	}
	message := "a running container of this environment can write the project; stop it first: "
	if f.disc.Primary() != nil {
		message += "`aibox stop`"
	} else if id := recordedPrimary(f.records); id != "" {
		message += "`aibox stop --resource-id " + id + "`"
	} else {
		var commands []string
		for _, c := range writers {
			commands = append(commands, "`"+f.tools.Runtime+" stop "+c.ID+"`")
		}
		message += strings.Join(commands, ", ")
	}
	return refuse(CodeUnsupportedState, message)
}

// recordedPrimary is nextStep.recordedPrimary: the container of role primary in
// the latest record of this environment that lists one.
func recordedPrimary(records []operation.OperationRecord) string {
	for i := len(records) - 1; i >= 0; i-- {
		for _, resource := range records[i].Resources {
			if resource.Kind == "container" && resource.Role == "primary" && ValidContainerID(resource.ID) {
				return resource.ID
			}
		}
	}
	return ""
}
