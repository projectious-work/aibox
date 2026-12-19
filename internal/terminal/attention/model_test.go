package attention

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strconv"
	"testing"
	"time"
)

const fixtures = "../../../spec/terminal-workspace/v3/fixtures/attention/cases.json"

type caseFile struct {
	ID     string `json:"id"`
	Config struct {
		DoneTTL    int               `json:"done-ttl-seconds"`
		MessageMax int               `json:"message-max-length"`
		AgentStyle string            `json:"agent-style"`
		States     map[string]string `json:"states"`
		Notify     struct {
			Enabled bool     `json:"enabled"`
			Proto   string   `json:"protocol"`
			States  []string `json:"states"`
			Include bool     `json:"include-message"`
		} `json:"notifications"`
	} `json:"config"`
	Panes []string `json:"panes"`
	Steps []struct {
		At     int64 `json:"at"`
		Pane   string
		Tick   bool `json:"tick"`
		Signal *struct {
			State, Harness, Agent, Effort, Task, Message string
			HasHarness                                   bool
		} `json:"signal"`
		Raw map[string]json.RawMessage `json:"-"`
	} `json:"steps"`
	Expected []struct {
		At     int64 `json:"at"`
		Window Window
		Notif  *Note `json:"notification"`
	} `json:"expected"`
}

func (w *Window) UnmarshalJSON(b []byte) error {
	var m struct{ State, Symbol, Harness, Agent, Task, Message string }
	if err := json.Unmarshal(b, &m); err != nil {
		return err
	}
	*w = Window(m)
	return nil
}

func (n *Note) UnmarshalJSON(b []byte) error {
	var m struct{ Protocol, Text string }
	if err := json.Unmarshal(b, &m); err != nil {
		return err
	}
	*n = Note(m)
	return nil
}

// fakeBackend records options like a tmux server.
type fakeBackend struct {
	cfg     Config
	panes   []*PaneState
	window  string
	state   string
	opts    WindowOptions
	clients []string
	timers  []int
}

func (f *fakeBackend) Config() (Config, error) { return f.cfg, nil }
func (f *fakeBackend) Pane(id string) (PaneState, bool, error) {
	for _, p := range f.panes {
		if p.ID == id {
			return *p, true, nil
		}
	}
	return PaneState{}, false, nil
}
func (f *fakeBackend) WindowPanes(string) ([]PaneState, error) {
	var out []PaneState
	for _, p := range f.panes {
		out = append(out, *p)
	}
	return out, nil
}
func (f *fakeBackend) SetPane(id string, s Pane) error {
	for _, p := range f.panes {
		if p.ID == id {
			p.Pane = s
		}
	}
	return nil
}
func (f *fakeBackend) WindowState(string) (string, error) { return f.state, nil }
func (f *fakeBackend) SetWindow(_ string, w WindowOptions) error {
	f.state, f.opts = w.Window.State, w
	return nil
}
func (f *fakeBackend) ClientTTYs() ([]string, error) { return []string{"/dev/pts/9"}, nil }
func (f *fakeBackend) RefreshClients() error         { return nil }
func (f *fakeBackend) ScheduleRefresh(_ string, d int) error {
	f.timers = append(f.timers, d)
	return nil
}

type fakeNotifier struct{ got []Note }

func (n *fakeNotifier) Notify(_ string, note Note) { n.got = append(n.got, note) }

func TestGoldenCasesThroughTheDriver(t *testing.T) {
	raw, err := os.ReadFile(filepath.FromSlash(fixtures))
	if err != nil {
		t.Fatal(err)
	}
	var cases []caseFile
	if err := json.Unmarshal(raw, &cases); err != nil {
		t.Fatal(err)
	}
	// the signal member needs to know whether harness was present
	var rawCases []struct {
		Steps []struct {
			Signal map[string]any `json:"signal"`
		} `json:"steps"`
	}
	_ = json.Unmarshal(raw, &rawCases)
	for ci, c := range cases {
		t.Run(c.ID, func(t *testing.T) {
			cfg := DefaultConfig()
			cfg.DoneTTL, cfg.MessageMax, cfg.AgentStyle, cfg.States = c.Config.DoneTTL, c.Config.MessageMax, c.Config.AgentStyle, c.Config.States
			cfg.Notify = Notifications{Enabled: c.Config.Notify.Enabled, Protocol: c.Config.Notify.Proto, States: c.Config.Notify.States, IncludeMessage: c.Config.Notify.Include}
			fb := &fakeBackend{cfg: cfg, window: "@1"}
			for _, id := range c.Panes {
				fb.panes = append(fb.panes, &PaneState{Pane: Pane{ID: id}, WindowID: "@1", Path: "/work"})
			}
			var clock int64
			notifier := &fakeNotifier{}
			env := Env{Backend: fb, Now: func() time.Time { return time.Unix(clock, 0) }, Notify: notifier}
			ei := 0
			for si, step := range c.Steps {
				clock = step.At
				notifier.got = nil
				if step.Tick {
					if err := HandleRefresh(env, "@1"); err != nil {
						t.Fatal(err)
					}
				} else {
					sg := step.Signal
					_, hasH := rawCases[ci].Steps[si].Signal["harness"]
					if err := HandleSignal(env, step.Pane, Signal{State: sg.State, Harness: sg.Harness, HarnessSet: hasH, Agent: sg.Agent, Effort: sg.Effort, Task: sg.Task, Message: sg.Message}); err != nil {
						t.Fatal(err)
					}
				}
				want := c.Expected[ei]
				ei++
				if want.At != step.At {
					t.Fatalf("expected index mismatch at step %d", si)
				}
				if fb.opts.Window != want.Window {
					t.Errorf("step %d (at %d): window %+v, want %+v", si, step.At, fb.opts.Window, want.Window)
				}
				switch {
				case want.Notif == nil && len(notifier.got) != 0:
					t.Errorf("step %d: unexpected notification %+v", si, notifier.got)
				case want.Notif != nil && (len(notifier.got) != 1 || notifier.got[0] != *want.Notif):
					t.Errorf("step %d: notification %+v, want %+v", si, notifier.got, *want.Notif)
				}
			}
		})
	}
	_ = strconv.Itoa
}

func TestRanksAndUnknownSymbol(t *testing.T) {
	if !(Rank["error"] > Rank["question"] && Rank["question"] > Rank["working"] && Rank["working"] > Rank["done"] && Rank["done"] > Rank["unknown"] && Rank["unknown"] > Rank["idle"]) {
		t.Fatal("rank order")
	}
	if Symbol(DefaultConfig(), "unknown") != "? " {
		t.Fatal("unknown symbol")
	}
}

// TW-133, TW-300: the done TTL never ends the mark of background work, however old it is.
func TestExpireLeavesBackgroundWorkingAlone(t *testing.T) {
	cfg := DefaultConfig()
	p := &Pane{ID: "%1"}
	Apply(p, Signal{State: "working", Background: true}, cfg, 100)
	if !p.Background || p.State != "working" {
		t.Fatalf("%+v", p)
	}
	if Expire(p, cfg, 100+int64(cfg.DoneTTL)*100) || p.State != "working" || !p.Background {
		t.Fatalf("the TTL ended the background mark: %+v", p)
	}
	w := Aggregate([]*Pane{p}, cfg, 100+int64(cfg.DoneTTL)*100)
	if w.State != "working" {
		t.Fatalf("window %+v", w)
	}
}
