package session

import (
	"context"
	"github.com/projectious-work/aibox/internal/terminal/seam"
	"os/exec"
	"path"
	"path/filepath"
	"strings"
)

// Git derives repository and branch by running git with an argument vector
// in the pane path, bounded at five seconds (TW-136, TW-271).
type Git struct{}

func gitOut(dir string, args ...string) string {
	ctx, cancel := context.WithTimeout(context.Background(), ChildLimit)
	defer cancel()
	seam.Trace("exec", "git", args...)
	cmd := exec.CommandContext(ctx, "git", args...)
	cmd.Dir = dir
	cmd.Env = append(cmd.Environ(), "GIT_TERMINAL_PROMPT=0", "GIT_OPTIONAL_LOCKS=0")
	out, err := cmd.Output()
	if err != nil {
		return ""
	}
	if len(out) > 4096 {
		out = out[:4096]
	}
	return strings.TrimSpace(string(out))
}

// RepositoryName turns a remote URL into name or owner/name.
func RepositoryName(url, style string) string {
	url = strings.TrimSuffix(strings.TrimSpace(url), "/")
	url = strings.TrimSuffix(url, ".git")
	if i := strings.Index(url, "://"); i >= 0 {
		url = url[i+3:]
		if j := strings.Index(url, "/"); j >= 0 {
			url = url[j+1:]
		}
	} else if i := strings.Index(url, ":"); i >= 0 {
		url = url[i+1:]
	}
	parts := strings.Split(url, "/")
	name := parts[len(parts)-1]
	if style == "full" && len(parts) >= 2 {
		return parts[len(parts)-2] + "/" + name
	}
	return name
}

// Repository returns the repository, or the project where the path is in none.
func (Git) Repository(dir, style, project string) string {
	if dir == "" || !filepath.IsAbs(dir) {
		return project
	}
	top := gitOut(dir, "rev-parse", "--show-toplevel")
	if top == "" {
		return project
	}
	if url := gitOut(dir, "remote", "get-url", "origin"); url != "" {
		return RepositoryName(url, style)
	}
	if remotes := strings.Fields(gitOut(dir, "remote")); len(remotes) > 0 {
		if url := gitOut(dir, "remote", "get-url", remotes[0]); url != "" {
			return RepositoryName(url, style)
		}
	}
	return path.Base(filepath.ToSlash(top))
}

// Branch returns the current branch or the short commit.
func (Git) Branch(dir string) string {
	if dir == "" || !filepath.IsAbs(dir) {
		return ""
	}
	if b := gitOut(dir, "symbolic-ref", "--short", "-q", "HEAD"); b != "" {
		return b
	}
	return gitOut(dir, "rev-parse", "--short", "HEAD")
}
