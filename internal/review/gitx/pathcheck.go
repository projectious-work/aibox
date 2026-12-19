package gitx

import (
	"context"
	"errors"
	"fmt"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"

	"github.com/projectious-work/aibox/internal/review"
)

// The checks of tasks.prFetch.pathChecks (RV-130): before the fetch, nothing it writes may be reached through a symbolic ref or a
// symbolic link that leaves the place the fetch is meant to write. They read with git (no program starts) and with lstat.

func refuse(format string, a ...any) error {
	return review.NewError("unsafe_ref_path", fmt.Sprintf(format, a...)+"; pr fetch was not run")
}

// IsSymbolicRef is `git symbolic-ref -q REF`: exit 0 means the ref is symbolic (a dangling one too, in the files and the reftable
// backend), exit 1 that it is not or does not exist; any other result is not known and counts as refused by the caller.
func (r Repo) IsSymbolicRef(ctx context.Context, ref string) (bool, error) {
	res, err := Run(ctx, Command{Path: r.Git, Args: GitArgs(nil, "symbolic-ref", "-q", "--", ref), Env: r.Env, Dir: r.Dir, Limit: 1 << 16, Timeout: 60e9})
	if err == nil {
		return true, nil
	}
	var ee *exec.ExitError
	if errors.As(err, &ee) && res.ExitCode == 1 {
		return false, nil
	}
	return false, err
}

// absGitPath is `git rev-parse --path-format=absolute --git-path PATH` (the shared files of a worktree resolve to the common directory).
func (r Repo) absGitPath(ctx context.Context, path string) (string, error) {
	res, err := r.runBounded(ctx, "git path", NamesBound, "rev-parse", "--path-format=absolute", "--git-path", path)
	if err != nil {
		return "", err
	}
	p := strings.TrimRight(string(res.Stdout), "\n")
	if p == "" || !filepath.IsAbs(p) {
		return "", fmt.Errorf("git reported no absolute path for %s", path)
	}
	return filepath.Clean(p), nil
}

// CommonDir is the common git directory (the git directory itself outside a linked worktree).
func (r Repo) CommonDir(ctx context.Context) (string, error) {
	res, err := r.runBounded(ctx, "git directory", NamesBound, "rev-parse", "--path-format=absolute", "--git-common-dir")
	if err != nil {
		return "", err
	}
	p := strings.TrimRight(string(res.Stdout), "\n")
	if p == "" || !filepath.IsAbs(p) {
		return "", fmt.Errorf("git reported no absolute common directory")
	}
	return filepath.Clean(p), nil
}

// RemoteGetURL is `git remote get-url NAME`: the URL after url.<base>.insteadOf, read without a program and without a connection.
func (r Repo) RemoteGetURL(ctx context.Context, name string) (string, error) {
	res, err := r.runBounded(ctx, "remote URL", NamesBound, "remote", "get-url", "--", name)
	if err != nil {
		return "", err
	}
	return strings.TrimSpace(string(res.Stdout)), nil
}

// IsCleartextURL reports whether url has the scheme http (any case) and a host that is not a loopback address (localhost, an
// address of 127.0.0.0/8, [::1]); tasks.prFetch.remoteUrl.
func IsCleartextURL(url string) bool {
	if len(url) < 7 || !strings.EqualFold(url[:7], "http://") {
		return false
	}
	rest := url[7:]
	if i := strings.IndexAny(rest, "/?#"); i >= 0 {
		rest = rest[:i]
	}
	if i := strings.LastIndex(rest, "@"); i >= 0 {
		rest = rest[i+1:]
	}
	host := rest
	if strings.HasPrefix(host, "[") {
		if i := strings.Index(host, "]"); i >= 0 {
			host = host[1:i]
		}
	} else if i := strings.LastIndex(host, ":"); i >= 0 {
		host = host[:i]
	}
	host = strings.ToLower(strings.TrimSuffix(host, "."))
	if host == "localhost" || host == "::1" {
		return false
	}
	if ip := net.ParseIP(host); ip != nil && ip.IsLoopback() {
		return false
	}
	return true
}

