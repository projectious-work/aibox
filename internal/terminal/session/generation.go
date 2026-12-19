package session

import (
	"errors"
	"os"
	"path/filepath"
	"regexp"
	"strings"

	"github.com/projectious-work/aibox/internal/terminal/plan"
)

// ConfigHome resolves $XDG_CONFIG_HOME against the home directory.
func ConfigHome(xdg, home string) string {
	if xdg != "" && filepath.IsAbs(xdg) {
		return xdg
	}
	return filepath.Join(home, ".config")
}

// Generation addresses the selected generation, generated/current/tmux.
type Generation struct{ ConfigHome string }

// Current is $XDG_CONFIG_HOME/aibox/generated/current.
func (g Generation) Current() string {
	return filepath.Join(g.ConfigHome, "aibox", "generated", "current")
}

// Dir is the tmux directory of the selected generation.
func (g Generation) Dir() string { return filepath.Join(g.Current(), "tmux") }

// Conf is the managed tmux.conf.
func (g Generation) Conf() string { return filepath.Join(g.Dir(), "tmux.conf") }

// Starter is the native starter $XDG_CONFIG_HOME/tmux/tmux.conf.
func (g Generation) Starter() string { return filepath.Join(g.ConfigHome, "tmux", "tmux.conf") }

// Present reports whether generated/current selects a generation.
func (g Generation) Present() bool {
	_, err := os.Stat(g.Conf())
	return err == nil
}

// IntegrationActive reports whether the starter holds the include line of
// TW-016, so that the user's tmux loads the generation by itself.
func (g Generation) IntegrationActive() bool {
	data, err := os.ReadFile(g.Starter())
	if err != nil {
		return false
	}
	want := "source-file -q " + g.Conf()
	for _, line := range strings.Split(string(data), "\n") {
		if strings.TrimSpace(line) == want {
			return true
		}
	}
	return false
}

// ReadFile reads a file of the generation's tmux directory, at most 1 MiB.
func (g Generation) ReadFile(name string) ([]byte, error) {
	f, err := os.Open(filepath.Join(g.Dir(), name))
	if err != nil {
		return nil, err
	}
	defer f.Close()
	buf := make([]byte, 1<<20+1)
	n, _ := f.Read(buf)
	if n > 1<<20 {
		return nil, errors.New("generated file exceeds one MiB")
	}
	return buf[:n], nil
}

var layoutLine = regexp.MustCompile(`(?m)^set-option -g @aibox_layout '([a-z][a-z0-9-]*)'$`)
var prefixLine = regexp.MustCompile(`(?m)^set-option -g prefix '([^']+)'$`)

// DefaultLayout is the layout of the generation (the option @aibox_layout of
// its tmux.conf); dev where the file does not say.
func (g Generation) DefaultLayout() string {
	if data, err := g.ReadFile("tmux.conf"); err == nil {
		if m := layoutLine.FindSubmatch(data); m != nil {
			return string(m[1])
		}
	}
	return "dev"
}

// Prefix is the configured prefix key of the generation.
func (g Generation) Prefix() string {
	if data, err := g.ReadFile("tmux.conf"); err == nil {
		if m := prefixLine.FindSubmatch(data); m != nil {
			return string(m[1])
		}
	}
	return "C-g"
}

// Plan reads plan.<layout>.json of the generation.
func (g Generation) Plan(layout string) (plan.Plan, error) {
	if !plan.ValidLayout(layout) {
		return plan.Plan{}, plan.UnknownLayoutError(layout)
	}
	data, err := g.ReadFile("plan." + layout + ".json")
	if err != nil {
		return plan.Plan{}, err
	}
	return plan.Parse(data)
}

var dropInName = regexp.MustCompile(`^[a-z][a-z0-9-]{0,31}$`)

// DropIn returns the path of the user layout script ~/.config/tmux/layouts/<name>.sh
// where name is a valid drop-in name and the file is an executable regular
// file owned by the user and not writable by group or others (TW-037).
func DropIn(configHome, name string, uid int) (string, bool) {
	if !dropInName.MatchString(name) {
		return "", false
	}
	path := filepath.Join(configHome, "tmux", "layouts", name+".sh")
	info, err := os.Lstat(path)
	if err != nil || !info.Mode().IsRegular() || info.Mode().Perm()&0o111 == 0 || info.Mode().Perm()&0o022 != 0 {
		return "", false
	}
	if !ownedBy(info, uid) {
		return "", false
	}
	return path, true
}

// HasThemePart reports whether the selected generation holds the theme part (tmux/palette.conf).
func (g Generation) HasThemePart() bool {
	_, err := os.Stat(filepath.Join(g.Dir(), "palette.conf"))
	return err == nil
}
