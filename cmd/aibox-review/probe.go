package main

import (
	"bufio"
	"context"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"sync"
	"time"

	"github.com/projectious-work/aibox/internal/review"
	"github.com/projectious-work/aibox/internal/review/gitx"
)

// Expected versions of the tools that come from tool-catalog@v1 (git-ui/lazygit, git-ui/gh); the versions of delta and
// gh-dash are the pins of the Feature, recorded in the marker. A test compares these two with the catalog.
const (
	expectedLazygit = "0.66.2"
	expectedGh      = "2.103.3"
)

var versionRe = regexp.MustCompile(`[0-9]+\.[0-9]+\.[0-9]+`)

// toolPaths locates the five tools: the Feature's own gh-dash by its fixed path, the others in the toolSearchPath.
func (p process) toolPaths() map[string]string {
	out := map[string]string{}
	for _, name := range []string{"git", "delta", "lazygit", "gh"} {
		if path, ok := gitx.Lookup(name, p.toolPath()); ok {
			out[name] = path
		}
	}
	if gitx.IsExecutable(p.sys(ghDashPath)) {
		out["gh-dash"] = p.sys(ghDashPath)
	}
	return out
}

// probeVersions runs each present tool once with --version (doctor.versionProbe): no repository, a limit of 2 seconds,
// the output cut at 256 bytes, the environment of tasks.gitInvocation plus GH_NO_UPDATE_NOTIFIER=1 and an empty
// GH_DASH_CONFIG. A tool whose output holds no x.y.z gets the version "unknown".
func (p process) probeVersions(ctx context.Context, paths map[string]string) map[string]*string {
	out := map[string]*string{}
	var mu sync.Mutex
	var wg sync.WaitGroup
	env := append(gitx.Environment(p.getenv, gitx.Git, p.toolPath()), "GH_NO_UPDATE_NOTIFIER=1", "GH_DASH_CONFIG=")
	for name, path := range paths {
		wg.Add(1)
		go func(name, path string) {
			defer wg.Done()
			res, _ := gitx.Run(ctx, gitx.Command{Path: path, Args: []string{"--version"}, Env: env, Dir: "/", Limit: 256, Timeout: 2 * time.Second})
			v := "unknown"
			if m := versionRe.FindString(string(res.Stdout) + res.Stderr); m != "" {
				v = m
			}
			mu.Lock()
			out[name] = &v
			mu.Unlock()
		}(name, path)
	}
	wg.Wait()
	return out
}

func sysFileKind(path string) (exists, regular bool) {
	info, err := os.Lstat(path)
	if err != nil {
		return false, false
	}
	if info.Mode()&os.ModeSymlink != 0 {
		st, err := os.Stat(path)
		return err == nil, err == nil && st.Mode().IsRegular()
	}
	return true, info.Mode().IsRegular()
}

// credentialState finds the categories of credentials.categories by lstat, stat and the presence of variable names
// (RV-051); the values of credential helpers and remote URLs are read in memory only. repo may be nil.
func (p process) credentialState(ctx context.Context, repo *gitx.Repo) (review.CredentialState, error) {
	var s review.CredentialState
	for _, n := range append(append([]string{}, review.TokenVariables...), "GIT_ASKPASS", "SSH_ASKPASS") {
		if p.getenv(n) != "" {
			s.Env = append(s.Env, n)
		}
	}
	home := p.home()
	hosts := filepath.Join(home, ".config", "gh", "hosts.yml")
	switch {
	case p.getenv("GH_CONFIG_DIR") != "":
		hosts = filepath.Join(p.getenv("GH_CONFIG_DIR"), "hosts.yml")
	case p.getenv("XDG_CONFIG_HOME") != "":
		hosts = filepath.Join(p.getenv("XDG_CONFIG_HOME"), "gh", "hosts.yml")
	}
	if _, reg := sysFileKind(hosts); reg {
		s.Files = append(s.Files, "gh_hosts_file")
	}
	if sock := p.getenv("SSH_AUTH_SOCK"); sock != "" {
		if info, err := os.Stat(sock); err == nil && info.Mode()&os.ModeSocket != 0 {
			s.Socket = true
		}
	}
	if p.sshKeyPresent(home) {
		s.Files = append(s.Files, "ssh_key_file")
	}
	if _, reg := sysFileKind(filepath.Join(home, ".netrc")); reg {
		s.Files = append(s.Files, "netrc_file")
	}
	for _, f := range []string{filepath.Join(home, ".git-credentials"), filepath.Join(p.configHome(), "git", "credentials")} {
		if _, reg := sysFileKind(f); reg {
			s.Files = append(s.Files, "git_credentials_file")
			break
		}
	}
	if repo != nil {
		var err error
		if s.Helpers, err = repo.ConfigValues(ctx, `^credential\.(.*\.)?helper$`); mustReport(err) {
			return s, err
		}
		v, err := repo.ConfigValues(ctx, `^core\.askpass$`)
		if mustReport(err) {
			return s, err
		}
		for _, x := range v {
			if x != "" {
				s.AskpassCfg = true
			}
		}
		if s.Remotes, err = repo.RemoteURLs(ctx); mustReport(err) {
			return s, err
		}
	}
	return s, nil
}

