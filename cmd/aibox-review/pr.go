package main

import (
	"fmt"
	"regexp"
	"strings"

	"github.com/projectious-work/aibox/internal/review"
	"github.com/projectious-work/aibox/internal/review/gitx"
)

var remoteNameRe = regexp.MustCompile(`^[A-Za-z0-9._-]{1,64}$`)

func cmdPR(p process, args []string) int {
	if len(args) == 0 || args[0] != "fetch" {
		return p.fail(text, usageErr("pr takes the subcommand fetch"))
	}
	pa, err := (flagSet{one: map[string]bool{"--remote": true}}).parse(args[1:])
	if err != nil {
		return p.fail(text, err)
	}
	if pa.hasDD || len(pa.pos) != 1 {
		return p.fail(text, usageErr("pr fetch takes one NUMBER"))
	}
	number := pa.pos[0]
	if !review.ValidPRNumber(number) {
		return p.fail(text, review.NewError("invalid_input", "NUMBER is a pull request number from 1 to 999999999"))
	}
	remote := "origin"
	if v, ok := pa.one["--remote"]; ok {
		remote = v
	}
	if !remoteNameRe.MatchString(remote) {
		return p.fail(text, review.NewError("invalid_input", "the remote must be the name of a configured remote, not a URL or a path"))
	}
	ctx, cancel := p.ctx()
	defer cancel()
	r, err := p.repo(ctx, gitx.Fetch)
	if err != nil {
		return p.fail(text, err)
	}
	names, nerr := r.RemoteNames(ctx)
	if nerr != nil && mustReport(nerr) {
		return p.fail(text, nerr)
	}
	known := false
	for _, n := range names {
		known = known || n == remote
	}
	if !known {
		return p.fail(text, review.NewError("invalid_input", "the remote "+remote+" is not configured in this repository"))
	}
	// The repository denylist is read before git fetch is started (RV-023); reading starts no program.
	entries, err := r.Config(ctx)
	if err != nil {
		// RV-023, RV-129: a configuration that is cut at its bound is not known, so the fetch is refused
		if e, ok := err.(*review.Error); ok && e.Code == "bound_exceeded" {
			return p.fail(text, review.NewError("repository_config_unsafe",
				fmt.Sprintf("the repository configuration is longer than %d bytes and cannot be checked; pr fetch was not run", gitx.ConfigBound)))
		}
		return p.fail(text, review.NewError("repository_config_unsafe", "the repository configuration could not be read; pr fetch was not run"))
	}
	if keys := review.ReportRepositoryConfig(entries).UnsafeKeys; len(keys) > 0 {
		return p.fail(text, review.NewError("repository_config_unsafe",
			"the repository configuration sets "+namedKeys(keys)+"; pr fetch was not run"))
	}
	rurl, uerr := r.RemoteURL(ctx, remote)
	if mustReport(uerr) {
		return p.fail(text, uerr)
	}
	host := hostOfRemote(rurl)
	// tasks.prFetch.remoteUrl: the effective URL (url.<base>.insteadOf applied) must not be http, where a credential would travel in clear text
	eff, eerr := r.RemoteGetURL(ctx, remote)
	if eerr != nil {
		return p.fail(text, review.NewError("unsupported_remote", "the URL of the remote "+remote+" could not be read; pr fetch was not run"))
	}
	if gitx.IsCleartextURL(eff) {
		return p.fail(text, review.NewError("unsupported_remote", "the remote "+remote+" uses http, so the fetch would not use TLS and a credential of yours could travel in clear text; use https, or run git fetch yourself; pr fetch was not run"))
	}
	// tasks.prFetch.pathChecks (RV-130): the target ref and every path that the fetch writes
	if perr := r.CheckFetchPaths(ctx, number); perr != nil {
		return p.fail(text, perr)
	}
	ref := "refs/aibox/review/pr/" + number
	sub := append([]string{"fetch"}, gitx.PrFetchFlags...)
	argv := gitx.GitArgs(gitx.PrFetchExtra(remote), append(sub, "--", remote, "+refs/pull/"+number+"/head:"+ref)...)
	// RV-019: the logical command is a network read.
	if v := review.Classify("git", append([]string{"fetch"}, "--", remote)); v.Class != "network_read" {
		return p.fail(text, fmt.Errorf("internal: the fetch is not classified as a network read"))
	}
	// the fetch is the one git child that may contact the remote: it carries no GIT_NO_LAZY_FETCH (RV-025)
	res, err := gitx.Run(ctx, gitx.Command{Path: r.Git, Args: argv, Env: gitx.Environment(p.getenv, gitx.FetchRun, p.toolPath()), Dir: r.Dir, Limit: 1 << 20})
	if err == nil && res.Truncated {
		err = fmt.Errorf("the output of git fetch was cut")
	}
	if err != nil {
		msg := strings.TrimSpace(res.Stderr)
		if msg == "" {
			msg = "git fetch failed"
		}
		p.emit("review.pr_fetched", map[string]string{"host": host, "outcome": "failed"})
		return p.fail(text, review.NewError("fetch_failed", firstLines(msg, 3)))
	}
	p.emit("review.pr_fetched", map[string]string{"host": host, "outcome": "ok"})
	fmt.Fprintf(p.stdout, "%s\n", ref)
	return 0
}

// namedKeys lists the sorted keys, as many as fit in 380 characters, then "and N more": the message is bounded (512 characters).
func namedKeys(keys []string) string {
	var b strings.Builder
	for i, k := range keys {
		if i > 0 && b.Len()+len(k)+len(", and 99 more") > 380 {
			fmt.Fprintf(&b, " and %d more", len(keys)-i)
			return b.String()
		}
		if i > 0 {
			b.WriteString(", ")
		}
		b.WriteString(k)
	}
	return b.String()
}

func firstLines(s string, n int) string {
	lines := strings.Split(strings.ReplaceAll(s, "\r", "\n"), "\n")
	var keep []string
	for _, l := range lines {
		if strings.TrimSpace(l) != "" {
			keep = append(keep, strings.TrimSpace(l))
		}
		if len(keep) == n {
			break
		}
	}
	return strings.Join(keep, "; ")
}

// hostOfRemote returns the host of a remote URL for the log, or "unknown"; the URL itself is never kept.
func hostOfRemote(url string) string {
	if url == "" {
		return "unknown"
	}
	r, code := review.ParseRemote(url, nil, nil)
	if code == "unsupported_host" {
		// the host list is not needed for the name: parse again against the host itself
		if h := rawHost(url); h != "" {
			return h
		}
	}
	if r != nil {
		return r.Host
	}
	return "unknown"
}

var rawHostRe = regexp.MustCompile(`(?i)^(?:(?:https?|ssh|git)://(?:[^/@]*@)?|(?:[A-Za-z0-9._-]+@)?)([A-Za-z0-9.-]+)(?::|/)`)

func rawHost(url string) string {
	if m := rawHostRe.FindStringSubmatch(url); m != nil && len(m[1]) <= 253 {
		return strings.ToLower(m[1])
	}
	return ""
}
