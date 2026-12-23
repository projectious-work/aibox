package lifecycle

import (
	"errors"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
	"syscall"

	"github.com/projectious-work/aibox/internal/credentialdelivery"
	"github.com/projectious-work/aibox/internal/project"
)

// hostSource is one host path that the engine will receive from the
// definition: a bind source of any origin or a source of buildSources.
type hostSource struct {
	// path is the source after variable substitution, as written.
	path string
	// base resolves a relative path.
	base   string
	target string
	// build marks a source of a build secret or SSH forwarding.
	build bool
	// linksOnly marks a Dockerfile or build context: only the link rule
	// applies, it is no mount source.
	linksOnly bool
}

// lexical returns the absolute path as written; ok is false where the source
// holds a variable that aibox cannot resolve, or is empty.
func (s hostSource) lexical(home string) (string, bool) {
	path := s.path
	if path == "" || strings.Contains(path, "${") {
		return "", false
	}
	if path == "~" || strings.HasPrefix(path, "~/") {
		if home == "" {
			return "", false
		}
		path = home + path[1:]
	}
	return resolveAgainst(s.base, path), true
}

// sources collects the host paths and the refusals of mounts that aibox cannot
// read as the engine reads them.
type sources struct {
	// home is HOME of the child environment, which Compose puts for `~`.
	home string
	list []hostSource
	// refused is the first refusal that no approval can pass.
	refused *refusal
	// volumes are the named volumes that the mounts hold, with the host path
	// that a volume option binds, or "".
	volumes map[string]string
	// devices are the host paths that volume options bind.
	devices []string
	// env is environment.child, for composeVariables.
	env map[string]string
}

func (s *sources) refuse(message string) {
	if s.refused == nil {
		s.refused = refuse(CodeSensitiveRefused, message+", which no approval can allow")
	}
}

var mountKeyGroups = map[string]string{"type": "type", "source": "source", "src": "source",
	"target": "target", "dst": "target", "destination": "target"}

// unreadableString is unreadableMount for a mount string after substitution.
func unreadableString(text string) bool {
	if strings.ContainsAny(text, "\"\r\n") || strings.TrimSpace(text) != text {
		return true
	}
	seen := map[string]bool{}
	for _, field := range strings.Split(text, ",") {
		key, value, _ := strings.Cut(field, "=")
		lower := strings.ToLower(key)
		group, known := mountKeyGroups[lower]
		if key != lower && (known || lower == "readonly" || lower == "ro" || strings.HasPrefix(lower, "volume-") ||
			lower == "bind-propagation" || lower == "consistency") {
			return true
		}
		if group == "type" {
			if value != strings.ToLower(value) {
				return true
			}
		}
		if known {
			if seen[group] {
				return true
			}
			seen[group] = true
		}
	}
	return false
}

// unreadableObject is unreadableMount for a mount object after substitution.
func unreadableObject(object map[string]any) bool {
	for key, value := range object {
		lower := strings.ToLower(key)
		if lower != "type" && lower != "source" && lower != "target" {
			continue
		}
		if key != lower {
			return true
		}
		if text, ok := value.(string); ok {
			if strings.ContainsAny(text, ",\"\r\n") || lower == "type" && text != strings.ToLower(text) {
				return true
			}
		}
	}
	return false
}

// deviceOption returns the host path that a volume option binds, or "".
func deviceOption(option string) string {
	if path, ok := strings.CutPrefix(option, "device="); ok {
		return path
	}
	return ""
}

// enginePath is a device as the engine reads it: a relative one from its own
// folder, the root of the file system.
func enginePath(device string) string {
	return filepath.Join("/", device)
}

// mountString records the sources of one mount string that is already
// substituted.
func (s *sources) mountString(text, base string) {
	if unreadableString(text) {
		s.refuse("a mount of the definition cannot be read as the engine reads it")
	}
	parsed, ok := credentialdelivery.ParseMountString(text)
	if ok && parsed.Type == "volume" {
		s.volume(parsed.Source, "")
	}
	for _, field := range strings.Split(text, ",") {
		key, value, _ := strings.Cut(field, "=")
		switch strings.ToLower(strings.TrimSpace(key)) {
		case "volume-opt":
			if path := deviceOption(value); path != "" {
				if !filepath.IsAbs(path) && s.refused == nil {
					s.refused = refuse(CodeUnsupportedDefinition, "a mount of the definition binds a relative device, which nothing resolves")
				}
				path = enginePath(path)
				s.devices = append(s.devices, path)
				if ok {
					s.volume(parsed.Source, path)
				}
			}
		case "source", "src":
			// a string that no rule reads: every source in it is checked
			if !ok {
				s.bind(value, "", base)
			}
		}
	}
	if ok && parsed.Type == "bind" {
		s.bind(parsed.Source, parsed.Target, base)
	}
}

// mountElement records one element of mounts or workspaceMount.
func (s *sources) mountElement(element any, sub substitution, base string) {
	switch typed := element.(type) {
	case string:
		s.mountString(sub.apply(typed), base)
	case map[string]any:
		object, _ := sub.value(typed).(map[string]any)
		if unreadableObject(object) {
			s.refuse("a mount of the definition cannot be read as the engine reads it")
		}
		kind, _ := object["type"].(string)
		source, _ := object["source"].(string)
		target, _ := object["target"].(string)
		if kind == "volume" {
			s.volume(source, "")
		} else {
			s.bind(source, target, base)
		}
	}
}

// volume records a named volume of the definition.
func (s *sources) volume(name, device string) {
	if name == "" {
		return
	}
	if s.volumes == nil {
		s.volumes = map[string]string{}
	}
	if device != "" || s.volumes[name] == "" {
		s.volumes[name] = device
	}
}

