package render

import (
	_ "embed"
	"encoding/json"
	"errors"
	"regexp"
	"sort"
	"strings"
)

//go:embed data/tmux-default-bindings.json
var defaultBindingsJSON []byte

var defaultBinding = regexp.MustCompile(`^bind-key\s+(?:-r\s+)?-T\s+(\S+)\s+(\S+)\s+(.*)$`)

func defaultBindings() map[[2]string]string {
	var doc struct {
		Lines []string `json:"lines"`
	}
	_ = json.Unmarshal(defaultBindingsJSON, &doc)
	out := map[[2]string]string{}
	for _, l := range doc.Lines {
		if m := defaultBinding.FindStringSubmatch(l); m != nil {
			out[[2]string{m[1], m[2]}] = l
		}
	}
	return out
}

// ResetCommands is the pure form of TW-201 (render.reloadSteps): from the
// previous bindings (table, key), the names of the options the previous
// tmux.conf set and the path of the candidate tmux.conf.
func ResetCommands(previous [][2]string, previousOptions, previousEnvironment []string, candidate string) []string {
	defaults := defaultBindings()
	var cmds []string
	for _, b := range previous {
		if b[0] == "aibox_layouts" {
			continue
		}
		cmds = append(cmds, "unbind-key -T "+b[0]+" "+b[1])
		if line, ok := defaults[b]; ok {
			cmds = append(cmds, line)
		}
	}
	cmds = append(cmds, "unbind-key -a -T aibox_layouts")
	names := append([]string{}, previousOptions...)
	sort.Strings(names)
	for _, n := range names {
		cmds = append(cmds, "set-option -gu "+n)
	}
	env := append([]string{}, previousEnvironment...)
	sort.Strings(env)
	for _, n := range env {
		cmds = append(cmds, "set-environment -gu "+n)
	}
	cmds = append(cmds, "set-hook -gu pane-died[90]", "source-file "+candidate)
	return cmds
}

func reloadSteps(prevKeymap, prevConf, prevPalette []byte, newConf string) ([]string, error) {
	var prev [][2]string
	if len(prevKeymap) > 0 {
		var km []KeyBinding
		if err := json.Unmarshal(prevKeymap, &km); err != nil {
			return nil, errors.New("the previous keymap.json is not valid: " + err.Error())
		}
		for _, k := range km {
			prev = append(prev, [2]string{k.Table, k.Key})
		}
	}
	options := optionNames(prevConf)
	have := map[string]bool{}
	for _, o := range options {
		have[o] = true
	}
	opts, env := paletteState(prevPalette)
	for _, o := range opts {
		if !have[o] {
			options = append(options, o)
		}
	}
	sort.Strings(options)
	return ResetCommands(prev, options, env, newConf), nil
}

// reloadStepTolerates reports whether the failure of a reset step is no error:
// `unbind-key -a -T aibox_layouts` fails with "table aibox_layouts doesn't
// exist" where the previous generation had no layout table, and an unbound key
// or an unset option that the running server never had is already reset.
// Every other failure of a step is a failed reload (TW-196). See the reading
// R-reset-tolerance in the dev note.
func reloadStepTolerates(step, stderr string) bool {
	switch {
	case strings.HasPrefix(step, "unbind-key"):
		return strings.Contains(stderr, "doesn't exist") || strings.Contains(stderr, "unknown key")
	case strings.HasPrefix(step, "set-option -gu"), strings.HasPrefix(step, "set-hook -gu"):
		return strings.Contains(stderr, "unknown option") || strings.Contains(stderr, "invalid option")
	}
	return false
}

var paletteSet = regexp.MustCompile(`^set -g[F]? (\S+) `)
var paletteEnv = regexp.MustCompile(`^set-environment -g (\S+) `)

// paletteState returns the option names and the environment variable names that a palette.conf sets (TW-201).
func paletteState(palette []byte) (options, env []string) {
	seen := map[string]bool{}
	for _, line := range strings.Split(string(palette), "\n") {
		if m := paletteSet.FindStringSubmatch(line); m != nil && !seen["o"+m[1]] {
			seen["o"+m[1]] = true
			options = append(options, m[1])
		} else if m := paletteEnv.FindStringSubmatch(line); m != nil && !seen["e"+m[1]] {
			seen["e"+m[1]] = true
			env = append(env, m[1])
		}
	}
	sort.Strings(options)
	sort.Strings(env)
	return
}