var fanoutRe = regexp.MustCompile(`^[0-9a-f]{2}$`)

// strictWalk checks every component of rel below root: a missing component ends the walk, a symbolic link is refused, a
// directory is expected above the last component and a regular file at it (an absent last component is fine).
func strictWalk(root, rel string) error {
	cur := root
	comps := strings.Split(rel, string(filepath.Separator))
	for i, c := range comps {
		cur = filepath.Join(cur, c)
		fi, err := os.Lstat(cur)
		if os.IsNotExist(err) {
			return nil
		}
		if err != nil {
			return refuse("%s cannot be examined", rel)
		}
		shown := strings.Join(comps[:i+1], "/")
		switch {
		case fi.Mode()&os.ModeSymlink != 0:
			return refuse("%s is a symbolic link", shown)
		case i < len(comps)-1 && !fi.IsDir():
			return refuse("%s is not a directory", shown)
		case i == len(comps)-1 && !fi.Mode().IsRegular():
			return refuse("%s is not a regular file", shown)
		}
	}
	return nil
}

// lenientCheck allows a symbolic link whose target, resolved completely, is inside the resolved common directory.
func lenientCheck(realRoot, root, rel string, wantDir bool) error {
	p := filepath.Join(root, rel)
	fi, err := os.Lstat(p)
	if os.IsNotExist(err) {
		return nil
	}
	if err != nil {
		return refuse("%s cannot be examined", rel)
	}
	if fi.Mode()&os.ModeSymlink != 0 {
		target, err := filepath.EvalSymlinks(p)
		if err != nil {
			return refuse("%s is a symbolic link that cannot be resolved", rel)
		}
		if target != realRoot && !strings.HasPrefix(target, realRoot+string(filepath.Separator)) {
			return refuse("%s is a symbolic link that leaves the git directory", rel)
		}
		if fi, err = os.Stat(target); err != nil {
			return refuse("%s cannot be examined", rel)
		}
	}
	if wantDir && !fi.IsDir() {
		return refuse("%s is not a directory", rel)
	}
	if !wantDir && !fi.Mode().IsRegular() {
		return refuse("%s is not a regular file", rel)
	}
	return nil
}

// CheckFetchPaths is tasks.prFetch.pathChecks: the target ref and every path that the fetch writes.
func (r Repo) CheckFetchPaths(ctx context.Context, number string) error {
	ref := "refs/aibox/review/pr/" + number
	sym, err := r.IsSymbolicRef(ctx, ref)
	if err != nil {
		return refuse("the target ref %s cannot be examined", ref)
	}
	if sym {
		return refuse("the target ref %s is a symbolic ref", ref)
	}
	common, err := r.CommonDir(ctx)
	if err != nil {
		return refuse("the git directory cannot be determined")
	}
	for _, rel := range []string{ref, ref + ".lock", "logs/" + ref} {
		p, err := r.absGitPath(ctx, rel)
		if err != nil {
			return refuse("the path of %s cannot be determined", rel)
		}
		sub, err := filepath.Rel(common, p)
		if err != nil || sub == "." || strings.HasPrefix(sub, "..") {
			return refuse("%s is outside the git directory", rel)
		}
		if err := strictWalk(common, sub); err != nil {
			return err
		}
	}
	realRoot, err := filepath.EvalSymlinks(common)
	if err != nil {
		return refuse("the git directory cannot be resolved")
	}
	for _, c := range []struct {
		rel string
		dir bool
	}{{"packed-refs", false}, {"packed-refs.lock", false}, {"shallow", false}, {"shallow.lock", false}, {"objects", true}, {"objects/pack", true}, {"objects/info", true}} {
		if err := lenientCheck(realRoot, common, c.rel, c.dir); err != nil {
			return err
		}
	}
	if ents, err := os.ReadDir(filepath.Join(common, "objects")); err == nil { // loose objects are written to objects/<xx>
		for _, e := range ents {
			if fanoutRe.MatchString(e.Name()) {
				if err := lenientCheck(realRoot, common, "objects/"+e.Name(), true); err != nil {
					return err
				}
			}
		}
	}
	return nil
}
