package review

import (
	"sort"
	"strconv"
	"strings"
)

// ConfigEntry is one value that git reports for the repository after includes (git config --list --show-scope). NoValue is
// true for a key that is written without a value (git reads it as true).
type ConfigEntry struct {
	Scope, Key, Value string
	NoValue           bool
}

var denyExact = setOf("core.sshcommand", "core.gitproxy", "core.askpass", "core.alternaterefscommand", "protocol.allow")

// denyHTTP are the variables of http.<var> and http.<url>.<var> by which a repository can start a program, receive the
// credential of the user or weaken its protection (tasks.prFetch.otherSettings.credentialSettings).
var denyHTTP = setOf("cookiefile", "savecookies", "sslcainfo", "sslcapath", "sslcert", "sslkey", "sslbackend", "sslcertpasswordprotected",
	"sslversion", "sslcipherlist", "curloptresolve", "proxy", "proxyauthmethod", "delegation", "proactiveauth", "emptyauth")

// FalseLike reports whether git reads value as false (an empty value, false, no, off or a number that is zero).
func FalseLike(value string) bool {
	v := strings.ToLower(strings.TrimSpace(value))
	switch v {
	case "false", "no", "off", "":
		return true
	}
	if n, err := strconv.ParseInt(v, 0, 64); err == nil {
		return n == 0
	}
	return false
}

// DeniedKey is the closed list of tasks.repositoryDenylist: true where a local or worktree value of key can start a
// program, or hand a credential to something the repository chose, or weaken its protection, during a fetch.
func DeniedKey(e ConfigEntry) bool {
	k := strings.ToLower(e.Key)
	parts := strings.Split(k, ".")
	if denyExact[k] {
		return true
	}
	last := parts[len(parts)-1]
	if parts[0] == "credential" && len(parts) >= 2 {
		return true
	}
	if parts[0] == "remote" && len(parts) >= 3 && (last == "uploadpack" || last == "vcs" || last == "proxy" || last == "proxyauthmethod") {
		return true
	}
	if parts[0] == "protocol" && last == "allow" {
		return true
	}
	if parts[0] == "http" && len(parts) >= 2 {
		if denyHTTP[last] || strings.HasPrefix(last, "proxyssl") {
			return true
		}
		if last == "sslverify" {
			return !e.NoValue && FalseLike(e.Value)
		}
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
		if DeniedKey(e) {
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
		key, value, has := strings.Cut(toks[i+1], "\n")
		entries = append(entries, ConfigEntry{Scope: toks[i], Key: key, Value: value, NoValue: !has})
	}
	return entries
}
