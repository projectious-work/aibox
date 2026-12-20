package review

import (
	"regexp"
	"strings"
)

var (
	segRe      = regexp.MustCompile(`^[A-Za-z0-9_.-]{1,100}$`)
	hostRe     = regexp.MustCompile(`^[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?$`)
	tokenPref  = regexp.MustCompile(`^(ghp_|gho_|ghs_|ghu_|ghr_|github_pat_)`)
	urlRemote  = regexp.MustCompile(`(?i)^(https?|ssh|git)://(?:([^/@]*)@)?([^/:@]+)(?::\d+)?/(.+)$`)
	scpRemote  = regexp.MustCompile(`^(?:([A-Za-z0-9._-]+)@)?([A-Za-z0-9.-]+):(.+)$`)
	shaRe      = regexp.MustCompile(`^[0-9a-f]{7,40}$`)
	numberRe   = regexp.MustCompile(`^[1-9][0-9]{0,8}$`)
	refForbid  = regexp.MustCompile("[\\x00-\\x20\\x7f~^:?*\\[\\\\]")
	hostsLimit = 8
)

// Remote is a parsed remote URL.
type Remote struct {
	Host, Owner, Repo  string
	UserinfoCredential bool
}

// UserinfoIsCredential is RV-065: any userinfo of an http or https URL is a credential; in an ssh or git URL only a
// password (a colon) or a token prefix is, so that the user name git@ is not.
func UserinfoIsCredential(userinfo, scheme string) bool {
	s := strings.ToLower(scheme)
	if s == "http" || s == "https" {
		return userinfo != ""
	}
	return strings.Contains(userinfo, ":") || tokenPref.MatchString(userinfo)
}

func hasControl(s string) bool {
	for _, r := range s {
		if r < 0x20 || r == 0x7f {
			return true
		}
	}
	return false
}

// ParseRemote reads a remote URL of the grammar of web.remoteGrammar (RV-061). The error code is unsupported_remote or
// unsupported_host.
func ParseRemote(url string, hosts []string, aliases map[string]string) (*Remote, string) {
	if hasControl(url) {
		return nil, "unsupported_remote"
	}
	ui := false
	var host, path string
	if ix := urlRemote.FindStringSubmatchIndex(url); ix != nil {
		scheme, h, p := url[ix[2]:ix[3]], url[ix[6]:ix[7]], url[ix[8]:ix[9]]
		if ix[4] >= 0 {
			ui = UserinfoIsCredential(url[ix[4]:ix[5]], scheme)
		}
		host, path = h, p
	} else {
		m := scpRemote.FindStringSubmatch(url)
		if m == nil || strings.HasPrefix(url, "/") || strings.HasPrefix(url, ".") || strings.HasPrefix(m[3], "//") {
			return nil, "unsupported_remote"
		}
		host, path = m[2], m[3]
	}
	host = strings.ToLower(host)
	if a, ok := aliases[host]; ok {
		host = a
	}
	found := false
	for _, h := range hosts {
		if h == host {
			found = true
		}
	}
	if !found {
		return nil, "unsupported_host"
	}
	path = strings.TrimRight(path, "/")
	path = strings.TrimSuffix(path, ".git")
	parts := strings.Split(path, "/")
	if len(parts) != 2 {
		return nil, "unsupported_remote"
	}
	for _, p := range parts {
		if !segRe.MatchString(p) || p == "." || p == ".." {
			return nil, "unsupported_remote"
		}
	}
	return &Remote{Host: host, Owner: parts[0], Repo: parts[1], UserinfoCredential: ui}, ""
}

// ValidRef is RV-062: the subset of git check-ref-format that a URL segment may carry.
func ValidRef(ref string) bool {
	if ref == "" || strings.HasPrefix(ref, "-") || strings.HasPrefix(ref, "/") || strings.HasSuffix(ref, "/") || strings.HasSuffix(ref, ".") || strings.HasSuffix(ref, ".lock") {
		return false
	}
	if strings.Contains(ref, "..") || strings.Contains(ref, "@{") || strings.Contains(ref, "//") || ref == "@" {
		return false
	}
	return !refForbid.MatchString(ref)
}

