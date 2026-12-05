package credentialdelivery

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