// bind records a bind source and applies the rules of the runtime socket and
// the broad bind to it as written.
func (s *sources) bind(path, target, base string) {
	if path == "" {
		return
	}
	s.list = append(s.list, hostSource{path: path, target: target, base: base})
	if kind, refused := refusedMount(path, target); refused {
		s.refuse("the definition requests " + kind + ":sensitive")
	}
}

// runArgs records the mounts of runArgs.
func (s *sources) runArgs(elements []any, sub substitution, base string) {
	for _, flag := range credentialdelivery.RunArgsFlags(elements) {
		if !flag.HasValue {
			continue
		}
		value := sub.apply(flag.Value)
		switch flag.Name {
		case "--mount":
			s.mountString(value, base)
		case "--volume", "-v":
			switch m := credentialdelivery.ParseVolumeString(value); m.Type {
			case "bind":
				s.bind(m.Source, m.Target, base)
			case "volume":
				s.volume(m.Source, "")
			}
		}
	}
}

// secretFields parses the value of a --secret flag as buildx reads it.
func secretFields(value string) (map[string]string, bool) {
	if strings.ContainsAny(value, "\"\r\n") {
		return nil, false
	}
	fields := map[string]string{}
	for _, field := range strings.Split(value, ",") {
		key, one, found := strings.Cut(field, "=")
		key = strings.ToLower(key)
		if _, repeated := fields[key]; !found || repeated {
			return nil, false
		}
		fields[key] = one
	}
	_, src := fields["src"]
	_, long := fields["source"]
	return fields, !(src && long)
}

// buildOptions records the build secret and SSH sources of build.options
// (buildSources); a relative path is resolved against the root.
func (s *sources) buildOptions(elements []any, sub substitution, root string) {
	add := func(path string) {
		if path != "" {
			s.list = append(s.list, hostSource{path: path, base: root, build: true})
		}
	}
	for _, flag := range credentialdelivery.BuildOptionFlags(elements) {
		if !flag.HasValue {
			continue
		}
		value := sub.apply(flag.Value)
		switch flag.Name {
		case "--secret":
			fields, ok := secretFields(value)
			if !ok {
				s.refuse("a build secret of the definition cannot be read as the engine reads it")
				continue
			}
			path := fields["src"] + fields["source"]
			env, typedEnv := fields["env"], fields["type"] == "env"
			switch {
			case path != "" && typedEnv && env == "": // buildx reads it as a variable name
			case path != "":
				add(path)
			case env == "":
				if _, set := sub.env[fields["id"]]; !set {
					add(fields["id"])
				}
			}
		case "--ssh":
			if _, paths, found := strings.Cut(value, "="); found {
				for _, path := range strings.Split(paths, ",") {
					add(path)
				}
			}
		}
	}
}

// errLink is a source below the root that aibox does not follow.
var errLink = errors.New("the path is absent, has a link below the root or cannot be examined")

// belowRoot walks a path below the root and refuses a link in any component
// (LC-072). rel is "" where the path is the root or lies outside it.
func belowRoot(canonical, abs string) (rel string, absent bool, err error) {
	rel, inside := insideRoot(canonical, abs)
	if !inside || rel == "." {
		return "", false, nil
	}
	current := canonical
	for _, part := range strings.Split(rel, string(filepath.Separator)) {
		current = filepath.Join(current, part)
		info, err := os.Lstat(current)
		switch {
		// below a file, and with a name that is too long, nothing exists
		case errors.Is(err, fs.ErrNotExist), errors.Is(err, syscall.ENOTDIR), errors.Is(err, syscall.ENAMETOOLONG):
			return filepath.ToSlash(rel), true, errLink
		case err != nil:
			return filepath.ToSlash(rel), false, err
		case info.Mode()&fs.ModeSymlink != 0:
			return filepath.ToSlash(rel), false, errLink
		}
	}
	return filepath.ToSlash(rel), false, nil
}

// belowSameFolder is the path of abs below the outermost of its parents that
// is the same folder as the root, by file identity.
func belowSameFolder(canonical, abs string) (string, bool) {
	root, err := project.Host.Stat(canonical)
	if err != nil {
		return "", false
	}
	same := project.Host.SameFile
	if same == nil {
		same = os.SameFile
	}
	rel, found := "", false
	below := "."
	for current := abs; ; current = filepath.Dir(current) {
		if info, err := project.Host.Stat(current); err == nil && same(root, info) {
			rel, found = below, true
		}
		if current == filepath.Dir(current) {
			return rel, found
		}
		below = filepath.Join(filepath.Base(current), below)
	}
}

// checkBelowRoot applies LC-072 to one source that lies under the root in its
// written form. root and canonical are the two forms of the project root.
func checkBelowRoot(root, canonical, abs string) *refusal {
	if rel, inside := insideRoot(root, abs); inside && root != canonical {
		abs = filepath.Join(canonical, rel)
	}
	// another spelling of the root, or a link to it, leads below it too
	if _, inside := insideRoot(canonical, abs); !inside {
		if rel, ok := belowSameFolder(canonical, abs); ok {
			abs = filepath.Join(canonical, rel)
		}
	}
	rel, absent, err := belowRoot(canonical, abs)
	switch {
	case err == nil:
		return nil
	case absent:
		return refuse(CodeInvalidInput, "a source below the project root is absent and has to be created: "+visible(rel))
	case !errors.Is(err, errLink):
		return refuse(CodeInvalidInput, "a source below the project root cannot be examined: "+visible(rel))
	}
	return refuse(CodeInvalidInput, "a source below the project root is or passes through a symbolic link: "+visible(rel))
}
