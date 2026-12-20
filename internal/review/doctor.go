package review

import (
	"sort"
	"strings"
)

// ToolOrder and ToolSource are doctor.tools.
var (
	ToolOrder  = []string{"git", "delta", "lazygit", "gh", "gh-dash"}
	toolSource = map[string]string{"git": "base", "delta": "workspace/review", "lazygit": "git-ui/lazygit", "gh": "git-ui/gh", "gh-dash": "workspace/review"}
)

// RepoProbe is what doctor learned of the repository of the current directory (the remote URL is held in memory only).
type RepoProbe struct {
	IsRepo    bool   `json:"isRepo"`
	RemoteURL string `json:"remoteUrl"`
}

// DoctorState is the state of fixtures/doctor/cases.json that the report is computed from.
type DoctorState struct {
	Tools                map[string]*string `json:"tools"`
	Expected             map[string]*string `json:"expected"`
	ThemeID              string             `json:"themeId"`
	Stale                bool               `json:"stale"`
	RenderPresent        bool               `json:"renderPresent"`
	NativeOverrides      map[string]bool    `json:"nativeOverrides"`
	Credentials          CredentialState    `json:"credentials"`
	Repo                 RepoProbe          `json:"repo"`
	GithubHosts          []string           `json:"githubHosts"`
	SSHAliases           map[string]string  `json:"sshAliases"`
	LazygitConfigApplied *bool              `json:"lazygitConfigApplied"`
	HostsDefault         bool               `json:"hostsDefault"`
	IncludePathMismatch  bool               `json:"includePathMismatch"`
	ThemeUnknown         bool               `json:"themeUnknown"`
	VimPresent           *bool              `json:"vimPresent"`
}

// ToolStatus is one row of the tools of the report.
type ToolStatus struct {
	Name     string  `json:"name"`
	Status   string  `json:"status"`
	Version  *string `json:"version"`
	Expected *string `json:"expected"`
	Source   string  `json:"source"`
}

// Finding is one finding of doctor.findingCodes.
type Finding struct {
	Code     string `json:"code"`
	Severity string `json:"severity"`
}

// Override is one row of nativeOverrides.
type Override struct {
	Consumer string `json:"consumer"`
	State    string `json:"state"`
}

// Report is schemas/review-status.schema.json.
type Report struct {
	SchemaVersion string       `json:"schemaVersion"`
	Tools         []ToolStatus `json:"tools"`
	LocalDiff     struct {
		Ready bool   `json:"ready"`
		Pager string `json:"pager"`
	} `json:"localDiff"`
	PRReview struct {
		Optional bool   `json:"optional"`
		GhDash   string `json:"ghDash"`
		Ready    bool   `json:"ready"`
	} `json:"prReview"`
	Theme struct {
		Source  string  `json:"source"`
		ThemeID *string `json:"themeId"`
		Stale   bool    `json:"stale"`
	} `json:"theme"`
	LazygitConfigApplied bool       `json:"lazygitConfigApplied"`
	NativeOverrides      []Override `json:"nativeOverrides"`
	Boundary             struct {
		Enforced             []string     `json:"enforced"`
		Reported             []string     `json:"reported"`
		NotEnforced          []string     `json:"notEnforced"`
		NetworkWritePossible string       `json:"networkWritePossible"`
		ScopeVerified        bool         `json:"scopeVerified"`
		Credentials          []Credential `json:"credentials"`
	} `json:"boundary"`
	Fallback struct {
		Method    string  `json:"method"`
		Available bool    `json:"available"`
		Reason    *string `json:"reason"`
	} `json:"fallback"`
	Findings []Finding `json:"findings"`
}

