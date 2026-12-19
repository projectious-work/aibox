package main

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"strings"
	"time"

	"github.com/projectious-work/aibox/internal/review"
	"github.com/projectious-work/aibox/internal/review/gitx"
)

var webFlags = flagSet{
	bare: map[string]bool{"--repo": true},
	one:  map[string]bool{"--branch": true, "--pr": true, "--commit": true, "--remote": true, "--format": true},
	two:  map[string]bool{"--compare": true},
}

// marker is the content of /usr/local/share/aibox/review/feature.json (RV-009).
type marker struct {
	FeatureVersion string    `json:"featureVersion"`
	SSHAliases     string    `json:"sshAliases"`
	DeltaPinned    pinMember `json:"deltaPinned"`
	GhDashPinned   pinMember `json:"ghDashPinned"`
}

// pinnedVersion is the version of one item of the installed pins file (/usr/local/share/aibox/review/pins.json), or "".
func (p process) pinnedVersion(name string) string {
	data, err := os.ReadFile(p.sys(pinsPath))
	if err != nil || len(data) > 1<<16 {
		return ""
	}
	var pins struct {
		Items []struct {
			Name    string  `json:"name"`
			Version *string `json:"version"`
		} `json:"items"`
	}
	if json.Unmarshal(data, &pins) != nil {
		return ""
	}
	for _, it := range pins.Items {
		if it.Name == name && it.Version != nil {
			return *it.Version
		}
	}
	return ""
}

func (p process) marker() marker {
	var m marker
	data, err := os.ReadFile(p.sys(markerPath))
	if err == nil && len(data) < 1<<16 {
		_ = json.Unmarshal(data, &m)
	}
	return m
}

// githubHosts reads the host list from the tmux option (RV-009): ok is false where the default applies.
func (p process) githubHosts(ctx context.Context) ([]string, bool) {
	tmux, found := gitx.Lookup("tmux", p.toolPath())
	if !found || p.home() == "" {
		return []string{"github.com"}, false
	}
	res, err := gitx.Run(ctx, gitx.Command{Path: tmux, Args: []string{"-S", p.home() + "/.tmux/aibox.sock", "show-options", "-gqv", "@powerkit_plugin_forge_github_hosts"},
		Env: gitx.Environment(p.getenv, gitx.Tmux, p.toolPath()), Dir: "/", Limit: 4096, Timeout: time.Second})
	if err != nil {
		return []string{"github.com"}, false
	}
	hosts, ok := review.GithubHosts(string(res.Stdout))
	if !ok {
		return []string{"github.com"}, false
	}
	return hosts, true
}

func (p process) aliases() map[string]string {
	a, err := review.ParseSSHAliases(p.marker().SSHAliases)
	if err != nil {
		return map[string]string{}
	}
	return a
}

func cmdWeb(p process, args []string) int {
	pa, err := webFlags.parse(args)
	if err != nil {
		return p.fail(formatOfArgs(args), err)
	}
	f := pa.fmt
	if pa.hasDD || len(pa.pos) > 0 {
		return p.fail(f, usageErr("web takes no positional argument"))
	}
	var kinds []string
	var a, b string
	for _, name := range pa.order {
		switch name {
		case "--repo":
			kinds = append(kinds, "repo")
		case "--branch":
			kinds, a = append(kinds, "branch"), pa.one[name]
		case "--pr":
			kinds, a = append(kinds, "pr"), pa.one[name]
		case "--commit":
			kinds, a = append(kinds, "commit"), pa.one[name]
		case "--compare":
			v := pa.two[name]
			kinds, a, b = append(kinds, "compare"), v[0], v[1]
		}
	}
	if len(kinds) == 0 {
		return p.fail(f, usageErr("web needs one of --repo, --branch, --pr, --compare and --commit"))
	}
	if len(kinds) > 1 {
		return p.fail(f, review.NewError("invalid_input", "only one of --repo, --branch, --pr, --compare and --commit may be given"))
	}
	kind := kinds[0]
	// The arguments are checked before the repository is read: an invalid argument prints nothing on stdout.
	if _, ok := review.WebURL(review.Remote{Host: "h", Owner: "o", Repo: "r"}, kind, a, b); !ok {
		return p.fail(f, review.NewError("invalid_input", "the argument of --"+kind+" is not valid"))
	}
	remote := "origin"
	if v, ok := pa.one["--remote"]; ok {
		remote = v
	}
	if !remoteNameRe.MatchString(remote) {
		return p.fail(f, review.NewError("invalid_input", "the remote must be the name of a configured remote"))
	}
	ctx, cancel := p.ctx()
	defer cancel()
	r, err := p.repo(ctx, gitx.Git)
	if err != nil {
		return p.fail(f, err)
	}
	url, uerr := r.RemoteURL(ctx, remote)
	if mustReport(uerr) {
		return p.fail(f, uerr)
	}
	if url == "" {
		return p.fail(f, review.NewError("invalid_input", "the remote "+remote+" is not configured in this repository"))
	}
	hosts, _ := p.githubHosts(ctx)
	hosts = append([]string{"github.com"}, removeString(hosts, "github.com")...)
	rem, code := review.ParseRemote(url, hosts, p.aliases())
	if rem == nil {
		msg := "the remote URL is not a supported GitHub remote"
		if code == "unsupported_host" {
			msg = "the host of the remote is not a configured GitHub host"
		}
		return p.fail(f, review.NewError(code, msg))
	}
	out, _ := review.WebURL(*rem, kind, a, b)
	if rem.UserinfoCredential {
		fmt.Fprintln(p.stderr, "warning: remote_url_has_credentials: the remote URL carries a credential; it is not printed")
	}
	p.emit("review.web_url", map[string]string{"kind": kind, "host": rem.Host})
	if f == jsonFormat {
		p.printJSON(object{{"schemaVersion", "aibox.review-web/v1"}, {"kind", kind}, {"url", out}, {"host", rem.Host}, {"owner", rem.Owner}, {"repo", rem.Repo},
			{"remoteHadCredentials", rem.UserinfoCredential}})
		return 0
	}
	fmt.Fprintln(p.stdout, out)
	return 0
}

func removeString(list []string, v string) []string {
	var out []string
	for _, x := range list {
		if x != v {
			out = append(out, x)
		}
	}
	return out
}

func cmdClassify(p process, args []string) int {
	pa, err := (flagSet{one: map[string]bool{"--tool": true, "--format": true}}).parse(args)
	if err != nil {
		return p.fail(formatOfArgs(args), err)
	}
	f := pa.fmt
	tool, ok := pa.one["--tool"]
	if !ok || tool == "" {
		return p.fail(f, usageErr("classify needs --tool NAME"))
	}
	if len(pa.pos) > 0 {
		return p.fail(f, usageErr("the arguments of the tool follow --"))
	}
	v := review.Classify(tool, pa.after)
	if f == jsonFormat {
		p.printJSON(object{{"schemaVersion", "aibox.review-class/v1"}, {"tool", review.StripControl(tool)}, {"class", v.Class}, {"reason", v.Reason}})
		return 0
	}
	fmt.Fprintf(p.stdout, "%s %s\n", v.Class, v.Reason)
	return 0
}

var _ = strings.TrimSpace
