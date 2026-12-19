package review

import (
	"sort"
	"strings"
)

// ConfigEntry is one value that git reports for the repository after includes (git config --list --show-scope).
type ConfigEntry struct{ Scope, Key, Value string }

var denyExact = setOf("core.sshcommand", "core.gitproxy", "core.askpass", "core.alternaterefscommand", "protocol.allow")

// DeniedKey is the closed list of tasks.repositoryDenylist: true where a local or worktree value of key can start a
// program, or hand a credential to something the repository chose, during a fetch.
func DeniedKey(key, value string) bool {
	k := strings.ToLower(key)
	parts := strings.Split(k, ".")
	if denyExact[k] {
		return true
	}
	last := parts[len(parts)-1]
	if parts[0] == "credential" && last == "helper" {
		return value != ""
	}
	if parts[0] == "remote" && len(parts) >= 3 && (last == "uploadpack" || last == "vcs") {
		return true
	}
	if parts[0] == "protocol" && last == "allow" {
		return true
	}
	if parts[0] == "http" && (last == "cookiefile" || last == "savecookies") {
		return true // curl reads the file the repository names and writes cookies to it
	}
	return false
}

// DisplayKey names a key without a value: section and variable in lower case, the subsection in its own case with the
// userinfo and the query of a URL redacted (RV-023, RV-053).
func DisplayKey(key string) string {
	parts := strings.Split(key, ".")
	if len(parts) >= 3 {
		return strings.ToLower(parts[0]) + "." + RedactURLs(strings.Join(parts[1:len(parts)-1], ".")) + "." + strings.ToLower(parts[len(parts)-1])
	}
	return strings.ToLower(key)
}

// RepoConfigReport is RV-023 and RV-024: the denied keys (names only) of local and worktree scope and the filter drivers
// that local scope defines.
type RepoConfigReport struct {
	UnsafeKeys    []string `json:"unsafeKeys"`
	FilterDrivers []string `json:"filterDrivers"`
}

// ReportRepositoryConfig computes the report of the entries of a repository.
func ReportRepositoryConfig(entries []ConfigEntry) RepoConfigReport {
	unsafe, drivers := map[string]bool{}, map[string]bool{}
	for _, e := range entries {
		if e.Scope != "local" && e.Scope != "worktree" {
			continue
		}
		if DeniedKey(e.Key, e.Value) {
			unsafe[DisplayKey(e.Key)] = true
		}
		k := strings.ToLower(e.Key)
		parts := strings.Split(k, ".")
		if parts[0] == "filter" && len(parts) >= 3 {
			switch parts[len(parts)-1] {
			case "clean", "smudge", "process":
				// the subsection keeps its own case
				orig := strings.Split(e.Key, ".")
				drivers[strings.Join(orig[1:len(orig)-1], ".")] = true
			}
		}
	}
	rep := RepoConfigReport{UnsafeKeys: []string{}, FilterDrivers: []string{}}
	for k := range unsafe {
		rep.UnsafeKeys = append(rep.UnsafeKeys, k)
	}
	for k := range drivers {
		rep.FilterDrivers = append(rep.FilterDrivers, k)
	}
	sort.Strings(rep.UnsafeKeys)
	sort.Strings(rep.FilterDrivers)
	return rep
}

// ParseConfigList reads the output of `git config --list --show-scope --includes -z`: scope NUL key LF value NUL, repeated
// (a key without a value has no LF).
func ParseConfigList(out []byte) []ConfigEntry {
	toks := strings.Split(string(out), "\x00")
	var entries []ConfigEntry
	for i := 0; i+1 < len(toks); i += 2 {
		key, value, _ := strings.Cut(toks[i+1], "\n")
		entries = append(entries, ConfigEntry{Scope: toks[i], Key: key, Value: value})
	}
	return entries
}
