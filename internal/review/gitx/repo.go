package gitx

import (
	"context"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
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

// Bounds of the reads of tasks.boundedReads; the content of the diff is the one read that is cut by design.
const (
	SummaryBound = 64 << 20
	StatusBound  = 64 << 20
	ConfigBound  = 8 << 20
	ValuesBound  = 1 << 20
	NamesBound   = 1 << 20
)

// lazyFetchRe matches what git says where GIT_NO_LAZY_FETCH keeps it from fetching a missing object of a partial clone.
var lazyFetchRe = regexp.MustCompile(`lazy fetching disabled|from promisor remote`)

func (r Repo) run(ctx context.Context, extra []string, limit int64, sub ...string) (Result, error) {
	res, err := Run(ctx, Command{Path: r.Git, Args: GitArgs(extra, sub...), Env: r.Env, Dir: r.Dir, Limit: limit, Timeout: 60 * time.Second})
	if err != nil && lazyFetchRe.MatchString(res.Stderr) {
		return res, review.NewError("objects_missing", "the repository is a partial clone and the diff needs objects that are not present; aibox-review fetches nothing: fetch them with git first")
	}
	return res, err
}

// runBounded is run for a read that must be complete: a result cut at its bound is the error bound_exceeded (RV-129).
func (r Repo) runBounded(ctx context.Context, what string, limit int64, sub ...string) (Result, error) {
	res, err := r.run(ctx, nil, limit, sub...)
	if err == nil && res.Truncated {
		return res, review.NewError("bound_exceeded", fmt.Sprintf("the output of the %s is longer than %d bytes; no partial result is printed", what, limit))
	}
	return res, err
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
	res, err := r.runBounded(ctx, "configuration list", ConfigBound, "config", "--list", "--show-scope", "--includes", "-z")
	if err != nil {
		return nil, err
	}
	return review.ParseConfigList(res.Stdout), nil
}

// ConfigValues reads every value of a key pattern (git config --get-regexp), in memory only.
func (r Repo) ConfigValues(ctx context.Context, pattern string) ([]string, error) {
	res, err := r.runBounded(ctx, "configuration values", ValuesBound, "config", "--get-regexp", "-z", pattern)
	if err != nil {
		if ee, ok := err.(*exec.ExitError); ok && ee.ExitCode() == 1 {
			return nil, nil // git config --get-regexp exits 1 where no key matches
		}
		return nil, err
	}
	var out []string
	for _, e := range strings.Split(string(res.Stdout), "\x00") {
		if e == "" {
			continue
		}
		_, value, _ := strings.Cut(e, "\n")
		out = append(out, value)
	}
	return out, nil
}

// MaxSubmodules is the number of populated submodules whose configuration is read for the notice repository_filter_driver.
const MaxSubmodules = 64

// SubmoduleFilterDrivers lists the filter drivers that the local or worktree configuration of a populated submodule defines
// (RV-024): git runs them where it inspects the work tree of the submodule, which --submodule=short does not prevent. The
// submodules are the paths of .gitmodules; a path that is not a directory of the work tree, or is a link, is skipped. Reading a
// configuration starts no program.
func (r Repo) SubmoduleFilterDrivers(ctx context.Context) ([]string, error) {
	res, err := r.runBounded(ctx, "work tree path", NamesBound, "rev-parse", "--show-toplevel")
	if err != nil {
		return nil, nil // a bare repository has no submodule work tree; other failures leave the list empty as before
	}
	top := strings.TrimRight(string(res.Stdout), "\n")
	if top == "" {
		return nil, nil
	}
	gm := filepath.Join(top, ".gitmodules")
	if fi, lerr := os.Lstat(gm); lerr != nil || !fi.Mode().IsRegular() {
		return nil, nil
	}
	vals, err := r.run(ctx, nil, ValuesBound, "config", "-z", "--file", gm, "--get-regexp", `^submodule\..*\.path$`)
	if err != nil {
		return nil, nil
	}
	var drivers []string
	n := 0
	for _, e := range strings.Split(string(vals.Stdout), "\x00") {
		_, path, _ := strings.Cut(e, "\n")
		path = filepath.Clean(path)
		if path == "." || filepath.IsAbs(path) || strings.HasPrefix(path, "..") {
			continue
		}
		dir := filepath.Join(top, path)
		if fi, lerr := os.Lstat(dir); lerr != nil || !fi.IsDir() {
			continue
		}
		if _, lerr := os.Lstat(filepath.Join(dir, ".git")); lerr != nil {
			continue
		}
		if n++; n > MaxSubmodules {
			break
		}
		sub := Repo{Git: r.Git, Env: r.Env, Dir: dir}
		entries, cerr := sub.Config(ctx)
		if cerr != nil {
			if mustReportErr(cerr) {
				return nil, cerr
			}
			continue
		}
		for _, d := range review.ReportRepositoryConfig(entries).FilterDrivers {
			drivers = append(drivers, d+"@submodule")
		}
	}
	return drivers, nil
}

func mustReportErr(err error) bool {
	e, ok := err.(*review.Error)
	return ok && (e.Code == "bound_exceeded" || e.Code == "objects_missing")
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
	raw, err := r.runBounded(ctx, "diff summary", SummaryBound, DiffArgs(sel, paths, "--color=always", "--raw", "-z")...)
	if err != nil {
		return review.DiffSummary{}, err
	}
	num, err := r.runBounded(ctx, "diff summary", SummaryBound, DiffArgs(sel, paths, "--color=always", "--numstat", "-z")...)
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
	res, err := r.runBounded(ctx, "status", StatusBound, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames")
	if err != nil {
		return review.RepoStatus{}, err
	}
	return review.ParseStatus(res.Stdout, r.Operation(ctx)), nil
}

// RemoteNames lists the names of the configured remotes.
func (r Repo) RemoteNames(ctx context.Context) ([]string, error) {
	res, err := r.runBounded(ctx, "remote list", NamesBound, "remote")
	if err != nil {
		return nil, err
	}
	return strings.Fields(string(res.Stdout)), nil
}

// RemoteURL is the URL of a remote, held in memory only.
func (r Repo) RemoteURL(ctx context.Context, name string) (string, error) {
	vals, err := r.ConfigValues(ctx, `^remote\.`+regexpQuote(name)+`\.url$`)
	if err != nil || len(vals) == 0 {
		return "", err
	}
	return strings.TrimSpace(vals[0]), nil
}

// RemoteURLs lists every remote.*.url value (credential detection, in memory only).
func (r Repo) RemoteURLs(ctx context.Context) ([]string, error) {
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
