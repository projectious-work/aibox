package sidebar

import (
	"regexp"
	"strconv"
	"strings"
)

// ListFormat is tmux.listPanes.format.
const ListFormat = "#{pane_id}\t#{window_id}\t#{window_width}\t#{window_height}\t#{pid}\t#{pane_dead}\t#{pane_current_command}\t#{@aibox_role}\t#{@aibox_attention_harness}\t#{@aibox_attention_state}\t#{@aibox_attention_updated}\t#{@aibox_attention_agent}\t#{@aibox_attention_message}"

// ControlFormat is ListFormat without the values that a program or a message can choose (the command, the agent, the
// message are empty). A program name may hold TAB and LF and so forge a row of ListFormat; what is closed, resized or
// counted as the last pane is therefore decided from this format only (SB-002, SB-058, SB-123).
const ControlFormat = "#{pane_id}\t#{window_id}\t#{window_width}\t#{window_height}\t#{pid}\t#{pane_dead}\t\t#{@aibox_role}\t#{@aibox_attention_harness}\t#{@aibox_attention_state}\t#{@aibox_attention_updated}\t\t"

// Row is a pane of the listing (tmux.listPanes.fields).
type Row struct {
	PaneID         string `json:"paneId"`
	WindowID       string `json:"windowId"`
	WindowWidth    int    `json:"windowWidth"`
	WindowHeight   int    `json:"windowHeight"`
	ServerPid      int    `json:"serverPid"`
	Dead           int    `json:"dead"`
	Command        string `json:"command"`
	Role           string `json:"role"`
	Harness        string `json:"harness"`
	AttentionState string `json:"attentionState"`
	Updated        string `json:"updated"`
	Agent          string `json:"agent"`
	Message        string `json:"message"`
}

// Listing is the parsed output of one list-panes call.
type Listing struct {
	Rows    []Row `json:"rows"`
	Dropped int   `json:"dropped"`
}

var (
	paneIDRe = regexp.MustCompile(`^%[0-9]+$`)
	smallInt = regexp.MustCompile(`^[0-9]{1,9}$`)
)

// ParseListing parses the output of tmux list-panes -s -F ListFormat (SB-020). A line with another field count or a
// pane id that is not %<digits> is dropped and counted.
func ParseListing(text string) Listing {
	l := Listing{Rows: []Row{}}
	for _, line := range strings.Split(text, "\n") {
		if line == "" {
			continue
		}
		f := strings.Split(line, "\t")
		if len(f) != 13 || !paneIDRe.MatchString(f[0]) {
			l.Dropped++
			continue
		}
		num := func(s string) int {
			if smallInt.MatchString(s) {
				n, _ := strconv.Atoi(s)
				return n
			}
			return 0
		}
		r := Row{PaneID: f[0], WindowID: f[1], WindowWidth: num(f[2]), WindowHeight: num(f[3]), ServerPid: num(f[4]),
			Command: f[6], Role: f[7], Harness: f[8], AttentionState: f[9], Updated: f[10], Agent: f[11], Message: f[12]}
		if f[5] == "1" {
			r.Dead = 1
		}
		l.Rows = append(l.Rows, r)
	}
	return l
}
