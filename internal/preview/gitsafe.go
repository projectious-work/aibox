package preview

import (
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"syscall"
	"time"

	"github.com/projectious-work/aibox/internal/procctl"
)

// GitSafety is gitSafety of the contract (workspace-preview@v2, PV-231).
type GitSafety struct {
	ConfigAllowlist struct {
		Keys []string `json:"keys"`
	} `json:"configAllowlist"`
	ArgvPrefix []string `json:"argvPrefix"`
	Refusals   []struct {
		ID      string `json:"id"`
		Message string `json:"message"`
	} `json:"refusals"`
}

// GitRequest is one call of `aibox-preview git-status`.
type GitRequest struct {
	Mode         string // short, porcelain, branch-name, prefix
	WithBranch   bool
	NoRenames    bool
	Color        bool
	Ignored      bool
	AllUntracked bool
	Dir          string
	Paths        []string
}

// GitDecision is the outcome of the discovery and the configuration check; no git child is started to make it.
type GitDecision struct {
	Run      bool
	Reason   string // refusal id, or not_repository
	Key      string // the configuration key of repository_config_unsafe
	GitDir   string
	WorkTree string
}

var cfgSection = regexp.MustCompile(`^\[([A-Za-z0-9.-]+)(?:\s+"((?:[^"\\]|\\.)*)")?\]`)
var cfgKey = regexp.MustCompile(`^([A-Za-z][A-Za-z0-9-]*)\s*(=|$)`)

// ParseConfigKeys reads the keys of a git configuration file without evaluating it. ok is false for a line that is
// neither a section, a key, a comment nor blank.
func ParseConfigKeys(text string) (keys []CfgKey, ok bool) {
	ok = true
	var sec string
	var sub *string
	have := false
	for _, raw := range strings.Split(text, "\n") {
		line := strings.TrimSpace(raw)
		if line == "" || line[0] == '#' || line[0] == ';' {
			continue
		}
		if m := cfgSection.FindStringSubmatch(line); m != nil {
			sec = strings.ToLower(m[1])
			sub, have = nil, true
			if strings.Contains(line, `"`) {
				s := m[2]
				sub = &s
			}
			// a key may follow the section header on the same line: [core] bare = false
			rest := strings.TrimSpace(line[len(m[0]):])
			if rest != "" && rest[0] != '#' && rest[0] != ';' {
				if km := cfgKey.FindStringSubmatch(rest); km != nil {
					keys = append(keys, CfgKey{sec, sub, strings.ToLower(km[1]), rest})
				} else {
					ok = false
				}
			}
			continue
		}
		km := cfgKey.FindStringSubmatch(line)
		if km == nil || !have {
			ok = false
			continue
		}
		keys = append(keys, CfgKey{sec, sub, strings.ToLower(km[1]), line})
	}
	return keys, ok
}

// CfgKey is one key of a configuration file.
type CfgKey struct {
	Section string
	Sub     *string
	Name    string
	Line    string
}

// Full is `section[.subsection].name`.
func (k CfgKey) Full() string {
	if k.Sub != nil {
		return k.Section + "." + *k.Sub + "." + k.Name
	}
	return k.Section + "." + k.Name
}

func (g *GitSafety) allowed(k CfgKey) bool {
	shape := k.Section + "." + k.Name
	if k.Sub != nil {
		shape = k.Section + ".<name>." + k.Name
	}
	for _, a := range g.ConfigAllowlist.Keys {
		if a == shape {
			return true
		}
	}
	return false
}

var coreBareFalse = regexp.MustCompile(`(?i)=\s*(false|no|off|0)\s*(?:[#;].*)?$`)

// fsView is how the decision looks at the file system; tests may replace it.
type fsView struct {
	Lstat func(string) (os.FileInfo, error)
	Read  func(string) ([]byte, error)
	Uid   int
}

