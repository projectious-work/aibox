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
