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
func ResetCommands(previous [][2]string, previousOptions []string, candidate string) []string {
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
	cmds = append(cmds, "set-hook -gu pane-died[90]", "source-file "+candidate)
	return cmds
}

func reloadSteps(prevKeymap, prevConf []byte, newConf string) ([]string, error) {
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
	return ResetCommands(prev, optionNames(prevConf), newConf), nil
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
