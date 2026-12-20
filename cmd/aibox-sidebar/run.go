package main

import (
	"fmt"
	"io"
	"os"
	"os/signal"
	"strconv"
	"strings"
	"syscall"
	"time"

	"golang.org/x/sys/unix"

	"github.com/projectious-work/aibox/internal/sidebar"
)

// The cadence of cadence.*.
const (
	period       = time.Second
	forcedMinGap = time.Second
)

// keyList is the text of the key `?` (keys.inPane).
var keyList = []string{
	"Keys",
	"j Down  next",
	"k Up    previous",
	"Enter   go to pane",
	"c       fold",
	"q       close",
	"r       refresh",
	"?       this list",
}

type collectMsg struct {
	res sidebar.CollectionResult
	err error
	at  int64
}

// terminal holds the state of the tty of the pane.
type terminal struct {
	fd    int
	saved *unix.Termios
}

func openTerminal(in io.Reader) *terminal {
	f, isFile := in.(*os.File)
	if !isFile {
		return &terminal{fd: -1}
	}
	fd := int(f.Fd())
	t, err := unix.IoctlGetTermios(fd, unix.TCGETS)
	if err != nil {
		return &terminal{fd: -1}
	}
	raw := *t
	raw.Lflag &^= unix.ICANON | unix.ECHO | unix.ISIG | unix.IEXTEN
	raw.Iflag &^= unix.ICRNL | unix.IXON
	raw.Cc[unix.VMIN], raw.Cc[unix.VTIME] = 1, 0
	if unix.IoctlSetTermios(fd, unix.TCSETS, &raw) != nil {
		return &terminal{fd: -1}
	}
	return &terminal{fd: fd, saved: t}
}

func (t *terminal) restore() {
	if t != nil && t.saved != nil {
		_ = unix.IoctlSetTermios(t.fd, unix.TCSETS, t.saved)
		t.saved = nil
	}
}

func (t *terminal) size() (w, h int, ok bool) {
	if t.fd < 0 {
		return 0, 0, false
	}
	ws, err := unix.IoctlGetWinsize(t.fd, unix.TIOCGWINSZ)
	if err != nil || ws.Col == 0 || ws.Row == 0 {
		return 0, 0, false
	}
	return int(ws.Col), int(ws.Row), true
}

// parseKeys turns a chunk of input into keys: j, k, c, q, r, ?, Enter, Up and Down; everything else is dropped (SB-053).
func parseKeys(b []byte) []string {
	var keys []string
	for i := 0; i < len(b); i++ {
		switch c := b[i]; {
		case c == 0x1b:
			if i+1 < len(b) && (b[i+1] == '[' || b[i+1] == 'O') {
				j := i + 2
				for j < len(b) && ((b[j] >= '0' && b[j] <= '?') || b[j] == ';') {
					j++
				}
				if j < len(b) {
					switch b[j] {
					case 'A':
						keys = append(keys, "Up")
					case 'B':
						keys = append(keys, "Down")
					}
				}
				i = j
			}
		case c == 'j':
			keys = append(keys, "Down")
		case c == 'k':
			keys = append(keys, "Up")
		case c == '\r' || c == '\n':
			keys = append(keys, "Enter")
		case c == 'c' || c == 'q' || c == 'r' || c == '?':
			keys = append(keys, string(c))
		}
	}
	return keys
}

type runner struct {
	p        process
	tm       *sidebar.Tmux
	l        *sidebar.Logger
	term     *terminal
	out      io.Writer
	col      sidebar.Collector
	settings sidebar.Settings
	window   string
	session  string
	self     string
	desired  string
	good     sidebar.Snapshot
	view     sidebar.Snapshot
	selected string
	helpTill time.Time
	color    bool

	winW, winH int
	lastTried  [3]int
	lastRetain time.Time
	panes      map[string]bool
	failLogged bool
}

func (r *runner) size() (int, int) {
	if w, h, ok := r.term.size(); ok {
		return w, h
	}
	lay := sidebar.ResolveLayout(r.desired, r.settings.Width, r.winW, r.winH)
	w := lay.Width
	if w == 0 {
		w = r.settings.Width
	}
	return w, 24
}

func (r *runner) selectedIndex() int {
	for i, h := range r.view.Harnesses {
		if h.PaneID == r.selected {
			return i
		}
	}
	return 0
}

func (r *runner) draw() {
	w, h := r.size()
	var lines []string
	if time.Now().Before(r.helpTill) {
		for _, l := range keyList {
			lines = append(lines, sidebar.Cut(l, w))
		}
		if len(lines) > h {
			lines = lines[:h]
		}
	} else {
		lines = sidebar.Render(r.view, w, h, r.color, r.selectedIndex())
	}
	_, _ = io.WriteString(r.out, sidebar.Frame(lines, h))
}

