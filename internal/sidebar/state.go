package sidebar

import (
	"regexp"
	"strconv"
	"time"
)

// State is the derived state of a listed pane (SB-022 to SB-026).
type State struct {
	State      string  `json:"state"`
	Reason     string  `json:"reason"`
	ObservedAt *string `json:"observedAt"`
	AgeSeconds *int64  `json:"ageSeconds"`
	Stale      bool    `json:"stale"`
}

var updatedRe = regexp.MustCompile(`^[0-9]{1,12}$`)

// ISO formats Unix seconds as an RFC 3339 UTC timestamp without fractions.
func ISO(ts int64) string { return time.Unix(ts, 0).UTC().Format("2006-01-02T15:04:05Z") }

// ParseTS parses ISO output; ok is false for another form.
func ParseTS(s string) (int64, bool) {
	if !isoRe.MatchString(s) {
		return 0, false
	}
	t, err := time.Parse("2006-01-02T15:04:05Z", s)
	if err != nil {
		return 0, false
	}
	return t.Unix(), true
}

var isoRe = regexp.MustCompile(`^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$`)

func ptr[T any](v T) *T { return &v }

// DeriveState derives the state of a pane; it returns nil where the pane is not listed (SB-021).
func DeriveState(r Row, now int64) *State {
	if r.Role == "sidebar" || !(r.Role == "harness" || r.Harness != "") {
		return nil
	}
	base := State{State: "unknown", Reason: "no_signal"}
	var ts int64
	hasTS := false
	if updatedRe.MatchString(r.Updated) {
		ts, _ = strconv.ParseInt(r.Updated, 10, 64)
		hasTS = true
	}
	if r.Dead == 1 {
		s := base
		s.State, s.Reason = "stopped", "pane_dead"
		return &s
	}
	att := r.AttentionState
	if ShellCommands[r.Command] && att != "working" && att != "question" && !(hasTS && now-ts >= 0 && now-ts < StoppedGraceSeconds) {
		s := base
		s.State = "stopped"
		s.Reason = "process_exited"
		if att == "error" {
			s.Reason = "exited_with_error"
		}
		return &s
	}
	if att == "" {
		return &base
	}
	state, ok := FromAttention[att]
	if !ok {
		s := base
		s.Reason = "signal_invalid"
		return &s
	}
	if r.Updated != "" && !hasTS {
		s := base
		s.Reason = "signal_invalid"
		return &s
	}
	if !hasTS {
		s := base
		s.State = state
		s.Reason = "no_time"
		if state == "unknown" {
			s.Reason = "signalled_unknown"
		}
		return &s
	}
	if ts > now+SkewSeconds {
		s := base
		s.Reason = "clock_skew"
		return &s
	}
	age := now - ts
	if age < 0 {
		age = 0
	}
	stale := state == "working" && age > WorkingStaleSeconds
	reason := "signalled"
	switch {
	case stale:
		reason = "stale_working"
	case state == "unknown":
		reason = "signalled_unknown"
	}
	return &State{State: state, Reason: reason, ObservedAt: ptr(ISO(ts)), AgeSeconds: &age, Stale: stale}
}