// BuildReport is RV-090 to RV-092 and RV-064.
func BuildReport(s DoctorState) Report {
	var r Report
	r.SchemaVersion = "aibox.review-status/v1"
	findings := map[string]string{}
	add := func(code, sev string) {
		if _, ok := findings[code]; !ok {
			findings[code] = sev
		}
	}
	st := map[string]string{}
	for _, name := range ToolOrder {
		ver, exp := s.Tools[name], s.Expected[name]
		status := "present"
		switch {
		case ver == nil:
			status = "absent"
			sev := "info"
			if name == "git" {
				sev = "error"
			}
			add(strings.ReplaceAll(name, "-", "_")+"_absent", sev)
		case exp != nil && *ver != *exp:
			status = "version_mismatch"
			add("tool_version_mismatch", "warn")
		}
		st[name] = status
		r.Tools = append(r.Tools, ToolStatus{Name: name, Status: status, Version: ver, Expected: exp, Source: toolSource[name]})
	}
	cred := BuildCredentialReport(s.Credentials)
	if cred.NetworkWritePossible == "yes" {
		add("credential_visible", "info")
	}
	for _, c := range cred.Credentials {
		if c.Category == "remote_url_userinfo" {
			add("remote_url_has_credentials", "warn")
		}
	}
	over := func(name, state string) Override {
		if s.NativeOverrides[name] {
			return Override{name, state}
		}
		return Override{name, "none"}
	}
	r.NativeOverrides = []Override{over("gitconfig", "layered"), over("lazygit", "layered"), over("gh-dash", "replaces")}
	for _, o := range r.NativeOverrides {
		if o.State != "none" {
			add("native_override_present", "info")
		}
	}
	applied := s.LazygitConfigApplied == nil || *s.LazygitConfigApplied
	if st["lazygit"] != "absent" && !applied {
		add("lazygit_config_not_applied", "warn")
	}
	if s.IncludePathMismatch {
		add("include_path_mismatch", "warn")
	}
	if s.ThemeUnknown {
		add("theme_unknown", "warn")
	}
	if s.HostsDefault {
		add("github_hosts_default", "info")
	}
	if s.VimPresent != nil && !*s.VimPresent {
		add("vim_absent", "info")
	}
	if !s.RenderPresent {
		add("render_missing", "warn")
	} else if s.Stale {
		add("render_stale", "warn")
	}
	var reason *string
	setReason := func(v string) { reason = &v }
	switch {
	case !s.Repo.IsRepo:
		setReason("not_a_repository")
		add("not_a_repository", "info")
	case s.Repo.RemoteURL == "":
		setReason("no_remote")
	default:
		if _, err := ParseRemote(s.Repo.RemoteURL, s.GithubHosts, s.SSHAliases); err != "" {
			setReason("remote_unsupported")
			add("remote_unsupported", "info")
		}
	}
	r.LocalDiff.Ready = st["git"] != "absent"
	r.LocalDiff.Pager = "less"
	if st["delta"] != "absent" {
		r.LocalDiff.Pager = "delta"
	}
	r.PRReview.Optional = true
	r.PRReview.GhDash = st["gh-dash"]
	r.PRReview.Ready = st["gh-dash"] != "absent" && st["gh"] != "absent" && cred.NetworkWritePossible == "yes"
	r.Theme.Source = "neutral"
	if s.ThemeID != "" && !s.ThemeUnknown {
		r.Theme.Source = "selection"
		id := s.ThemeID
		r.Theme.ThemeID = &id
	}
	r.Theme.Stale = s.Stale && s.RenderPresent
	r.LazygitConfigApplied = applied
	r.Boundary.Enforced, r.Boundary.Reported, r.Boundary.NotEnforced = StatementIDs("enforced"), StatementIDs("reported"), StatementIDs("notEnforced")
	r.Boundary.NetworkWritePossible, r.Boundary.ScopeVerified, r.Boundary.Credentials = cred.NetworkWritePossible, cred.ScopeVerified, cred.Credentials
	r.Fallback.Method = "print_url"
	r.Fallback.Available = reason == nil
	r.Fallback.Reason = reason
	codes := make([]string, 0, len(findings))
	for c := range findings {
		codes = append(codes, c)
	}
	sort.Strings(codes)
	r.Findings = []Finding{}
	for _, c := range codes {
		r.Findings = append(r.Findings, Finding{c, findings[c]})
	}
	return r
}
