package lifecycle

import (
	"regexp"
	"strings"
)

// The closed forms of writtenValues (LC-389): the values that the pinned CLI
// writes into a Compose file that it generates, or into an argument of the
// runtime. This is the one place for them, for the definition, the metadata of
// a local Feature, the Compose files and mergedConfiguration.
const (
	controls = `\x00-\x1f\x7f-\x{9f}\x{2028}\x{2029}`
	// spaces are what ECMAScript calls white space beside the controls
	spaces = `\s\p{Z}\x{feff}`
)

var (
	formUser        = regexp.MustCompile(`^([A-Za-z0-9_][A-Za-z0-9_.-]*(:[A-Za-z0-9_][A-Za-z0-9_.-]*)?)?$`)
	formEnvName     = regexp.MustCompile(`^[A-Za-z_][A-Za-z0-9_.-]*$`)
	formText        = regexp.MustCompile(`^[^` + controls + `]*$`)
	formCapability  = regexp.MustCompile(`^[A-Za-z0-9_]+$`)
	formSecurityOpt = regexp.MustCompile(`^[A-Za-z][A-Za-z0-9_-]*([=:][A-Za-z0-9_./-]+){0,2}$`)
	formEntrypoint  = regexp.MustCompile(`^[^"\\$` + controls + `]*$`)
	formFolder      = regexp.MustCompile(`^/[^` + controls + `]*$`)
	formRoot        = regexp.MustCompile(`^[^"` + controls + `]*$`)
	formService     = regexp.MustCompile(`^[A-Za-z0-9._-]+$`)
	formImage       = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._/:@-]*$`)
	// a tab and a line feed are allowed in a value of containerEnv
	formEnvValue    = regexp.MustCompile(`^[^\x00-\x08\x0b-\x1f\x7f-\x{9f}\x{2028}\x{2029}]*$`)
	formTarget      = regexp.MustCompile(`^[A-Za-z0-9_.-]+$`)
	formVersionLine = regexp.MustCompile(`^\s*version:[ \t]*("[A-Za-z0-9._-]*"|'[A-Za-z0-9._-]*'|[A-Za-z0-9._-]*)[ \t]*(#.*)?$`)
	versionLine     = regexp.MustCompile(`^\s*version:`)
	formVolume      = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_.-]+$`)
	formPath        = regexp.MustCompile(`^/([^:$#,="\\` + controls + `]*[^:$#,="\\` + spaces + controls + `])?$`)
)

// mountKeys are writtenValues.mount.keys, each with the field that it sets.
var mountKeys = map[string]string{
	"type": "type", "source": "source", "src": "source", "target": "target", "dst": "target", "destination": "target",
	"external": "external", "readonly": "readonly", "ro": "readonly", "consistency": "consistency",
	"bind-propagation": "bind-propagation", "volume-driver": "volume-driver", "volume-nocopy": "volume-nocopy",
	"volume-subpath": "volume-subpath", "tmpfs-size": "tmpfs-size", "tmpfs-mode": "tmpfs-mode",
}

func unwritable(member string) *refusal {
	return refuse(CodeUnsupportedDefinition, member+" has not the permitted form for a value that the Dev Container CLI writes into a generated file or a command line")
}

// permittedForms checks the members that are present in members, whose
// variables are substituted; compose says that the definition has
// dockerComposeFile. An absent member, and null, is no value.
func permittedForms(members map[string]any, compose bool) *refusal {
	text := func(value any, form *regexp.Regexp) bool {
		s, ok := value.(string)
		return ok && form.MatchString(s)
	}
	each := func(member string, form *regexp.Regexp) *refusal {
		value := members[member]
		if value == nil {
			return nil
		}
		list, ok := value.([]any)
		if !ok {
			return unwritable(member)
		}
		for _, element := range list {
			if element != nil && !text(element, form) {
				return unwritable(member)
			}
		}
		return nil
	}
	one := func(member string, form *regexp.Regexp) *refusal {
		if value := members[member]; value != nil && !text(value, form) {
			return unwritable(member)
		}
		return nil
	}
	checks := []*refusal{
		one("containerUser", formUser), one("remoteUser", formUser), one("entrypoint", formEntrypoint),
		one("workspaceFolder", formFolder), each("entrypoints", formEntrypoint), each("capAdd", formCapability),
		each("securityOpt", formSecurityOpt), each("runArgs", formText),
	}
	if compose {
		checks = append(checks, one("service", formService), each("runServices", formService))
	}
	for _, refusal := range checks {
		if refusal != nil {
			return refusal
		}
	}
	if value := members["containerEnv"]; value != nil {
		env, ok := value.(map[string]any)
		if !ok {
			return unwritable("containerEnv")
		}
		for name, entry := range env {
			if !formEnvName.MatchString(name) || !text(entry, formEnvValue) {
				return unwritable("containerEnv")
			}
		}
	}
	ports := []any{members["appPort"]}
	if list, ok := members["appPort"].([]any); ok {
		ports = list
	}
	for _, port := range ports {
		switch port.(type) {
		case nil, float64:
		default:
			if !text(port, formText) {
				return unwritable("appPort")
			}
		}
	}
	if value := members["mounts"]; value != nil {
		list, ok := value.([]any)
		if !ok {
			return unwritable("mounts")
		}
		for _, element := range list {
			if !permittedMount(element, compose) {
				return unwritable("mounts")
			}
		}
	}
	if value := members["workspaceMount"]; !compose && value != nil && value != "" && !permittedMount(value, compose) {
		return unwritable("workspaceMount")
	}
	args := asList(members["runArgs"])
	for i, arg := range args {
		word, _ := arg.(string)
		mount, found := strings.CutPrefix(word, "--mount=")
		if word == "--mount" && i+1 < len(args) {
			mount, found = args[i+1].(string)
		}
		if found && !permittedMount(mount, compose) {
			return unwritable("runArgs")
		}
	}
	return nil
}

// permittedMount is writtenValues.mount for one mount, a string or an object.
func permittedMount(element any, compose bool) bool {
	fields := map[string]string{}
	switch typed := element.(type) {
	case string:
		for _, part := range strings.Split(typed, ",") {
			key, value, pair := strings.Cut(part, "=")
			field, known := mountKeys[key]
			if !pair {
				known = field == "readonly"
			} else if value == "" || strings.Contains(value, "=") {
				return false
			}
			if _, twice := fields[field]; !known || twice || compose && field == "readonly" {
				return false
			}
			fields[field] = value
		}
	case map[string]any:
		for key, value := range typed {
			switch key {
			case "type", "source", "target":
				s, ok := value.(string)
				if !ok {
					return false
				}
				fields[key] = s
			case "external":
				if _, ok := value.(bool); !ok {
					return false
				}
			default:
				return false
			}
		}
	default:
		return false
	}
	kind, typed := fields["type"]
	if !typed {
		kind = "volume"
	}
	source, sourced := fields["source"]
	if !formPath.MatchString(fields["target"]) {
		return false
	}
	switch kind {
	case "bind":
		return sourced && formPath.MatchString(source)
	case "volume":
		return !sourced || formVolume.MatchString(source)
	case "tmpfs":
		return !sourced
	}
	return false
}

// permitted checks the definition and the metadata of its local Features
// (LC-389); the Compose files are checked while they are read.
func (d *Definition) permitted() *refusal {
	compose := d.Compose != nil
	sub := d.sub.withFolder(d.workspaceFolder())
	sub.id = DevcontainerID(d.Root, d.ConfigPath)
	if !compose && !formRoot.MatchString(d.Root) {
		return unwritable("the path of the project root")
	}
	if compose && d.Compose.unwritable != nil {
		return d.Compose.unwritable
	}
	if refusal := permittedForms(asMap(sub.value(d.native)), compose); refusal != nil {
		return refusal
	}
	for _, feature := range d.features {
		if refusal := permittedForms(asMap(sub.value(feature.written)), compose); refusal != nil {
			return refusal
		}
	}
	return nil
}

// workspaceFolder is the folder that the pinned CLI reports for the
// definition (metadata.configurationComparison.workspaceFolder).
func (d *Definition) workspaceFolder() string {
	if folder, ok := d.native["workspaceFolder"].(string); ok {
		return d.sub.withFolder("").apply(folder)
	}
	if d.native["dockerComposeFile"] != nil {
		return "/"
	}
	return "/workspaces/" + baseName(d.Root)
}
