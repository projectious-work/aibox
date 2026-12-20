package review

import (
	"sort"
	"strings"
)

// TokenVariables, AskpassNames and the category order of credentials.* in interfaces.json.
var (
	TokenVariables = []string{"GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN"}
	AskpassNames   = []string{"GIT_ASKPASS", "SSH_ASKPASS", "core.askPass"}
	categoryOrder  = []string{"env_token_variable", "gh_hosts_file", "ssh_agent_socket", "ssh_key_file", "git_credential_helper", "askpass", "netrc_file",
		"git_credentials_file", "remote_url_userinfo"}
)

// CredentialState is what the probes found (the state of fixtures/credentials/cases.json): names of the variables that are
// set and not empty, the fixed names of the credential files that exist, whether SSH_AUTH_SOCK is a socket, the values of
// credential.*helper (held in memory only), whether core.askPass is set, and the values of remote.*.url (in memory only).
type CredentialState struct {
	Env        []string `json:"env"`
	Files      []string `json:"files"`
	Socket     bool     `json:"socket"`
	Helpers    []string `json:"helpers"`
	AskpassCfg bool     `json:"askpassConfig"`
	Remotes    []string `json:"remotes"`
}

// Credential is one visible category.
type Credential struct {
	Category string   `json:"category"`
	Names    []string `json:"names,omitempty"`
	Helpers  []string `json:"helpers,omitempty"`
}

// CredentialReport is credentials.falseMeans: yes where a known category is visible, unknown otherwise, never no.
type CredentialReport struct {
	NetworkWritePossible string       `json:"networkWritePossible"`
	ScopeVerified        bool         `json:"scopeVerified"`
	Credentials          []Credential `json:"credentials"`
}

// HelperName is the kind of a credential helper value: gh, store, cache, osxkeychain, manager, libsecret or other.
func HelperName(value string) string {
	v := strings.TrimSpace(value)
	if v == "" {
		return "other"
	}
	if strings.HasPrefix(v, "!") {
		if ghAuthHelperRe.MatchString(v) {
			return "gh"
		}
		return "other"
	}
	first := strings.Fields(v)[0]
	switch first {
	case "store", "cache", "osxkeychain", "manager", "libsecret":
		return first
	}
	return "other"
}

func contains(list []string, v string) bool {
	for _, x := range list {
		if x == v {
			return true
		}
	}
	return false
}

// BuildCredentialReport is RV-045.
func BuildCredentialReport(s CredentialState) CredentialReport {
	cats := []Credential{}
	var names []string
	for _, n := range TokenVariables {
		if contains(s.Env, n) {
			names = append(names, n)
		}
	}
	if len(names) > 0 {
		cats = append(cats, Credential{Category: "env_token_variable", Names: names})
	}
	if contains(s.Files, "gh_hosts_file") {
		cats = append(cats, Credential{Category: "gh_hosts_file"})
	}
	if s.Socket {
		cats = append(cats, Credential{Category: "ssh_agent_socket"})
	}
	if contains(s.Files, "ssh_key_file") {
		cats = append(cats, Credential{Category: "ssh_key_file"})
	}
	seen := map[string]bool{}
	var helpers []string
	for _, h := range s.Helpers {
		n := HelperName(h)
		if !seen[n] {
			seen[n] = true
			helpers = append(helpers, n)
		}
	}
	sort.Strings(helpers)
	if len(helpers) > 0 {
		cats = append(cats, Credential{Category: "git_credential_helper", Helpers: helpers})
	}
	var ap []string
	for _, n := range AskpassNames {
		if contains(s.Env, n) || (n == "core.askPass" && s.AskpassCfg) {
			ap = append(ap, n)
		}
	}
	if len(ap) > 0 {
		cats = append(cats, Credential{Category: "askpass", Names: ap})
	}
	if contains(s.Files, "netrc_file") {
		cats = append(cats, Credential{Category: "netrc_file"})
	}
	if contains(s.Files, "git_credentials_file") {
		cats = append(cats, Credential{Category: "git_credentials_file"})
	}
	for _, r := range s.Remotes {
		if ix := urlRemote.FindStringSubmatchIndex(r); ix != nil && ix[4] >= 0 {
			if UserinfoIsCredential(r[ix[4]:ix[5]], r[ix[2]:ix[3]]) {
				cats = append(cats, Credential{Category: "remote_url_userinfo"})
				break
			}
		}
	}
	sort.SliceStable(cats, func(i, j int) bool {
		return indexOf(categoryOrder, cats[i].Category) < indexOf(categoryOrder, cats[j].Category)
	})
	rep := CredentialReport{NetworkWritePossible: "unknown", Credentials: cats}
	if len(cats) > 0 {
		rep.NetworkWritePossible = "yes"
	}
	return rep
}

func indexOf(list []string, v string) int {
	for i, x := range list {
		if x == v {
			return i
		}
	}
	return len(list)
}

// CategoryNames lists the category names of a report in order (the prompt of gh-dash, the log field categories).
func (r CredentialReport) CategoryNames() []string {
	var out []string
	for _, c := range r.Credentials {
		out = append(out, c.Category)
	}
	return out
}
