// Package status implements aibox-status: the collectors behind
// `--plugin-json NAME`, the provider status poll and the row builder of
// `list` (terminal-workspace@v1 TW-112 to TW-119). Collectors read the
// procfs, the cgroup file system and the log files directly, never run an
// external program and never write.
package status

import (
	"bufio"
	"bytes"
	"encoding/json"
	"io"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"time"
	"unicode"
)

// Limits of status.limits.
const (
	MaxProcEntries  = 4096
	MaxFileBytes    = 64 * 1024
	MaxSegmentChars = 64
	Unavailable     = "unavailable"
)

// PluginJSON is the object of `aibox-status --plugin-json NAME`
// (status.pluginJson). Every value is a string except degraded.
type PluginJSON struct {
	Name     string `json:"name"`
	Value    string `json:"value"`
	Health   string `json:"health"`
	Icon     string `json:"icon"`
	Degraded bool   `json:"degraded"`
}

// Reader gathers the inputs of the collectors.
type Reader struct {
	ProcRoot, CgroupRoot string
	// LogDir is ${XDG_STATE_HOME:-$HOME/.local/state}/aibox/logs.
	LogDir string
	// Cwd locates ./context/migrations/pending for aibox_mig.
	Cwd string
	Now func() time.Time
}

// Segments names the collector segments (status.segments.aibox minus the layout ones).
var Segments = []string{"aibox_log", "aibox_oom", "aibox_proc", "aibox_ai", "aibox_mcp", "aibox_mig"}

var icons = map[string]string{"aibox_log": "LOG", "aibox_oom": "OOM", "aibox_proc": "PROC", "aibox_ai": "AI", "aibox_mcp": "MCP", "aibox_mig": "MIG"}

// AgentBinaries are the harness binaries of the catalog counted by aibox_ai.
var AgentBinaries = []string{"claude", "codex", "gemini", "cursor-agent", "aider", "cn", "continue", "copilot", "opencode", "hermes", "tau", "vibe", "pi", "grok", "mistral", "deepseek", "cohere"}

// ReadBounded reads at most MaxFileBytes of a regular file.
func ReadBounded(path string) ([]byte, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	return io.ReadAll(io.LimitReader(f, MaxFileBytes))
}

// Collect returns the plugin object of one collector. A value that cannot be
// read is the string "unavailable" with the health info (TW-113).
func (r Reader) Collect(name string) (PluginJSON, bool) {
	icon, known := icons[name]
	if !known {
		return PluginJSON{}, false
	}
	out := PluginJSON{Name: name, Value: Unavailable, Health: "info", Icon: icon}
	switch name {
	case "aibox_log":
		r.log(&out)
	case "aibox_oom":
		r.oom(&out)
	case "aibox_proc":
		r.proc(&out)
	case "aibox_ai":
		r.ai(&out)
	case "aibox_mcp":
		r.mcp(&out)
	case "aibox_mig":
		r.mig(&out)
	}
	return out, true
}

func numericEntries(root string) ([]string, bool) {
	d, err := os.Open(root)
	if err != nil {
		return nil, false
	}
	defer d.Close()
	names, _ := d.Readdirnames(MaxProcEntries * 2)
	truncated := len(names) > MaxProcEntries
	var pids []string
	seen := 0
	for _, n := range names {
		if seen >= MaxProcEntries {
			truncated = true
			break
		}
		seen++
		if _, err := strconv.Atoi(n); err == nil {
			pids = append(pids, n)
		}
	}
	sort.Strings(pids)
	return pids, truncated
}

func (r Reader) proc(out *PluginJSON) {
	pids, truncated := numericEntries(r.ProcRoot)
	if len(pids) == 0 {
		return
	}
	threads := 0
	for _, pid := range pids {
		data, err := ReadBounded(filepath.Join(r.ProcRoot, pid, "status"))
		if err != nil {
			continue
		}
		for _, line := range strings.Split(string(data), "\n") {
			if v, ok := strings.CutPrefix(line, "Threads:"); ok {
				if n, err := strconv.Atoi(strings.TrimSpace(v)); err == nil && n > 0 {
					threads += n
				}
				break
			}
		}
	}
	out.Value = strconv.Itoa(len(pids)) + "p/" + strconv.Itoa(threads) + "t"
	out.Health, out.Degraded = "ok", truncated
	if truncated {
		out.Health = "warning"
	}
}

func commOf(root, pid string) string {
	data, err := ReadBounded(filepath.Join(root, pid, "comm"))
	if err != nil {
		return ""
	}
	return sanitizeText(strings.TrimSpace(string(data)))
}

func ppidOf(root, pid string) string {
	data, err := ReadBounded(filepath.Join(root, pid, "stat"))
	if err != nil {
		return ""
	}
	// pid (comm) state ppid ...: comm may contain spaces and parentheses
	s := string(data)
	i := strings.LastIndexByte(s, ')')
	if i < 0 {
		return ""
	}
	f := strings.Fields(s[i+1:])
	if len(f) < 2 {
		return ""
	}
	return f[1]
}

