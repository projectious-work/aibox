// Package previewcopy implements aibox-copy (workspace-preview@v3 PV-092 to PV-094): standard input to the
// clipboard of the machine that holds the terminal, through the tmux buffer or one OSC 52 write, never through a
// desktop clipboard program and never with a network connection.
package previewcopy

import (
	"encoding/base64"
	"strings"
)

// MaxBytes is the payload limit (clipboard.maxBytes).
const MaxBytes = 75000

// Action is one recorded destination action (the shape of fixtures/clipboard/cases.golden.json).
type Action struct {
	Dest       string   `json:"dest"`
	Argv       []string `json:"argv,omitempty"`
	StdinBytes *int     `json:"stdinBytes,omitempty"`
	Sequence   string   `json:"sequence,omitempty"`
}

// Outcome is the result of Copy.
type Outcome struct {
	Exit    int      `json:"exit"`
	Actions []Action `json:"actions"`
	Stderr  *string  `json:"stderr"`
}

// Env describes the destinations the process can reach.
type Env struct {
	Tmux       bool // TMUX is set
	TmuxBinary bool // tmux is executable
	TTY        bool // the controlling terminal can be opened for writing
}

// Sink performs the two destination actions.
type Sink interface {
	LoadTmuxBuffer(payload []byte) error
	WriteTTY(seq []byte) error
}

func str(s string) *string { return &s }

// Sequence returns the OSC 52 write sequence for a payload; inside tmux it is wrapped as DCS passthrough.
func Sequence(payload []byte, tmux bool) string {
	direct := "\x1b]52;c;" + base64.StdEncoding.EncodeToString(payload) + "\x07"
	if tmux {
		return "\x1bPtmux;" + strings.ReplaceAll(direct, "\x1b", "\x1b\x1b") + "\x1b\\"
	}
	return direct
}

// Copy applies the rules of clipboard.rules to a payload. maxBytes is the limit in force (1 to MaxBytes).
func Copy(payload []byte, maxBytes int, env Env, sink Sink) Outcome {
	out := Outcome{Actions: []Action{}}
	if maxBytes > MaxBytes || maxBytes < 1 {
		out.Exit, out.Stderr = 2, str("usage")
		return out
	}
	if len(payload) == 0 {
		return out
	}
	if len(payload) > maxBytes {
		out.Exit, out.Stderr = 3, str("payload_too_large")
		return out
	}
	attempted := false
	if env.Tmux && env.TmuxBinary {
		attempted = true
		n := len(payload)
		out.Actions = append(out.Actions, Action{Dest: "tmux-buffer", Argv: []string{"tmux", "load-buffer", "-w", "-"}, StdinBytes: &n})
		if sink.LoadTmuxBuffer(payload) == nil {
			return out
		}
	}
	if env.TTY {
		seq := Sequence(payload, env.Tmux)
		out.Actions = append(out.Actions, Action{Dest: "tty-osc52", Sequence: seq})
		if sink.WriteTTY([]byte(seq)) == nil {
			return out
		}
		out.Exit, out.Stderr = 4, str("destination_failed")
		return out
	}
	out.Exit = 4
	if attempted {
		out.Stderr = str("destination_failed")
	} else {
		out.Stderr = str("no_destination")
	}
	return out
}
