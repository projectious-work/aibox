package session

import (
	"bytes"
	"context"
	"fmt"
	"github.com/projectious-work/aibox/internal/terminal/seam"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"

	"github.com/projectious-work/aibox/internal/terminal/render"
)

// ValidateCandidate starts a private server (-f /dev/null, in its own 0700
// directory), marks it with @aibox_validating so that no plugin or status
// command of the candidate runs, sources the candidate and reports its errors
// (TW-195). The private server is killed afterwards.
func ValidateCandidate(conf string) error {
	dir, err := os.MkdirTemp("", "aibox-validate-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(dir)
	if err := os.Chmod(dir, 0o700); err != nil {
		return err
	}
	tm := Tmux{Socket: filepath.Join(dir, "sock"), Timeout: 10 * time.Second}
	defer func() { _, _ = tm.Run("kill-server") }()
	if _, err := tm.Run("-f", "/dev/null", "start-server", ";", "set-option", "-g", "exit-empty", "off", ";", "set-option", "-g", "@aibox_validating", "1"); err != nil {
		return fmt.Errorf("start the private tmux server: %w", err)
	}
	out, err := tm.Run("source-file", conf)
	if err != nil {
		return fmt.Errorf("the candidate configuration is rejected: %s", strings.TrimSpace(err.Error()))
	}
	if strings.TrimSpace(out) != "" {
		return fmt.Errorf("the candidate configuration is rejected: %s", strings.TrimSpace(out))
	}
	return nil
}

// Reload sends the reload steps of render.ReloadSteps to a running server: the
// reset commands first (errors of a reset are not failures: the key or option
// may not exist) and the final source-file of the new generation, whose error
// is returned. The previous generation's keymap and tmux.conf may be nil.
func Reload(tm Runner, prevKeymap, prevConf, prevPalette []byte, newConf string) error {
	steps, err := render.ReloadSteps(prevKeymap, prevConf, prevPalette, newConf)
	if err != nil {
		return err
	}
	if len(steps) == 0 {
		return nil
	}
	last := steps[len(steps)-1]
	reset := steps[:len(steps)-1]
	if len(reset) > 0 {
		file, err := os.CreateTemp("", "aibox-reset-")
		if err != nil {
			return err
		}
		defer os.Remove(file.Name())
		if _, err := file.WriteString(strings.Join(reset, "\n") + "\n"); err != nil {
			file.Close()
			return err
		}
		file.Close()
		_, _ = tm.Run("source-file", file.Name())
	}
	path, ok := strings.CutPrefix(last, "source-file ")
	if !ok {
		return fmt.Errorf("reload steps: the last step is not source-file")
	}
	if _, err := tm.Run("source-file", strings.Trim(path, `'"`)); err != nil {
		return err
	}
	return nil
}

// ReloadCurrent is `aibox-tmux reload`: reset what the selected generation set
// and source it again, then the user file where the starter loads one.
func ReloadCurrent(tm Runner, g Generation) error {
	km, _ := g.ReadFile("keymap.json")
	conf, _ := g.ReadFile("tmux.conf")
	if err := ValidateCandidate(g.Conf()); err != nil {
		return err
	}
	palette, _ := g.ReadFile("palette.conf")
	if err := Reload(tm, km, conf, palette, g.Conf()); err != nil {
		return err
	}
	if g.IntegrationActive() {
		user := filepath.Join(g.ConfigHome, "tmux", "user.conf")
		if _, err := os.Stat(user); err == nil {
			_, _ = tm.Run("source-file", user)
		}
	}
	return nil
}

// FirstRender runs `aibox refresh --scope tmux --config <path>` (TW-009).
func FirstRender(aibox, project, configPath string, stderr *os.File) error {
	_, err := runFirstRender(aibox, project, configPath, stderr)
	return err
}

// runFirstRender returns what the refresh wrote to its standard output, which it also forwards to stderr as before.
func runFirstRender(aibox, project, configPath string, stderr *os.File) ([]byte, error) {
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Minute)
	defer cancel()
	seam.Trace("exec", aibox, "refresh")
	cmd := exec.CommandContext(ctx, aibox, "refresh", "--scope", "tmux", "--config", configPath, "--project", project)
	cmd.Dir = project
	var out bytes.Buffer
	cmd.Stdout, cmd.Stderr = &out, stderr
	err := cmd.Run()
	_, _ = stderr.Write(out.Bytes())
	return out.Bytes(), err
}