func colorOn(p process) bool {
	if v, ok := p.lookup("NO_COLOR"); ok && v != "" {
		return false
	}
	term := p.env("TERM")
	return term != "" && term != "dumb"
}

func cmdRun(p process, args []string) int {
	f, err := parseFlags(args, []string{"--window", "--config"}, nil)
	if err != nil {
		return usageFail(p, err.Error(), false)
	}
	if !windowRe.MatchString(f["--window"]) {
		return usageFail(p, "run needs --window ID", false)
	}
	if _, ok := f["--config"]; !ok {
		return usageFail(p, "run needs --config PATH", false)
	}
	// SB-004: without the marker of workspace/terminal every subcommand but ingest, once and --version exits 4, whatever else is wrong.
	l := p.logger()
	defer l.Close()
	if !p.terminalMarker() {
		l.Emit("sidebar.refused", map[string]string{"code": "terminal_feature_missing"})
		return fail(p, refuse("terminal_feature_missing", "the Feature workspace/terminal is not installed"), false)
	}
	if p.env("TMUX") == "" {
		return fail(p, refuse("not_in_tmux", "run is the process of a tmux pane"), false)
	}
	settings, rf := p.loadSettings(f["--config"])
	if rf != nil {
		l.Emit("sidebar.refused", map[string]string{"code": rf.code})
		return fail(p, rf, false)
	}
	tm := p.tmux()
	r := &runner{p: p, tm: tm, l: l, out: p.stdout, settings: settings, window: f["--window"], color: colorOn(p), self: p.env("TMUX_PANE"), panes: map[string]bool{}}
	r.col = sidebar.Collector{Tmux: tm, Records: p.dirs().Records(), Pins: sidebar.LoadPins(p.markers), Settings: settings, Window: r.window}
	if out, err := tm.Run("display-message", "-p", "-t", r.window, "#{session_id}"); err == nil {
		r.session = strings.TrimSpace(out)
	}
	r.desired = "expanded"
	if r.session != "" {
		if d := desiredOption(tm, r.session); d == "collapsed" {
			r.desired = d
		}
	}
	r.term = openTerminal(p.stdin)
	defer r.term.restore()
	now := p.nowSeconds()
	r.good = sidebar.BuildSnapshot(sidebar.SnapshotInput{Now: now, Pins: r.col.Pins, Settings: settings})
	r.good.Collection.OK = false
	r.view = r.good

	sigs := make(chan os.Signal, 4)
	signal.Notify(sigs, syscall.SIGTERM, syscall.SIGHUP, syscall.SIGINT, syscall.SIGWINCH)
	keys := make(chan string, 16)
	go func() {
		buf := make([]byte, 64)
		for {
			n, err := p.stdin.Read(buf)
			if n > 0 {
				for _, k := range parseKeys(buf[:n]) {
					select {
					case keys <- k:
					default:
					}
				}
			}
			if err != nil {
				close(keys)
				return
			}
		}
	}()
	results := make(chan collectMsg, 1)
	inFlight := false
	var lastStart time.Time
	start := func() {
		if inFlight {
			return
		}
		inFlight, lastStart = true, time.Now()
		go func() {
			at := p.nowSeconds()
			res, err := r.col.Collect(at)
			results <- collectMsg{res, err, at}
		}()
	}
	start()
	tick := time.NewTicker(period)
	defer tick.Stop()
	for {
		select {
		case s := <-sigs:
			if s == syscall.SIGWINCH {
				r.draw()
				continue
			}
			return 0
		case <-tick.C:
			start()
		case k, ok := <-keys:
			if !ok {
				return 0 // the pane is gone
			}
			if r.key(k, start, &lastStart) {
				return 0
			}
			r.draw()
		case m := <-results:
			inFlight = false
			if r.collected(m) {
				return 0
			}
			r.draw()
		}
	}
}

// collected handles the result of a collection; it returns true where the pane is gone.
func (r *runner) collected(m collectMsg) bool {
	if m.err != nil {
		reason := "tmux_failed"
		switch m.err {
		case sidebar.ErrTimeout:
			reason = "tmux_timeout"
		case sidebar.ErrNoServer:
			reason = "tmux_unavailable"
		}
		r.l.EmitOnce("sidebar.collection_failed", map[string]string{"reason": reason}, time.Minute)
		r.view = sidebar.Redraw(r.good, r.p.nowSeconds())
		r.view.Collection.OK = false
		return false
	}
	r.good, r.view = m.res.Snapshot, m.res.Snapshot
	present := map[string]bool{}
	found := r.self == ""
	for _, row := range m.res.Rows {
		present[row.PaneID] = true
		if row.PaneID == r.self {
			found = true
		}
		if row.WindowID == r.window {
			r.winW, r.winH = row.WindowWidth, row.WindowHeight
		}
	}
	if !found {
		return true
	}
	if r.self != "" && sidebar.AloneInWindow(m.res.Rows, r.self) && r.aloneConfirmed() {
		// SB-123: the sidebar never keeps a window or a session alive: it ends its own pane with the last other pane.
		r.term.restore()
		_, _ = r.tm.Run("kill-pane", "-t", r.self)
		return true
	}
	if r.selected == "" && len(r.view.Harnesses) > 0 {
		r.selected = r.view.Harnesses[0].PaneID
	}
	r.reconcile()
	if time.Since(r.lastRetain) >= time.Duration(sidebar.RetentionPeriod)*time.Second {
		r.lastRetain = time.Now()
		sidebar.Retention(r.p.dirs().Records(), present, m.at)
	}
	return false
}

