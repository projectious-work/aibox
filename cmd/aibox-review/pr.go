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
	known := false
	for _, n := range r.RemoteNames(ctx) {
		known = known || n == remote
	}
	if !known {
		return p.fail(text, review.NewError("invalid_input", "the remote "+remote+" is not configured in this repository"))
	}
	// The repository denylist is read before git fetch is started (RV-023); reading starts no program.
	entries, err := r.Config(ctx)
	if err != nil {
		return p.fail(text, fmt.Errorf("the repository configuration could not be read"))
	}
	if keys := review.ReportRepositoryConfig(entries).UnsafeKeys; len(keys) > 0 {
		return p.fail(text, review.NewError("repository_config_unsafe",
			"the repository configuration sets "+strings.Join(keys, ", ")+"; pr fetch was not run"))
	}
	host := hostOfRemote(r.RemoteURL(ctx, remote))
	ref := "refs/aibox/review/pr/" + number
	argv := gitx.GitArgs(gitx.PrFetchExtra, "fetch", "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head", "--", remote, "+refs/pull/"+number+"/head:"+ref)
	// RV-019: the logical command is a network read.
	if v := review.Classify("git", append([]string{"fetch"}, "--", remote)); v.Class != "network_read" {
		return p.fail(text, fmt.Errorf("internal: the fetch is not classified as a network read"))
	}
	res, err := gitx.Run(ctx, gitx.Command{Path: r.Git, Args: argv, Env: r.Env, Dir: r.Dir, Limit: 1 << 20})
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
