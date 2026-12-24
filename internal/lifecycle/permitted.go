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
	// ecmaSpaces is what \s matches in the patterns of the CLI
	ecmaSpaces = `\t\n\v\f\r \x{a0}\x{1680}\x{2000}-\x{200a}\x{2028}\x{2029}\x{202f}\x{205f}\x{3000}\x{feff}`
	// pathCharacters are what a path of a mount may hold that the CLI writes
	// unquoted into a Compose file; a space only where it is not the last one
	pathCharacters = `\p{L}\p{M}\p{N}\p{So}\p{Pd}\p{Pi}\p{Pf}._/+@%~()\[\]{}!&'`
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
	formEnvValue = regexp.MustCompile(`^[^\x00-\x08\x0b-\x1f\x7f-\x{9f}\x{2028}\x{2029}]*$`)
	formTarget   = regexp.MustCompile(`^[A-Za-z0-9_.-]+$`)
	// The CLI copies the whole line that its pattern finds, so the comment too
	// has a closed set of characters: U+0085, which is none of the line ends
	// of the CLI, ends a line for Compose.
	formVersionLine = regexp.MustCompile(`^version:[ \t]*("[A-Za-z0-9._-]*"|'[A-Za-z0-9._-]*'|[A-Za-z0-9._-]*)[ \t]*` +
		`(#[\t\x20-\x7e\x{a0}-\x{2027}\x{202a}-\x{10ffff}]*)?$`)
	versionLine     = regexp.MustCompile(`^[` + ecmaSpaces + `]*version:`)
	formVolume      = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_.-]+$`)
	formPath        = regexp.MustCompile(`^/([^:$#,="\\` + controls + `]*[^:$#,="\\` + spaces + controls + `])?$`)
	formComposePath = regexp.MustCompile(`^/([` + pathCharacters + ` ]*[` + pathCharacters + `])?$`)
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
	path := formPath
	if compose {
		path = formComposePath // unquoted in the file of `up`
	}
	if !path.MatchString(fields["target"]) {
		return false
	}
	switch kind {
	case "bind":
		return sourced && path.MatchString(source)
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
	written := []map[string]any{d.native}
	for _, feature := range d.features {
		written = append(written, feature.written)
	}
	for _, members := range written {
		if refusal := permittedForms(asMap(sub.value(members)), compose); refusal != nil {
			return namingVariables(refusal, members, sub, compose)
		}
	}
	return nil
}

// namingVariables adds to the refusal of a value the variables that it reads
// and that environment.child does not hold, by name and never by value
// (LC-389).
func namingVariables(refused *refusal, members map[string]any, sub substitution, compose bool) *refusal {
	var names []string
	for member, value := range members {
		var values []any
		switch typed := value.(type) {
		case []any:
			for i := 0; i < len(typed); i++ {
				// the flag and its mount are one value
				if member == "runArgs" && typed[i] == "--mount" && i+1 < len(typed) {
					values = append(values, []any{typed[i], typed[i+1]})
					i++
					continue
				}
				values = append(values, []any{typed[i]})
			}
		case map[string]any:
			if member == "containerEnv" {
				for name, entry := range typed {
					values = append(values, map[string]any{name: entry})
				}
			} else {
				values = append(values, typed)
			}
		default:
			values = append(values, typed)
		}
		for _, one := range values {
			if permittedForms(map[string]any{member: sub.value(one)}, compose) != nil {
				names = append(names, unpassedNames(one, sub.env)...)
			}
		}
	}
	if names = sortedUnique(names); len(names) == 0 {
		return refused
	}
	what := "the variable " + visible(names[0]) + ", which is"
	if len(names) > 1 {
		shown := make([]string, len(names))
		for i, name := range names {
			shown[i] = visible(name)
		}
		what = "the variables " + strings.Join(shown, ", ") + ", which are"
	}
	return refuse(refused.code, refused.message+"; the value reads "+what+
		" not passed on to the Dev Container CLI: the page approval.md of the lifecycle documentation lists the variables that are passed on")
}

// unpassedNames are the NAME of every ${localEnv:NAME} and ${env:NAME} in the
// strings of value that env does not hold.
func unpassedNames(value any, env map[string]string) []string {
	var names []string
	switch typed := value.(type) {
	case string:
		for _, found := range variablePattern.FindAllString(typed, -1) {
			parts := strings.Split(found[2:len(found)-1], ":")
			if len(parts) < 2 || parts[0] != "env" && parts[0] != "localEnv" {
				continue
			}
			if _, passed := env[parts[1]]; !passed {
				names = append(names, parts[1])
			}
		}
	case []any:
		for _, item := range typed {
			names = append(names, unpassedNames(item, env)...)
		}
	case map[string]any:
		for _, item := range typed {
			names = append(names, unpassedNames(item, env)...)
		}
	}
	return names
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
