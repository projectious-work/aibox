package gitx

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/projectious-work/aibox/internal/review"
)

// Repo is the repository of a directory, read through git children that follow tasks.gitInvocation.
type Repo struct {
	Git string
	Env []string
	Dir string
}

func (r Repo) run(ctx context.Context, extra []string, limit int64, sub ...string) (Result, error) {
	return Run(ctx, Command{Path: r.Git, Args: GitArgs(extra, sub...), Env: r.Env, Dir: r.Dir, Limit: limit, Timeout: 60 * time.Second})
}

// IsRepo reports whether Dir is inside a work tree or a git directory.
func (r Repo) IsRepo(ctx context.Context) bool {
	res, err := r.run(ctx, nil, 0, "rev-parse", "--git-dir")
	return err == nil && len(res.Stdout) > 0
}

// GitDir is the absolute git directory.
func (r Repo) GitDir(ctx context.Context) (string, error) {
	res, err := r.run(ctx, nil, 0, "rev-parse", "--absolute-git-dir")
	if err != nil {
		return "", err
	}
	return strings.TrimSpace(string(res.Stdout)), nil
}

// VerifyCommit is tasks.refValidation: the ref must resolve to a commit.
func (r Repo) VerifyCommit(ctx context.Context, ref string) bool {
	res, err := r.run(ctx, nil, 0, "rev-parse", "--verify", "--end-of-options", ref+"^{commit}")
	return err == nil && len(strings.TrimSpace(string(res.Stdout))) > 0
}

// Config reads the configuration by scope after includes, starting no program (RV-023).
func (r Repo) Config(ctx context.Context) ([]review.ConfigEntry, error) {
	res, err := r.run(ctx, nil, 8<<20, "config", "--list", "--show-scope", "--includes", "-z")
	if err != nil {
		return nil, err
	}
	return review.ParseConfigList(res.Stdout), nil
}

// ConfigValues reads every value of a key pattern (git config --get-regexp), in memory only.
func (r Repo) ConfigValues(ctx context.Context, regexp string) []string {
	res, err := r.run(ctx, nil, 1<<20, "config", "--get-regexp", "-z", regexp)
	if err != nil {
		return nil
	}
	var out []string
	for _, e := range strings.Split(string(res.Stdout), "\x00") {
		if e == "" {
			continue
		}
		_, value, _ := strings.Cut(e, "\n")
		out = append(out, value)
	}
	return out
}

// selectorArgs returns the option part (before --end-of-options) and the revision part of a selector.
func selectorArgs(sel review.Selector) (opts, revs []string) {
	switch sel.Kind {
	case "staged":
		return []string{"--cached"}, nil
	case "range":
		return nil, []string{sel.A, sel.B}
	case "merge-base":
		return nil, []string{sel.A + "..." + sel.B}
	}
	return nil, nil
}

// DiffArgs is the argument list after the prefix of one diff child: the diff flags, the options, then --end-of-options,
// the revisions and, after --, the paths (RV-011).
func DiffArgs(sel review.Selector, paths []string, extraFlags ...string) []string {
	opts, revs := selectorArgs(sel)
	args := []string{"diff"}
	args = append(args, DiffFlags...)
	args = append(args, extraFlags...)
	args = append(args, opts...)
	args = append(args, "--end-of-options")
	args = append(args, revs...)
	if len(paths) > 0 {
		args = append(args, "--")
		args = append(args, paths...)
	}
	return args
}

// Summary computes the summary of a diff from --raw and --numstat (RV-017). These children carry --color=always like every diff
// child of tasks.gitInvocation.diffFlags; git colours neither the raw nor the numstat format, so the parsed bytes are plain.
func (r Repo) Summary(ctx context.Context, sel review.Selector, paths []string) (review.DiffSummary, error) {
	raw, err := r.run(ctx, nil, 64<<20, DiffArgs(sel, paths, "--color=always", "--raw", "-z")...)
	if err != nil {
		return review.DiffSummary{}, err
	}
	num, err := r.run(ctx, nil, 64<<20, DiffArgs(sel, paths, "--color=always", "--numstat", "-z")...)
	if err != nil {
		return review.DiffSummary{}, err
	}
	return review.ParseDiff(raw.Stdout, num.Stdout), nil
}

// Content runs the diff child and returns its output cut at limit bytes (truncated where it was longer).
func (r Repo) Content(ctx context.Context, sel review.Selector, paths []string, color bool, limit int64) (Result, error) {
	flag := "--color=never"
	if color {
		flag = "--color=always"
	}
	return r.run(ctx, nil, limit, DiffArgs(sel, paths, flag)...)
}

// Operation is the operation in progress, determined by the marker files of the git directory in the order of RV-016.
func (r Repo) Operation(ctx context.Context) string {
	gd, err := r.GitDir(ctx)
	if err != nil {
		return "none"
	}
	for _, m := range review.OperationMarkers {
		if _, err := os.Lstat(filepath.Join(gd, m[1])); err == nil {
			return m[0]
		}
	}
	return "none"
}

// Status reads the repository state (RV-016).
func (r Repo) Status(ctx context.Context) (review.RepoStatus, error) {
	res, err := r.run(ctx, nil, 64<<20, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames")
	if err != nil {
		return review.RepoStatus{}, err
	}
	return review.ParseStatus(res.Stdout, r.Operation(ctx)), nil
}

// RemoteNames lists the names of the configured remotes.
func (r Repo) RemoteNames(ctx context.Context) []string {
	res, err := r.run(ctx, nil, 1<<20, "remote")
	if err != nil {
		return nil
	}
	return strings.Fields(string(res.Stdout))
}

// RemoteURL is the URL of a remote, held in memory only.
func (r Repo) RemoteURL(ctx context.Context, name string) string {
	vals := r.ConfigValues(ctx, `^remote\.`+regexpQuote(name)+`\.url$`)
	if len(vals) == 0 {
		return ""
	}
	return strings.TrimSpace(vals[0])
}

// RemoteURLs lists every remote.*.url value (credential detection, in memory only).
func (r Repo) RemoteURLs(ctx context.Context) []string {
	return r.ConfigValues(ctx, `^remote\..*\.url$`)
}

func regexpQuote(s string) string {
	var b strings.Builder
	for _, c := range s {
		if strings.ContainsRune(`\.+*?()|[]{}^$`, c) {
			b.WriteByte('\\')
		}
		b.WriteRune(c)
	}
	return b.String()
}
