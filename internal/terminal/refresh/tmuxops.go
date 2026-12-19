package refresh

import (
	"context"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"unicode"

	"github.com/projectious-work/aibox/internal/terminal/plan"
)

// server describes the tmux server on the socket of the workspace.
type server struct {
	running  bool
	sessions []string
}

func (s *Service) tmux(ctx context.Context, args ...string) (Output, error) {
	argv := append([]string{s.d.Tmux, "-u", "-S", s.d.Socket}, args...)
	return s.d.Runner.Run(ctx, argv)
}

// probe asks the server for its sessions; no server (or no tmux) is a
// server that is not running (TW-006).
func (s *Service) probe(ctx context.Context) server {
	out, err := s.tmux(ctx, "list-sessions", "-F", "#{session_name}")
	if err != nil || out.ExitCode != 0 {
		return server{}
	}
	var sessions []string
	for _, line := range strings.Split(out.Stdout, "\n") {
		if line = strings.TrimSpace(line); line != "" {
			sessions = append(sessions, line)
		}
	}
	return server{running: true, sessions: sessions}
}

// firstLine is a bounded, control-free first line of tmux output, for
// messages.
func firstLine(text string) string {
	line := strings.SplitN(strings.TrimSpace(text), "\n", 2)[0]
	line = strings.Map(func(r rune) rune {
		if unicode.IsControl(r) {
			return -1
		}
		return r
	}, line)
	if len(line) > 200 {
		line = line[:200]
	}
	return line
}