// mustReport is true for the failure of a read that must not be hidden: a result cut at its bound (RV-129) or a partial clone
// (RV-128). Any other failure of a read of the repository leaves the value empty, as before.
func mustReport(err error) bool {
	e, ok := err.(*review.Error)
	return ok && (e.Code == "bound_exceeded" || e.Code == "objects_missing")
}

// sshKeyPresent is credentials.fileNames.ssh_key_file: $HOME/.ssh/id_* without the suffix .pub, or an IdentityFile of
// $HOME/.ssh/config (read in memory, ~ expanded, % tokens and Include ignored). Content of a key is never read.
func (p process) sshKeyPresent(home string) bool {
	if home == "" {
		return false
	}
	matches, _ := filepath.Glob(filepath.Join(home, ".ssh", "id_*"))
	for _, m := range matches {
		if strings.HasSuffix(m, ".pub") {
			continue
		}
		if _, reg := sysFileKind(m); reg {
			return true
		}
	}
	f, err := os.Open(filepath.Join(home, ".ssh", "config"))
	if err != nil {
		return false
	}
	defer f.Close()
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 64<<10), 64<<10)
	for n := 0; sc.Scan() && n < 5000; n++ {
		fields := strings.Fields(sc.Text())
		if len(fields) < 2 || !strings.EqualFold(fields[0], "IdentityFile") {
			continue
		}
		path := strings.Trim(strings.Join(fields[1:], " "), `"`)
		if strings.Contains(path, "%") {
			continue
		}
		if strings.HasPrefix(path, "~/") {
			path = filepath.Join(home, path[2:])
		}
		if !filepath.IsAbs(path) {
			continue
		}
		if _, reg := sysFileKind(path); reg {
			return true
		}
	}
	return false
}

// lazygitConfigApplied is true where LG_CONFIG_FILE of the process lists the generated file (RV-087).
func (p process) lazygitConfigApplied() bool {
	want := p.currentFile("lazygit.yml")
	for _, e := range strings.Split(p.getenv("LG_CONFIG_FILE"), ",") {
		if strings.TrimSpace(e) == want {
			return true
		}
	}
	return false
}

// includePathMismatch is include_path_mismatch: /etc/gitconfig names a generated gitconfig of another HOME.
func (p process) includePathMismatch() bool {
	data, err := os.ReadFile(p.sys(systemConfig))
	if err != nil || len(data) > 1<<20 {
		return false
	}
	want := p.currentFile("gitconfig")
	found, ok := false, false
	for _, line := range strings.Split(string(data), "\n") {
		k, v, cut := strings.Cut(strings.TrimSpace(line), "=")
		if !cut || strings.TrimSpace(k) != "path" || !strings.HasSuffix(strings.TrimSpace(v), "aibox/review/current/gitconfig") {
			continue
		}
		found = true
		path := strings.TrimSpace(v)
		if strings.HasPrefix(path, "~/") {
			path = filepath.Join(p.home(), path[2:])
		}
		if path == want {
			ok = true
		}
	}
	return found && !ok
}