func quoteSegment(s string) string {
	const hexd = "0123456789ABCDEF"
	var b strings.Builder
	for i := 0; i < len(s); i++ {
		c := s[i]
		if c >= 'a' && c <= 'z' || c >= 'A' && c <= 'Z' || c >= '0' && c <= '9' || c == '_' || c == '.' || c == '-' || c == '~' {
			b.WriteByte(c)
		} else {
			b.WriteByte('%')
			b.WriteByte(hexd[c>>4])
			b.WriteByte(hexd[c&15])
		}
	}
	return b.String()
}

func quoteRef(ref string) (string, bool) {
	if !ValidRef(ref) {
		return "", false
	}
	parts := strings.Split(ref, "/")
	for i, p := range parts {
		parts[i] = quoteSegment(p)
	}
	return strings.Join(parts, "/"), true
}

// ValidPRNumber reports whether s is a pull request number of 1 to 999999999 in plain decimal.
func ValidPRNumber(s string) bool { return numberRe.MatchString(s) }

// WebURL builds the URL of a page of the remote (web.urlRules); ok is false for an invalid argument (invalid_input).
// kind is repo, branch, pr, compare or commit; a is the branch, the number, the base or the sha, b the head of compare.
func WebURL(r Remote, kind, a, b string) (string, bool) {
	base := "https://" + r.Host + "/" + r.Owner + "/" + r.Repo
	switch kind {
	case "repo":
		return base, true
	case "branch":
		q, ok := quoteRef(a)
		return base + "/tree/" + q, ok
	case "pr":
		if !ValidPRNumber(a) {
			return "", false
		}
		return base + "/pull/" + a, true
	case "compare":
		qa, ok1 := quoteRef(a)
		qb, ok2 := quoteRef(b)
		return base + "/compare/" + qa + "..." + qb, ok1 && ok2
	case "commit":
		if !shaRe.MatchString(a) {
			return "", false
		}
		return base + "/commit/" + a, true
	}
	return "", false
}

// GithubHosts reads the value of the tmux option @powerkit_plugin_forge_github_hosts (web.githubHosts): split on ASCII
// whitespace and commas, at most 8 hosts that match the host rule, others ignored; ok is false where the list is empty
// (the default github.com then applies).
func GithubHosts(value string) ([]string, bool) {
	var out []string
	for _, f := range strings.FieldsFunc(value, func(r rune) bool { return r == ' ' || r == '\t' || r == '\n' || r == '\r' || r == ',' }) {
		f = strings.ToLower(f)
		if !hostRe.MatchString(f) {
			continue
		}
		dup := false
		for _, o := range out {
			dup = dup || o == f
		}
		if dup {
			continue
		}
		out = append(out, f)
		if len(out) == hostsLimit {
			break
		}
	}
	return out, len(out) > 0
}

var aliasRe = regexp.MustCompile(`^[A-Za-z0-9._-]{1,64}$`)

// ParseSSHAliases validates the option sshAliases of the Feature (RV-009): at most 8 pairs alias=host.
func ParseSSHAliases(value string) (map[string]string, error) {
	out := map[string]string{}
	if strings.TrimSpace(value) == "" {
		return out, nil
	}
	pairs := strings.Split(value, ",")
	if len(pairs) > 8 {
		return nil, &Error{Code: "invalid_input", Message: "sshAliases holds more than 8 pairs"}
	}
	for _, p := range pairs {
		a, h, ok := strings.Cut(strings.TrimSpace(p), "=")
		if !ok || !aliasRe.MatchString(a) || !hostRe.MatchString(h) {
			return nil, &Error{Code: "invalid_input", Message: "sshAliases pair is not alias=host"}
		}
		out[strings.ToLower(a)] = h
	}
	return out, nil
}