// validateCandidate loads the candidate into a private server (TW-195).
func (s *Service) validateCandidate(ctx context.Context, candidate string) error {
	tmp, err := os.MkdirTemp("", "aibox-validate-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(tmp)
	sock := filepath.Join(tmp, "sock")
	run := func(args ...string) (Output, error) {
		return s.d.Runner.Run(ctx, append([]string{s.d.Tmux, "-u", "-S", sock}, args...))
	}
	defer func() { _, _ = run("kill-server") }()
	out, err := s.d.Runner.Run(ctx, []string{s.d.Tmux, "-u", "-S", sock, "-f", "/dev/null", "start-server", ";",
		"set-option", "-g", "exit-empty", "off", ";", "set-option", "-g", "@aibox_validating", "1"})
	if err != nil || out.ExitCode != 0 {
		return fmt.Errorf("the private validation server did not start: %s", firstLine(out.Stderr))
	}
	out, err = run("source-file", candidate)
	if err != nil {
		return err
	}
	if out.ExitCode != 0 || strings.TrimSpace(out.Stderr) != "" {
		detail := firstLine(out.Stderr + "\n" + out.Stdout)
		return fmt.Errorf("tmux rejected the candidate configuration: %s", detail)
	}
	return nil
}

// sourceSteps sends commands to the running server as one sourced file in a
// private directory; any error output is a failure.
func (s *Service) sourceSteps(ctx context.Context, steps []string, reset bool) error {
	if len(steps) == 0 {
		return nil
	}
	tmp, err := os.MkdirTemp("", "aibox-reload-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(tmp)
	path := filepath.Join(tmp, "steps.conf")
	for _, step := range steps {
		if strings.ContainsAny(step, "\n\r\x00") {
			return errors.New("a reload step holds a line break")
		}
	}
	if err := os.WriteFile(path, []byte(strings.Join(steps, "\n")+"\n"), 0o600); err != nil {
		return err
	}
	out, err := s.tmux(ctx, "source-file", path)
	if err != nil {
		return err
	}
	if out.ExitCode != 0 || strings.TrimSpace(out.Stderr) != "" {
		text := out.Stderr + "\n" + out.Stdout
		if reset && onlyAbsentTable(text) {
			return nil
		}
		return fmt.Errorf("tmux rejected the reload: %s", firstLine(text))
	}
	return nil
}

// onlyAbsentTable reports whether every error line of a reset says that the
// key table aibox_layouts does not exist (a previous generation without the
// layout chooser): there is nothing to unbind (TW-201).
func onlyAbsentTable(stderr string) bool {
	seen := false
	for _, line := range strings.Split(strings.TrimSpace(stderr), "\n") {
		if strings.TrimSpace(line) == "" {
			continue
		}
		seen = true
		if !strings.HasSuffix(strings.TrimSpace(line), "table aibox_layouts doesn't exist") {
			return false
		}
	}
	return seen
}

// newSessionOptions are the terminal options of refresh.newSessionItems.
var newSessionOptions = []string{"default-shell", "default-command", "default-terminal", "terminal-features", "terminal-overrides", "update-environment", "base-index", "pane-base-index"}

// optionValues returns the value that the sequential evaluation of a
// tmux.conf gives each wanted option (append lines add to the value).
func optionValues(conf []byte, wanted ...string) map[string]string {
	want := map[string]bool{}
	for _, name := range wanted {
		want[name] = true
	}
	values := map[string]string{}
	for _, raw := range strings.Split(string(conf), "\n") {
		fields := strings.Fields(raw)
		if len(fields) < 3 || (fields[0] != "set-option" && fields[0] != "set") {
			continue
		}
		appendMode := false
		i := 1
		for ; i < len(fields) && strings.HasPrefix(fields[i], "-"); i++ {
			appendMode = appendMode || strings.Contains(fields[i], "a")
		}
		if i >= len(fields)-0 || i >= len(fields) {
			continue
		}
		name := fields[i]
		if !want[name] {
			continue
		}
		value := strings.Join(fields[i+1:], " ")
		if n := len(value); n >= 2 && (value[0] == '\'' || value[0] == '"') && value[n-1] == value[0] {
			value = value[1 : n-1]
		}
		if appendMode {
			values[name] += value
		} else {
			values[name] = value
		}
	}
	return values
}

func optionValue(conf []byte, name string) string { return optionValues(conf, name)[name] }

func harnessPanes(p plan.Plan) []string {
	var out []string
	for _, w := range p.Windows {
		for _, pane := range w.Panes {
			if pane.Harness != "" {
				out = append(out, w.Name+"/"+pane.ID+"/"+pane.Harness)
			}
		}
	}
	return out
}

func equalStrings(a, b []string) bool {
	if len(a) != len(b) {
		return false
	}
	for i := range a {
		if a[i] != b[i] {
			return false
		}
	}
	return true
}

// sessionRestartRequired is TW-194: true if and only if a running session
// exists and the new generation differs from the running one in an item of
// refresh.newSessionItems.
func (s *Service) sessionRestartRequired(ctx context.Context, srv server, sessionName, newLayout string,
	prevID string, l layout, newFiles map[string][]byte) bool {
	if !srv.running || len(srv.sessions) == 0 {
		return false
	}
	found := false
	for _, name := range srv.sessions {
		found = found || name == sessionName
	}
	if !found {
		return true
	}
	prevDir := ""
	if prevID != "" {
		prevDir = filepath.Join(l.generated, prevID)
	}
	var prevConf []byte
	if prevDir != "" {
		prevConf, _ = readBounded(prevDir, "tmux/tmux.conf")
	}
	// The layout of the running session: the session option written when the
	// session was created, else the layout of the previous generation.
	running := ""
	if out, err := s.tmux(ctx, "show-options", "-qv", "-t", sessionName, "@aibox_session_layout"); err == nil && out.ExitCode == 0 {
		running = strings.TrimSpace(out.Stdout)
	}
	if running == "" {
		running = optionValue(prevConf, "@aibox_layout")
	}
	if running == "" {
		running = newLayout
	}
	if !plan.ValidLayout(running) {
		return true
	}
	if running != newLayout {
		return true
	}
	if prevDir != "" {
		if oldData, err := readBounded(prevDir, "tmux/plan."+running+".json"); err == nil {
			if oldPlan, err := plan.Parse(oldData); err == nil {
				if newPlan, err := plan.Parse(newFiles["tmux/plan."+running+".json"]); err == nil && !equalStrings(harnessPanes(oldPlan), harnessPanes(newPlan)) {
					return true
				}
			}
		}
		oldValues := optionValues(prevConf, newSessionOptions...)
		newValues := optionValues(newFiles["tmux/tmux.conf"], newSessionOptions...)
		for _, name := range newSessionOptions {
			if oldValues[name] != newValues[name] {
				return true
			}
		}
	}
	return false
}