// aloneConfirmed asks again with ControlFormat before the pane is ended: a program name with a TAB or LF drops or forges rows
// of the collection, and the sidebar must not end beside a pane of the user.
func (r *runner) aloneConfirmed() bool {
	out, err := r.tm.Run("list-panes", "-s", "-F", sidebar.ControlFormat, "-t", r.self)
	return err == nil && sidebar.AloneInWindow(sidebar.ParseListing(out).Rows, r.self)
}

// reconcile re-resolves the layout from the window size of the listing and resizes the pane only where the effective
// width differs (SB-059). The desired state is read again only after a width that nobody here set.
func (r *runner) reconcile() {
	pw, _, ok := r.term.size()
	if !ok || r.winW == 0 {
		return
	}
	lay := sidebar.ResolveLayout(r.desired, r.settings.Width, r.winW, r.winH)
	if pw == lay.Width {
		r.lastTried = [3]int{} // the width is right: the next drag is corrected again (m1)
	}
	if lay.State == "refused" || pw == lay.Width {
		return
	}
	attempt := [3]int{pw, lay.Width, r.winW}
	if attempt == r.lastTried {
		return
	}
	r.lastTried = attempt
	if r.session != "" {
		if d := desiredOption(r.tm, r.session); d == "expanded" || d == "collapsed" {
			r.desired = d
			lay = sidebar.ResolveLayout(r.desired, r.settings.Width, r.winW, r.winH)
		}
	}
	if lay.State == "refused" || pw == lay.Width || r.self == "" {
		return
	}
	if _, err := r.tm.Run("resize-pane", "-t", r.self, "-x", strconv.Itoa(lay.Width)); err == nil {
		r.lastTried = [3]int{} // the correction was made: a drag that follows at once is corrected too (m1)
	}
}

// key handles one key of keys.inPane; it returns true where the process ends.
func (r *runner) key(k string, start func(), lastStart *time.Time) bool {
	hs := r.view.Harnesses
	i := r.selectedIndex()
	switch k {
	case "Down":
		if i+1 < len(hs) {
			r.selected = hs[i+1].PaneID
		}
	case "Up":
		if i > 0 {
			r.selected = hs[i-1].PaneID
		}
	case "Enter":
		if len(hs) > 0 {
			h := hs[i]
			if h.WindowID != "" {
				_, _ = r.tm.Run("select-window", "-t", h.WindowID)
			}
			_, _ = r.tm.Run("select-pane", "-t", h.PaneID)
		}
	case "c":
		r.fold()
	case "q":
		r.term.restore()
		if r.session != "" {
			_, _ = r.tm.Run("set-option", "-t", r.session, stateOption, "hidden")
		}
		r.l.Emit("sidebar.closed", map[string]string{"window": r.window})
		if r.self != "" {
			_, _ = r.tm.Run("kill-pane", "-t", r.self)
		}
		return true
	case "r":
		if time.Since(*lastStart) >= forcedMinGap {
			start()
		}
	case "?":
		r.helpTill = time.Now().Add(period)
	}
	return false
}

func (r *runner) fold() {
	if r.session != "" {
		if d := desiredOption(r.tm, r.session); d == "expanded" || d == "collapsed" {
			r.desired = d
		}
	}
	next := "collapsed"
	if r.desired == "collapsed" {
		next = "expanded"
	}
	lay := sidebar.ResolveLayout(next, r.settings.Width, r.winW, r.winH)
	if lay.State == "refused" {
		return
	}
	r.desired = next
	if r.session != "" {
		_, _ = r.tm.Run("set-option", "-t", r.session, stateOption, next)
	}
	if r.self != "" {
		_, _ = r.tm.Run("resize-pane", "-t", r.self, "-x", strconv.Itoa(lay.Width))
	}
	r.l.Emit("sidebar.folded", map[string]string{"window": r.window, "state": next})
}

var _ = fmt.Sprint
