package preview

import (
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
	"time"

	"github.com/projectious-work/aibox/internal/procctl"
)

// GitSafety is gitSafety of the contract (workspace-preview@v3, PV-231).
type GitSafety struct {
	ConfigAllowlist struct {
		Keys     []string `json:"keys"`
		Families []struct {
			Section           string   `json:"section"`
			Subsection        string   `json:"subsection"`
			ExceptNames       []string `json:"exceptNames"`
			ExceptSubsections []string `json:"exceptSubsections"`
		} `json:"families"`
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
	Run       bool
	Reason    string // refusal id, or not_repository
	Key       string // the configuration key of repository_config_unsafe
	GitDir    string
	CommonDir string
	WorkTree  string
}

// CfgKey is one key of a configuration file as git's parser sees it.
type CfgKey struct {
	Section string  // lower case; a legacy header [a.b] keeps its dot here
	Sub     *string // the subsection as written (a backslash escapes the next character), nil without one
	Name    string  // lower case
	Value   *string // nil for a key without a value
}

// Full is `section[.subsection].name`.
func (k CfgKey) Full() string {
	if k.Sub != nil {
		return k.Section + "." + *k.Sub + "." + k.Name
	}
	return k.Section + "." + k.Name
}

func gitSpace(c byte) bool {
	return c == ' ' || c == '\t' || c == '\n' || c == '\v' || c == '\f' || c == '\r'
}
func gitKeyChar(c byte) bool {
	return c == '-' || (c >= '0' && c <= '9') || (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z')
}
func gitAlpha(c byte) bool { return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') }

// ParseConfigKeys reads the keys of a git configuration file the way git's own parser does (config.c
// git_parse_source: a stream of tokens, not of lines), without evaluating anything: a key may follow a section
// header on its line, a value may be quoted or continued with a trailing backslash, a comment ends at the line end.
// ok is false where git reports a syntax error and for a key before the first section header (git accepts that;
// a refusal is the safe side).
func ParseConfigKeys(text string) (keys []CfgKey, ok bool) {
	s := strings.ReplaceAll(text, "\r\n", "\n")
	n := len(s)
	i := 0
	sec := ""
	var sub *string
	have, comment := false, false
	for i < n {
		c := s[i]
		i++
		switch {
		case c == '\n':
			comment = false
			continue
		case comment || gitSpace(c):
			continue
		case c == '#' || c == ';':
			comment = true
			continue
		case c == '[':
			name := []byte{}
			sub = nil
			closed := false
			for !closed {
				if i >= n {
					return keys, false
				}
				c = s[i]
				i++
				switch {
				case c == ']':
					closed = true
				case gitSpace(c): // [base "sub"]
					for {
						if c == '\n' || i >= n {
							return keys, false
						}
						c = s[i]
						i++
						if !gitSpace(c) {
							break
						}
					}
					if c != '"' {
						return keys, false
					}
					var sb []byte
					for {
						if i >= n {
							return keys, false
						}
						c = s[i]
						i++
						if c == '\n' {
							return keys, false
						}
						if c == '"' {
							break
						}
						if c == '\\' {
							if i >= n {
								return keys, false
							}
							c = s[i]
							i++
							if c == '\n' {
								return keys, false
							}
						}
						sb = append(sb, c)
					}
					if i >= n || s[i] != ']' {
						return keys, false
					}
					i++
					str := string(sb)
					sub = &str
					closed = true
				case gitKeyChar(c) || c == '.':
					name = append(name, strings.ToLower(string(c))[0])
				default:
					return keys, false
				}
			}
			if len(name) == 0 {
				return keys, false
			}
			sec, have = string(name), true
			continue
		}
		if !gitAlpha(c) || !have {
			return keys, false
		}
		key := []byte{strings.ToLower(string(c))[0]}
		for i < n && gitKeyChar(s[i]) {
			key = append(key, strings.ToLower(string(s[i]))[0])
			i++
		}
		for i < n && (s[i] == ' ' || s[i] == '\t') {
			i++
		}
		if i >= n || s[i] == '\n' {
			keys = append(keys, CfgKey{sec, sub, string(key), nil})
			continue
		}
		if s[i] != '=' {
			return keys, false
		}
		i++
		var val []byte
		quote, cm := false, false
		space := 0
		for {
			if i >= n {
				if quote {
					return keys, false
				}
				break
			}
			c = s[i]
			i++
			if c == '\n' {
				if quote {
					return keys, false
				}
				break
			}
			if cm {
				continue
			}
			if gitSpace(c) && !quote {
				if len(val) > 0 {
					space++
				}
				continue
			}
			if !quote && (c == ';' || c == '#') {
				cm = true
				continue
			}
			for ; space > 0; space-- {
				val = append(val, ' ')
			}
			if c == '\\' {
				if i >= n {
					return keys, false
				}
				c = s[i]
				i++
				switch c {
				case '\n':
					continue
				case 't':
					c = '\t'
				case 'b':
					c = '\b'
				case 'n':
					c = '\n'
				case '\\', '"':
				default:
					return keys, false
				}
				val = append(val, c)
				continue
			}
			if c == '"' {
				quote = !quote
				continue
			}
			val = append(val, c)
		}
		v := string(val)
		keys = append(keys, CfgKey{sec, sub, string(key), &v})
	}
	return keys, true
}

// globMatch is a case-insensitive match where `*` stands for any run of characters.
func globMatch(pat, s string) bool {
	pat, s = strings.ToLower(pat), strings.ToLower(s)
	parts := strings.Split(pat, "*")
	if len(parts) == 1 {
		return pat == s
	}
	if !strings.HasPrefix(s, parts[0]) {
		return false
	}
	s = s[len(parts[0]):]
	for _, p := range parts[1 : len(parts)-1] {
		i := strings.Index(s, p)
		if i < 0 {
			return false
		}
		s = s[i+len(p):]
	}
	return strings.HasSuffix(s, parts[len(parts)-1]) && len(s) >= len(parts[len(parts)-1])
}

// allowed is configAllowlist: an exact key of `keys` or a key of a family that is not excepted.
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
	for _, f := range g.ConfigAllowlist.Families {
		if f.Section != k.Section || (k.Sub != nil && f.Subsection != "any") {
			continue
		}
		excepted := false
		for _, e := range f.ExceptNames {
			excepted = excepted || globMatch(e, k.Name)
		}
		if k.Sub != nil {
			for _, e := range f.ExceptSubsections {
				excepted = excepted || globMatch(e, *k.Sub)
			}
		}
		if !excepted {
			return true
		}
	}
	return false
}

func coreBareFalse(v *string) bool {
	if v == nil {
		return false
	}
	switch strings.ToLower(*v) {
	case "false", "no", "off", "0":
		return true
	}
	return false
}

// fsView is how the decision looks at the file system; tests may replace it.
type fsView struct {
	Lstat func(string) (os.FileInfo, error)
	Read  func(string) ([]byte, error)
	Uid   int
	// Foreign names paths that belong to another user (tests only); nil: none.
	Foreign func(string) bool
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

func (v fsView) mine(path string, fi os.FileInfo) bool {
	if v.Foreign != nil && v.Foreign(path) {
		return false
	}
	st, ok := fi.Sys().(*syscall.Stat_t)
	return ok && int(st.Uid) == v.Uid
}

// walk follows a path component by component from `/` with lstat: every component must be a directory and none a
// symbolic link; `..` applies to a component that was just checked. rel is relative to base.
func (v fsView) walk(base, rel string) (string, os.FileInfo, bool) {
	p := rel
	if !strings.HasPrefix(rel, "/") {
		p = base + "/" + rel
	}
	cur := "/"
	var last os.FileInfo
	for _, c := range strings.Split(p, "/") {
		switch c {
		case "", ".":
			continue
		case "..":
			cur = filepath.Dir(cur)
			continue
		}
		cur = filepath.Join(cur, c)
		fi, err := v.Lstat(cur)
		if err != nil || !fi.IsDir() || fi.Mode()&os.ModeSymlink != 0 {
			return "", nil, false
		}
		last = fi
	}
	if last == nil {
		fi, err := v.Lstat(cur)
		if err != nil || !fi.IsDir() {
			return "", nil, false
		}
		last = fi
	}
	return cur, last, true
}

// oneLine returns the text of a file that holds exactly one non-empty line of at most 4096 bytes.
func oneLine(b []byte) (string, bool) {
	if len(b) == 0 || len(b) > 4096 {
		return "", false
	}
	s := strings.TrimSuffix(string(b), "\n")
	if s == "" || strings.ContainsAny(s, "\n\x00") {
		return "", false
	}
	return s, true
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
	link := GitDecision{Reason: "gitdir_link"}
	wt := filepath.Dir(gitPath)
	var gd, cd string
	type owned struct {
		path string
		fi   os.FileInfo
	}
	var own []owned
	wfi, werr := v.Lstat(wt)
	switch {
	case fi.Mode()&os.ModeSymlink == 0 && fi.IsDir():
		gd, cd = gitPath, gitPath
		if _, err := v.Lstat(filepath.Join(gd, "commondir")); err == nil {
			return link
		}
		own = append(own, owned{gitPath, fi})
		if gfi, err := v.Lstat(gd); err == nil {
			own = append(own, owned{gd, gfi})
		}
	case fi.Mode().IsRegular():
		// the link of a linked worktree or a submodule directory: `gitdir: <path>`, resolved without following a link
		text, err := v.Read(gitPath)
		line, ok := oneLine(text)
		if err != nil || !ok || !strings.HasPrefix(line, "gitdir: ") {
			return link
		}
		var gfi os.FileInfo
		gd, gfi, ok = v.walk(wt, strings.TrimPrefix(line, "gitdir: "))
		if !ok {
			return link
		}
		cd = gd
		own = append(own, owned{gitPath, fi}, owned{gd, gfi})
		if cfi, err := v.Lstat(filepath.Join(gd, "commondir")); err == nil {
			if !cfi.Mode().IsRegular() {
				return link
			}
			ctext, err := v.Read(filepath.Join(gd, "commondir"))
			cline, ok := oneLine(ctext)
			if err != nil || !ok {
				return link
			}
			var cdfi os.FileInfo
			cd, cdfi, ok = v.walk(gd, cline)
			if !ok {
				return link
			}
			bfi, err := v.Lstat(filepath.Join(gd, "gitdir"))
			if err != nil || !bfi.Mode().IsRegular() {
				return link
			}
			btext, err := v.Read(filepath.Join(gd, "gitdir"))
			bline, ok := oneLine(btext)
			if err != nil || !ok {
				return link
			}
			if !strings.HasPrefix(bline, "/") {
				bline = filepath.Join(gd, bline)
			}
			if filepath.Clean(bline) != gitPath {
				return link
			}
			own = append(own, owned{cd, cdfi}, owned{filepath.Join(gd, "commondir"), cfi}, owned{filepath.Join(gd, "gitdir"), bfi})
		}
	default:
		return link
	}
	if werr != nil || !v.mine(wt, wfi) {
		return GitDecision{Reason: "foreign_owner"}
	}
	for _, o := range own {
		if !v.mine(o.path, o.fi) {
			return GitDecision{Reason: "foreign_owner"}
		}
	}
	// config of the common directory, then config.worktree of the git directory: the same allowlist
	for i, name := range []string{filepath.Join(cd, "config"), filepath.Join(gd, "config.worktree")} {
		unusable := "config_unreadable"
		if i == 1 {
			unusable = "config_worktree"
		}
		cfi, err := v.Lstat(name)
		if err != nil {
			if i == 1 && os.IsNotExist(err) {
				continue
			}
			return GitDecision{Reason: unusable}
		}
		if !cfi.Mode().IsRegular() {
			return GitDecision{Reason: unusable}
		}
		if !v.mine(name, cfi) {
			if i == 0 {
				return GitDecision{Reason: "foreign_owner"}
			}
			return GitDecision{Reason: unusable}
		}
		text, err := v.Read(name)
		if err != nil {
			return GitDecision{Reason: unusable}
		}
		keys, ok := ParseConfigKeys(string(text))
		if !ok {
			return GitDecision{Reason: unusable}
		}
		for _, k := range keys {
			if !g.allowed(k) {
				full := Sanitize([]byte(k.Full()), "data")
				if len(full) > 64 {
					full = full[:64]
				}
				return GitDecision{Reason: "repository_config_unsafe", Key: full}
			}
			if k.Section == "core" && k.Sub == nil && k.Name == "bare" && !coreBareFalse(k.Value) {
				return GitDecision{Reason: "bare_repository"}
			}
		}
	}
	return GitDecision{Run: true, GitDir: gd, CommonDir: cd, WorkTree: wt}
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
	common := d.CommonDir
	if common == "" {
		common = d.GitDir
	}
	env := []string{"PATH=" + searchPath, "GIT_DIR=" + d.GitDir, "GIT_COMMON_DIR=" + common, "GIT_WORK_TREE=" + d.WorkTree,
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

// gitTimeout is the bound of one git child (gitSafety.bounds); tests shorten it.
var gitTimeout = 5 * time.Second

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
	argv := []string{"--git-dir=" + d.GitDir, "--work-tree=" + d.WorkTree}
	argv = append(argv, g.ArgvPrefix[1:]...)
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
	o := procctl.RunLimited(cmd, procctl.Limit{Timeout: gitTimeout, KillAfter: time.Second, Ctx: r.Ctx, Session: true, Pipes: time.Second,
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
