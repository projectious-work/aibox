package credentialdelivery

import "github.com/projectious-work/aibox/internal/contract"

// ValueClass is the class (sensitive or ordinary) that the environment-value
// rules (envRules) give to the pair of a variable name and a literal value.
// The lifecycle classifier of Compose services uses it for environment and
// build-argument entries, so that no second classifier exists.
func ValueClass(name, value string) string { return classOf(name, value) }

// ValueForm is the source form of a literal value: variable_reference where
// it names a host variable, else literal.
func ValueForm(value string) string { return valueForm(value) }

// PathForm is the source form of a path.
func PathForm(path string) string { return pathForm(path) }

// MountEntry classifies one mount string of the grammar of the `mounts`
// member (type=bind|volume,source=...,target=...[,readonly]) with mountRules
// 1 to 7 and returns the entry (kind, class, source form, target, access).
// A string that no rule accepts gives the unrecognized entry. The Compose
// classifier of the lifecycle operations synthesizes such a string for every
// Compose volume, so that no second mount classifier exists.
func MountEntry(mountString string) contract.CredentialEntry {
	c := &classifier{out: []contract.CredentialEntry{}}
	c.mountEntry(parseMount(mountString), "", "mounts", "")
	return c.out[0]
}

// Mount is one mount request as aibox reads it: what the engine receives.
type Mount struct {
	Type, Source, Target string
	ReadOnly             bool
}

// ParseMountString reads the mount string grammar of mounts and --mount; ok is
// false where no rule accepts the string.
func ParseMountString(text string) (Mount, bool) {
	return exported(parseMount(text))
}

// ParseVolumeString reads the SRC:DST[:OPTS] grammar of -v and --volume.
func ParseVolumeString(text string) Mount {
	m, _ := exported(parseVolume(text))
	return m
}

func exported(m *mount) (Mount, bool) {
	if m == nil {
		return Mount{}, false
	}
	return Mount{Type: m.kind, Source: m.source, Target: m.target, ReadOnly: m.readOnly}, true
}

// Flag is one flag of runArgs or build.options with its value.
type Flag struct {
	Name, Value string
	HasValue    bool
}

// RunArgsFlags tokenizes runArgs exactly as the classifier does; elements
// that are not strings are empty strings here and flags without a value.
func RunArgsFlags(elements []any) []Flag { return flagsOf(elements, runArgsValued) }

// BuildOptionFlags tokenizes build.options exactly as the classifier does.
func BuildOptionFlags(elements []any) []Flag { return flagsOf(elements, buildValued) }

func flagsOf(elements []any, valued map[string]bool) []Flag {
	items := make([]node, len(elements))
	for index, element := range elements {
		if text, ok := element.(string); ok {
			items[index] = node{kind: stringNode, text: text}
		}
	}
	var out []Flag
	for _, token := range tokenize(items, valued) {
		if token.flag != "" {
			out = append(out, Flag{Name: token.flag, Value: token.value, HasValue: token.hasValue})
		}
	}
	return out
}

// RefusedMount applies the rules that no approval can pass to a resolved host
// path and its target: the runtime socket and the broad bind (mountRules 2
// and 5).
func RefusedMount(source, target string) (kind string, refused bool) {
	switch {
	case socketPattern.MatchString(lastSegment(source)) || socketPattern.MatchString(lastSegment(target)):
		return "runtime_socket_mount", true
	case broad(source):
		return "broad_bind_mount", true
	}
	return "", false
}