func osView() fsView {
	return fsView{Lstat: os.Lstat, Uid: os.Geteuid(), Read: func(p string) ([]byte, error) {
		f, err := os.OpenFile(p, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
		if err != nil {
			return nil, err
		}
		defer f.Close()
		fi, err := f.Stat()
		if err != nil || !fi.Mode().IsRegular() {
			return nil, fmt.Errorf("not a regular file")
		}
		if fi.Size() > 1048576 {
			return nil, fmt.Errorf("too large")
		}
		return io.ReadAll(io.LimitReader(f, 1048577))
	}}
}

func ownedBy(fi os.FileInfo, uid int) bool {
	st, ok := fi.Sys().(*syscall.Stat_t)
	return ok && int(st.Uid) == uid
}

// DecideGit finds the repository above dir by lstat and checks it without starting git (gitSafety.discovery,
// ownership, configAllowlist).
func (g *GitSafety) DecideGit(dir string, v fsView) GitDecision {
	d := filepath.Clean(dir)
	var gitPath string
	var fi os.FileInfo
	for {
		p := filepath.Join(d, ".git")
		if f, err := v.Lstat(p); err == nil {
			gitPath, fi = p, f
			break
		}
		if d == "/" || d == "." {
			break
		}
		d = filepath.Dir(d)
	}
	if gitPath == "" {
		if isBare(dir, v) {
			return GitDecision{Reason: "bare_repository"}
		}
		return GitDecision{Reason: "not_repository"}
	}
	if !fi.IsDir() { // a file or a link: nothing is read through it
		return GitDecision{Reason: "gitdir_link"}
	}
	if _, err := v.Lstat(filepath.Join(gitPath, "commondir")); err == nil {
		return GitDecision{Reason: "gitdir_link"}
	}
	wt := filepath.Dir(gitPath)
	wfi, werr := v.Lstat(wt)
	if !ownedBy(fi, v.Uid) || werr != nil || !ownedBy(wfi, v.Uid) {
		return GitDecision{Reason: "foreign_owner"}
	}
	if _, err := v.Lstat(filepath.Join(gitPath, "config.worktree")); err == nil {
		return GitDecision{Reason: "config_worktree"}
	}
	cfi, err := v.Lstat(filepath.Join(gitPath, "config"))
	if err != nil || !cfi.Mode().IsRegular() || !ownedBy(cfi, v.Uid) {
		if err == nil && !ownedBy(cfi, v.Uid) && cfi.Mode().IsRegular() {
			return GitDecision{Reason: "foreign_owner"}
		}
		return GitDecision{Reason: "config_unreadable"}
	}
	text, err := v.Read(filepath.Join(gitPath, "config"))
	if err != nil {
		return GitDecision{Reason: "config_unreadable"}
	}
	keys, ok := ParseConfigKeys(string(text))
	if !ok {
		return GitDecision{Reason: "config_unreadable"}
	}
	for _, k := range keys {
		if !g.allowed(k) {
			full := Sanitize([]byte(k.Full()), "data")
			if len(full) > 64 {
				full = full[:64]
			}
			return GitDecision{Reason: "repository_config_unsafe", Key: full}
		}
		if k.Section == "core" && k.Name == "bare" && !coreBareFalse.MatchString(k.Line) {
			return GitDecision{Reason: "bare_repository"}
		}
	}
	return GitDecision{Run: true, GitDir: gitPath, WorkTree: wt}
}

func isBare(dir string, v fsView) bool {
	for _, n := range []string{"HEAD", "objects", "refs"} {
		if _, err := v.Lstat(filepath.Join(dir, n)); err != nil {
			return false
		}
	}
	return true
}

// Message is the one line that says why no status is shown.
func (g *GitSafety) Message(d GitDecision) string {
	for _, r := range g.Refusals {
		if r.ID == d.Reason {
			return strings.ReplaceAll(r.Message, "<key>", d.Key)
		}
	}
	return "git status not shown: " + d.Reason
}

// gitEnv is the environment allowlist of gitSafety.environment.
func gitEnv(get func(string) string, d GitDecision, searchPath string) []string {
	env := []string{"PATH=" + searchPath, "GIT_DIR=" + d.GitDir, "GIT_WORK_TREE=" + d.WorkTree,
		"GIT_CEILING_DIRECTORIES=" + filepath.Dir(d.WorkTree), "GIT_OPTIONAL_LOCKS=0", "GIT_TERMINAL_PROMPT=0",
		"GIT_NO_LAZY_FETCH=1", "GIT_NO_REPLACE_OBJECTS=1"}
	for _, k := range []string{"HOME", "XDG_CONFIG_HOME", "LANG", "LC_ALL", "TERM", "NO_COLOR"} {
		if v := get(k); v != "" {
			env = append(env, k+"="+v)
		}
	}
	return env
}

const gitOutputCap = 4194304

// GitStatus implements `aibox-preview git-status` (PV-231): exit 0 printed, 1 not a repository or failed, 5 refused.
func (r *Runner) GitStatus(args []string, stdout, stderr io.Writer) int {
	var req GitRequest
	rest := args
	for len(rest) > 0 && strings.HasPrefix(rest[0], "-") && rest[0] != "--" {
		switch rest[0] {
		case "--short", "--porcelain", "--branch-name", "--prefix":
			req.Mode = strings.TrimPrefix(rest[0], "--")
		case "--with-branch":
			req.WithBranch = true
		case "--no-renames":
			req.NoRenames = true
		case "--color":
			req.Color = true
		case "--ignored":
			req.Ignored = true
		case "--all-untracked":
			req.AllUntracked = true
		default:
			fmt.Fprintln(stderr, "usage: aibox-preview git-status (--short [--with-branch] | --porcelain [--no-renames] | --branch-name | --prefix) [--color] [--ignored] [--all-untracked] DIR [-- PATH...]")
			return 2
		}
		rest = rest[1:]
	}
	if req.Mode == "" || len(rest) == 0 {
		fmt.Fprintln(stderr, "usage: aibox-preview git-status (--short | --porcelain | --branch-name | --prefix) [options] DIR [-- PATH...]")
		return 2
	}
	req.Dir = rest[0]
	rest = rest[1:]
	if len(rest) > 0 {
		if rest[0] != "--" {
			fmt.Fprintln(stderr, "usage: aibox-preview git-status ... DIR [-- PATH...]")
			return 2
		}
		req.Paths = rest[1:]
	}
	abs, err := filepath.Abs(req.Dir)
	if err != nil {
		return 1
	}
	var g GitSafety
	if err := r.C.RawSection("gitSafety", &g); err != nil {
		fmt.Fprintln(stderr, "internal error: gitSafety")
		return 1
	}
	d := g.DecideGit(abs, osView())
	if !d.Run {
		if d.Reason == "not_repository" {
			return 1
		}
		fmt.Fprintln(stderr, g.Message(d))
		return 5
	}
	switch req.Mode {
	case "prefix":
		rel, err := filepath.Rel(d.WorkTree, abs)
		if err != nil || rel == "." {
			rel = ""
		} else {
			rel += "/"
		}
		fmt.Fprintln(stdout, Sanitize([]byte(rel), "data"))
		return 0
	case "branch-name":
		b, err := osView().Read(filepath.Join(d.GitDir, "HEAD"))
		if err != nil {
			return 1
		}
		h := strings.TrimSpace(string(b))
		if strings.HasPrefix(h, "ref: refs/heads/") {
			h = strings.TrimPrefix(h, "ref: refs/heads/")
		} else {
			h = "HEAD"
		}
		fmt.Fprintln(stdout, Sanitize([]byte(h), "data"))
		return 0
	}
	git, ok := r.LookPath("git")
	if !ok {
		fmt.Fprintln(stderr, g.Message(GitDecision{Reason: "git_missing"}))
		return 5
	}
	argv := append([]string{}, g.ArgvPrefix[1:]...)
	if req.Color {
		argv = append(argv, "-c", "color.status=always")
	}
	argv = append(argv, "status", "--ignore-submodules=all")
	if req.Mode == "short" {
		argv = append(argv, "--short")
		if req.WithBranch {
			argv = append(argv, "--branch")
		}
	} else {
		argv = append(argv, "--porcelain", "-unormal")
	}
	if req.AllUntracked {
		argv = append(argv, "--untracked-files=all")
	}
	if req.NoRenames {
		argv = append(argv, "--no-renames")
	}
	if req.Ignored {
		argv = append(argv, "--ignored=matching")
	}
	argv = append(argv, "--")
	argv = append(argv, req.Paths...)
	cmd := exec.Command(git, argv...)
	cmd.Dir = abs
	cmd.Env = gitEnv(r.Getenv, d, r.pathList())
	cw := &capWriter{limit: gitOutputCap}
	cmd.Stdout = cw
	cmd.Stderr = io.Discard
	o := procctl.RunLimited(cmd, procctl.Limit{Timeout: 5 * time.Second, KillAfter: time.Second, Ctx: r.Ctx, Session: true, Pipes: time.Second,
		OnStart: func(pid int) { cw.setKill(func() { _ = syscall.Kill(-pid, syscall.SIGKILL) }) }})
	if o.StartErr != nil || o.TimedOut || cw.over || o.Err != nil {
		return 1
	}
	class := "data"
	if req.Color {
		class = "sgr"
	}
	_, _ = io.WriteString(stdout, Sanitize(cw.buf.Bytes(), class))
	return 0
}
