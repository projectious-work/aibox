package lifecycle

// permittedForms is the one place for the closed forms of the values that the
// pinned CLI writes unquoted into its generated Compose file or a command line
// (containerUser, remoteUser, the names of containerEnv, mounts, the
// entrypoint of a Feature). It is given the members of the definition and,
// after read-configuration, those of mergedConfiguration. The grammar is that
// of environment-lifecycle@v4, which is not final: nothing is refused yet.
func permittedForms(map[string]any) *refusal { return nil }