func (r Reader) ai(out *PluginJSON) {
	pids, truncated := numericEntries(r.ProcRoot)
	if len(pids) == 0 {
		return
	}
	match := map[string]string{}
	for _, pid := range pids {
		c := commOf(r.ProcRoot, pid)
		for _, b := range AgentBinaries {
			if c == b {
				match[pid] = c
			}
		}
	}
	families := 0
	for pid, c := range match {
		if parent, ok := match[ppidOf(r.ProcRoot, pid)]; ok && parent == c {
			continue
		}
		families++
	}
	out.Value, out.Health, out.Degraded = strconv.Itoa(families), "ok", truncated
	if families == 0 {
		out.Health = "info"
	}
}

func (r Reader) mcp(out *PluginJSON) {
	pids, truncated := numericEntries(r.ProcRoot)
	if len(pids) == 0 {
		return
	}
	n := 0
	for _, pid := range pids {
		data, err := ReadBounded(filepath.Join(r.ProcRoot, pid, "cmdline"))
		if err != nil {
			continue
		}
		cmd := string(data)
		if strings.Contains(cmd, "processkit") && strings.Contains(cmd, "mcp") {
			n++
		}
	}
	out.Value, out.Degraded = strconv.Itoa(n), truncated
	out.Health = "ok"
	if n == 0 {
		out.Health = "warning"
	}
}

func (r Reader) mig(out *PluginJSON) {
	if r.Cwd == "" {
		return
	}
	entries, err := os.ReadDir(filepath.Join(r.Cwd, "context", "migrations", "pending"))
	if err != nil {
		return
	}
	n := 0
	for _, e := range entries {
		if !e.IsDir() && !strings.HasPrefix(e.Name(), ".") {
			n++
		}
	}
	out.Value, out.Health = strconv.Itoa(n), "ok"
	if n > 0 {
		out.Health = "warning"
	}
}

func (r Reader) oom(out *PluginJSON) {
	data, err := ReadBounded(filepath.Join(r.CgroupRoot, "memory.events"))
	if err != nil {
		return
	}
	sc := bufio.NewScanner(bytes.NewReader(data))
	for sc.Scan() {
		f := strings.Fields(sc.Text())
		if len(f) == 2 && f[0] == "oom_kill" {
			if n, err := strconv.ParseUint(f[1], 10, 32); err == nil {
				out.Value, out.Health = strconv.FormatUint(n, 10), "ok"
				if n > 0 {
					out.Health = "error"
				}
			}
			return
		}
	}
}

func (r Reader) uptime() (time.Duration, bool) {
	data, err := ReadBounded(filepath.Join(r.ProcRoot, "uptime"))
	if err != nil {
		return 0, false
	}
	f := strings.Fields(string(data))
	if len(f) == 0 {
		return 0, false
	}
	secs, err := strconv.ParseFloat(f[0], 64)
	if err != nil || secs < 0 {
		return 0, false
	}
	return time.Duration(secs * float64(time.Second)), true
}

// log counts the error and warn events of aibox.log and session.log inside the
// window: the shorter of the uptime and 24 hours (status.collectors).
func (r Reader) log(out *PluginJSON) {
	window := 24 * time.Hour
	if up, ok := r.uptime(); ok && up < window {
		window = up
	}
	since := r.Now().Add(-window)
	found := false
	warns, errs := 0, 0
	for _, name := range []string{"aibox.log", "session.log"} {
		data, err := tailBounded(filepath.Join(r.LogDir, name))
		if err != nil {
			continue
		}
		found = true
		for _, line := range bytes.Split(data, []byte("\n")) {
			var ev struct {
				Timestamp string `json:"timestamp"`
				Severity  string `json:"severity"`
			}
			if json.Unmarshal(line, &ev) != nil || (ev.Severity != "warn" && ev.Severity != "error") {
				continue
			}
			if ts, err := time.Parse(time.RFC3339Nano, ev.Timestamp); err != nil || ts.Before(since) {
				continue
			}
			if ev.Severity == "error" {
				errs++
			} else {
				warns++
			}
		}
	}
	if !found {
		return
	}
	out.Value = strconv.Itoa(errs + warns)
	switch {
	case errs > 0:
		out.Health = "error"
	case warns > 0:
		out.Health = "warning"
	default:
		out.Health = "ok"
	}
}

// tailBounded returns the last MaxFileBytes of a regular file, starting at a line boundary.
func tailBounded(path string) ([]byte, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	info, err := f.Stat()
	if err != nil || !info.Mode().IsRegular() {
		return nil, os.ErrInvalid
	}
	start := int64(0)
	if info.Size() > MaxFileBytes {
		start = info.Size() - MaxFileBytes
	}
	buf := make([]byte, info.Size()-start)
	n, _ := f.ReadAt(buf, start)
	buf = buf[:n]
	if start > 0 {
		if i := bytes.IndexByte(buf, '\n'); i >= 0 {
			buf = buf[i+1:]
		}
	}
	return buf, nil
}

func sanitizeText(s string) string {
	return strings.Map(func(r rune) rune {
		if unicode.Is(unicode.Cc, r) {
			return -1
		}
		return r
	}, s)
}

// Display makes a value safe for a status segment: control characters are
// removed, the text is cut at 64 characters and every `#` is doubled so that
// tmux never interprets it (TW-118).
func Display(s string) string {
	s = sanitizeText(s)
	if r := []rune(s); len(r) > MaxSegmentChars {
		s = string(r[:MaxSegmentChars])
	}
	return strings.ReplaceAll(s, "#", "##")
}

// Encode returns the one-line JSON object of a plugin result.
func (p PluginJSON) Encode() []byte {
	b, _ := json.Marshal(p)
	return append(b, '\n')
}
