// Package signals records and reads the terminal signals of terminal-workspace@v3 TW-283 (terminal-signals.json).
package signals

import (
	"context"
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"time"
)

var colorfgbgPattern = regexp.MustCompile(`^[0-9]{1,3}(;[0-9]{1,3}){0,2}$`)

// Signals is terminal-signals.json (TW-283, schemas/terminal-signals.schema.json).
type Signals struct {
	Colorfgbg *string `json:"colorfgbg"`
	NoColor   bool    `json:"noColor"`
	Italic    *bool   `json:"italic"`
}

// SignalsPath is $XDG_STATE_HOME/aibox/terminal-signals.json.
func SignalsPath(stateHome, home string) string {
	if stateHome == "" || !filepath.IsAbs(stateHome) {
		stateHome = filepath.Join(home, ".local", "state")
	}
	return filepath.Join(stateHome, "aibox", "terminal-signals.json")
}

// ProbeItalic reports whether the terminfo entry of term holds sitm= and ritm= (`infocmp -1`); nil where TERM is unset or the probe failed.
func ProbeItalic(term string) *bool {
	if term == "" {
		return nil
	}
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()
	out, err := exec.CommandContext(ctx, "infocmp", "-1", "--", term).Output()
	if err != nil {
		return nil
	}
	has := func(cap string) bool {
		for _, l := range strings.Split(string(out), "\n") {
			if strings.HasPrefix(strings.TrimSpace(l), cap+"=") {
				return true
			}
		}
		return false
	}
	v := has("sitm") && has("ritm")
	return &v
}

// CollectSignals builds the record from the environment values of the shell that runs the session helper.
func CollectSignals(colorfgbg, noColor, term string, probe func(string) *bool) Signals {
	var s Signals
	if colorfgbgPattern.MatchString(colorfgbg) {
		s.Colorfgbg = &colorfgbg
	}
	s.NoColor = noColor != ""
	if probe != nil {
		s.Italic = probe(term)
	}
	return s
}

// RecordSignals writes the file by a temporary file and a rename, mode 0600 (TW-283).
func RecordSignals(path string, s Signals) error {
	dir := filepath.Dir(path)
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return err
	}
	data, err := json.MarshalIndent(s, "", "  ")
	if err != nil {
		return err
	}
	tmp, err := os.CreateTemp(dir, ".terminal-signals-*")
	if err != nil {
		return err
	}
	name := tmp.Name()
	defer os.Remove(name)
	if err := tmp.Chmod(0o600); err != nil {
		tmp.Close()
		return err
	}
	if _, err := tmp.Write(append(data, '\n')); err != nil {
		tmp.Close()
		return err
	}
	if err := tmp.Close(); err != nil {
		return err
	}
	return os.Rename(name, path)
}

// ReadSignals reads the file; an absent or invalid file gives the defaults (null, false, null).
func ReadSignals(path string) Signals {
	data, err := os.ReadFile(path)
	if err != nil || len(data) > 4096 {
		return Signals{}
	}
	var members map[string]json.RawMessage
	if json.Unmarshal(data, &members) != nil || len(members) != 3 {
		return Signals{}
	}
	var raw struct {
		Colorfgbg *string `json:"colorfgbg"`
		NoColor   *bool   `json:"noColor"`
		Italic    *bool   `json:"italic"`
	}
	for _, k := range []string{"colorfgbg", "noColor", "italic"} {
		if _, ok := members[k]; !ok {
			return Signals{}
		}
	}
	if json.Unmarshal(data, &raw) != nil || raw.NoColor == nil {
		return Signals{}
	}
	if raw.Colorfgbg != nil && !colorfgbgPattern.MatchString(*raw.Colorfgbg) {
		return Signals{}
	}
	return Signals{Colorfgbg: raw.Colorfgbg, NoColor: *raw.NoColor, Italic: raw.Italic}
}
