package sidebar

import (
	"fmt"
	"strings"
)

// sgr is render.sgr.map: the one SGR parameter of a state (empty for none).
var sgr = map[string]string{"working": "36", "waiting_for_user": "33", "done": "32", "error": "31", "idle": "", "stopped": "2", "unknown": "2"}

func paint(text, code string, color bool) string {
	if color && code != "" {
		return "\x1b[" + code + "m" + text + "\x1b[0m"
	}
	return text
}

func metricText(name string, m Metric) string {
	lab := Metrics[name].Label
	if !m.Available() {
		return fmt.Sprintf("%s unavailable (%s)", lab, m.Reason)
	}
	v := m.Value
	var t string
	if name == "context" {
		t = fmt.Sprintf("%s/%s %d%%", FmtTokens(v.UsedTokens), FmtTokens(v.WindowTokens), v.UsedPercent)
	} else {
		t = fmt.Sprintf("%d%% resets in %s", v.UsedPercent, FmtReset(v.ResetsInSeconds))
	}
	s := lab + " " + t
	if m.Stale {
		s += " stale " + FmtAge(m.Age)
	}
	return s
}

// metricLines renders two metrics; two unavailable metrics with one reason share one line (SB-083).
func metricLines(names [2]string, ms [2]Metric, w int) []string {
	a, b := ms[0], ms[1]
	if !a.Available() && !b.Available() && a.Reason == b.Reason {
		return Wrap(fmt.Sprintf("%s, %s unavailable (%s)", Metrics[names[0]].Label, Metrics[names[1]].Label, a.Reason), w, "  ", "    ")
	}
	var out []string
	for i, n := range names {
		out = append(out, Wrap(metricText(n, ms[i]), w, "  ", "    ")...)
	}
	return out
}

// Render renders the snapshot at w columns and h lines (SB-080 to SB-084); the lines hold SGR sequences only where color is set.
func Render(s Snapshot, w, h int, color bool, selected int) []string {
	if w < CollapsedWidth {
		// render.narrow: below the strip every line is the expanded form (20 columns) cut to the width, without colour.
		lines := Render(s, CollapsedWidth+16, h, false, selected)
		for i, l := range lines {
			lines[i] = Cut(l, w)
		}
		return lines
	}
	hs := s.Harnesses
	if w == CollapsedWidth {
		head := "HS"
		if s.Collection.Stale {
			head = "HS!"
		}
		head = paint(head, "1", color)
		rows := []string{}
		for _, x := range hs {
			t := States[x.State].Glyph + Harnesses[x.Harness].Abbr
			if x.Stale {
				t += "!"
			}
			rows = append(rows, paint(t, sgr[x.State], color))
		}
		if len(hs) == 0 {
			rows = []string{"--"}
		}
		if h <= 1 {
			if h < 1 {
				return []string{}
			}
			return []string{head}
		}
		if len(rows) > h-1 {
			keep := h - 2
			if keep < 0 {
				keep = 0
			}
			more := Cut(fmt.Sprintf("+%d", len(rows)-keep), w)
			rows = append(rows[:keep:keep], more)
		}
		return append([]string{head}, rows...)
	}
	var body []string
	var starts []int
	head := "Harnesses"
	if s.Collection.Stale {
		head += " stale " + FmtAge(s.Collection.AgeSeconds)
	}
	head = paint(Cut(head, w), "1", color)
	if len(hs) == 0 {
		body = append(body, Wrap("no harness panes", w, "", "")...)
	}
	for i, x := range hs {
		starts = append(starts, len(body))
		sel := " "
		if i == selected {
			sel = ">"
		}
		st := States[x.State]
		l1 := Cut(fmt.Sprintf("%s%s %s %s", sel, st.Glyph, x.Label, st.Label), w)
		code := sgr[x.State]
		if x.Stale {
			code = "2"
		}
		body = append(body, paint(l1, code, color))
		var age string
		switch {
		case x.Stale:
			age = "no signal " + FmtAge(*x.AgeSeconds)
		case x.AgeSeconds != nil:
			age = FmtAge(*x.AgeSeconds) + " ago"
		default:
			age = ReasonText[x.Reason]
		}
		if x.Agent != "" {
			age += ", " + x.Agent
		}
		body = append(body, Wrap(age, w, "  ", "    ")...)
		if x.State == "waiting_for_user" && x.Message != "" {
			body = append(body, Wrap(`"`+x.Message+`"`, w, "  ", "    ")...)
		}
		body = append(body, metricLines([2]string{"context", "usage"}, [2]Metric{x.Metrics.Context, x.Metrics.Usage}, w)...)
	}
	if s.HiddenUnknown > 0 {
		body = append(body, Wrap(fmt.Sprintf("+%d unknown hidden", s.HiddenUnknown), w, "", "")...)
	}
	if s.OmittedRows > 0 {
		body = append(body, Wrap(fmt.Sprintf("+%d panes not listed", s.OmittedRows), w, "", "")...)
	}
	if len(s.Accounts) > 0 {
		body = append(body, "", paint(Cut("Accounts (all panes)", w), "1", color))
		for _, a := range s.Accounts {
			body = append(body, Cut(a.Harness, w))
			body = append(body, metricLines([2]string{"fiveHour", "weekly"}, [2]Metric{a.FiveHour, a.Weekly}, w)...)
		}
	}
	sel := 0
	if len(hs) > 0 {
		sel = selected
	}
	return fit(head, body, h, starts, sel, w)
}

// fit keeps the header first; where the body does not fit it shows h-2 lines from the offset that keeps the selected
// row visible, and the last line counts the lines not shown.
func fit(header string, body []string, h int, starts []int, selected, w int) []string {
	if len(body)+1 <= h {
		return append([]string{header}, body...)
	}
	avail := h - 2
	if avail < 0 {
		avail = 0
	}
	off := 0
	if len(starts) > 0 && selected >= 0 && selected < len(starts) && starts[selected] >= avail {
		off = starts[selected]
	}
	hidden := len(body) - avail
	end := off + avail
	if end > len(body) {
		end = len(body)
	}
	out := []string{header}
	if off < len(body) {
		out = append(out, body[off:end]...)
	}
	if h >= 2 {
		out = append(out, Cut(fmt.Sprintf("… +%d more", hidden), w))
	}
	return out
}

// Frame wraps lines in the frame of render.frame: ESC[H, then every line followed by ESC[K and LF, then ESC[J. The
// LF of the last line is left out where the lines fill the pane, because it would scroll the header away.
func Frame(lines []string, height int) string {
	var b strings.Builder
	b.WriteString("\x1b[H")
	for i, l := range lines {
		b.WriteString(l)
		b.WriteString("\x1b[K")
		if i < len(lines)-1 || len(lines) < height {
			b.WriteString("\n")
		}
	}
	b.WriteString("\x1b[J")
	return b.String()
}
