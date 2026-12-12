//go:build unix

package audiodiag

import (
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func script(t *testing.T, dir, name, body string) {
	t.Helper()
	if err := os.WriteFile(filepath.Join(dir, name), []byte("#!/bin/sh\n"+body), 0o755); err != nil {
		t.Fatal(err)
	}
}

func newReal(t *testing.T, bin string, extra ...string) *Real {
	t.Helper()
	env := append([]string{"PATH=" + bin + ":/usr/bin:/bin", "LANG=de_DE.UTF-8", "SECRET_TOKEN=leak", "HOME=/nonexistent"}, extra...)
	r, err := NewReal("", "", "linux", env)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { r.Close() })
	return r
}

// AU-063: a child gets exactly the environment of executable.environment, a
// private HOME of mode 0700, and no shell.
func TestChildEnvironmentIsFixed(t *testing.T) {
	bin := t.TempDir()
	script(t, bin, "pactl", `env | sort; stat -c %a "$HOME"; pwd`)
	r := newReal(t, bin, "PULSE_SERVER=tcp:h:4714", "AUDIODRIVER=pulseaudio", "XDG_RUNTIME_DIR=/run/user/1")
	server := "tcp:h:4714"
	p := r.Run([]string{"pactl", "info"}, &server, time.Second)
	if !p.OK() {
		t.Fatalf("%+v", p)
	}
	for _, want := range []string{"LC_ALL=C", "AUDIODRIVER=pulseaudio", "PULSE_SERVER=tcp:h:4714", "XDG_RUNTIME_DIR=/run/user/1", "700\n"} {
		if !strings.Contains(p.Stdout, want) {
			t.Errorf("missing %q in %s", want, p.Stdout)
		}
	}
	for _, bad := range []string{"LANG=", "SECRET_TOKEN", "HOME=/nonexistent"} {
		if strings.Contains(p.Stdout, bad) {
			t.Errorf("child sees %q", bad)
		}
	}
	private := r.private
	if private == "" {
		t.Fatal("no private directory was created")
	}
	r.Close()
	if _, err := os.Stat(private); !os.IsNotExist(err) {
		t.Errorf("private directory not removed: %v", err)
	}
}

func TestHostChildGetsNoPulseServerUnlessExplicit(t *testing.T) {
	bin := t.TempDir()
	script(t, bin, "ss", `env`)
	r := newReal(t, bin, "PULSE_SERVER=tcp:caller:1")
	if p := r.Run([]string{"ss", "-ltnH"}, nil, time.Second); strings.Contains(p.Stdout, "PULSE_SERVER") {
		t.Errorf("host child inherited PULSE_SERVER: %s", p.Stdout)
	}
}

func TestRunTimesOutAndKills(t *testing.T) {
	bin := t.TempDir()
	script(t, bin, "pactl", `sleep 30`)
	r := newReal(t, bin)
	start := time.Now()
	p := r.Run([]string{"pactl", "info"}, nil, 200*time.Millisecond)
	if !p.TimedOut || time.Since(start) > 5*time.Second {
		t.Fatalf("%+v after %s", p, time.Since(start))
	}
	if got := classifyCause(p); got != "timeout" {
		t.Errorf("cause %s", got)
	}
}

func TestRunMissingBinaryFails(t *testing.T) {
	r := newReal(t, t.TempDir())
	if p := r.Run([]string{"nonexistent-binary"}, nil, time.Second); p.OK() {
		t.Fatalf("%+v", p)
	}
}

// capture writes `seconds` of samples at `peak`, then canary bytes that must not be read.
func captureScript(peak int) string {
	return `i=0; while [ $i -lt 2000 ]; do printf '` + sample(peak) + `'; i=$((i+1)); done
` // 2000 * 16 bytes = 32000 bytes = one second at 16 kHz s16le
}

func sample(peak int) string {
	lo, hi := peak&0xff, peak>>8&0xff
	one := fmt.Sprintf(`\%03o\%03o`, lo, hi)
	return strings.Repeat(one, 8)
}

// AU-061, AU-062: the peak comes from exactly N seconds; bytes after them
// (the canary) are not read, and the child is stopped.
func TestCaptureReducesToPeakAndIgnoresTrailingBytes(t *testing.T) {
	bin := t.TempDir()
	for name, tc := range map[string]struct {
		peak int
		want int
	}{"signal": {18342, 18342}, "silent": {0, 0}} {
		script(t, bin, "parec", captureScript(tc.peak)+`printf '\377\177\377\177'; exec sleep 30`+"\n")
		r := newReal(t, bin)
		start := time.Now()
		p := r.Capture(parecVector, 1)
		if !p.OK() || p.Peak != tc.want {
			t.Errorf("%s: %+v", name, p)
		}
		if time.Since(start) > 6*time.Second {
			t.Errorf("%s: child was not stopped (%s)", name, time.Since(start))
		}
	}
}

func TestCaptureFailureAndHang(t *testing.T) {
	bin := t.TempDir()
	r := newReal(t, bin)
	script(t, bin, "parec", `echo 'Connection refused' >&2; exit 1`)
	p := r.Capture(parecVector, 1)
	if p.OK() || classifyCause(p) != "connection_refused" {
		t.Errorf("failure: %+v", p)
	}
	script(t, bin, "parec", `exec sleep 30`)
	start := time.Now()
	p = r.Capture(parecVector, 1)
	if p.OK() || !p.TimedOut || time.Since(start) > 8*time.Second {
		t.Errorf("hang: %+v after %s", p, time.Since(start))
	}
}

func TestRootPrefixesEveryFileRead(t *testing.T) {
	root := t.TempDir()
	if err := os.MkdirAll(filepath.Join(root, "etc"), 0o755); err != nil {
		t.Fatal(err)
	}
	os.WriteFile(filepath.Join(root, "etc/asound.conf"), []byte("x"), 0o644)
	os.WriteFile(filepath.Join(root, ".dockerenv"), nil, 0o644)
	r, _ := NewReal(root, "", "linux", []string{"HOME=/home/u"})
	defer r.Close()
	if text, ok := r.ReadFile("/etc/asound.conf"); !ok || text != "x" {
		t.Errorf("%q %t", text, ok)
	}
	if !r.InContainer() {
		t.Error("container marker under the root not seen")
	}
	os.MkdirAll(filepath.Join(root, "home/u/.config/pulse"), 0o755)
	os.WriteFile(filepath.Join(root, "home/u/.config/pulse/default.pa"), []byte("y"), 0o644)
	if text, ok := r.ReadFile("~/.config/pulse/default.pa"); !ok || text != "y" {
		t.Errorf("home file: %q %t", text, ok)
	}
	if _, ok := r.ReadFile("/etc/passwd"); ok {
		t.Error("read outside the root")
	}
}

// B-1: the capture is bounded by N plus 5 seconds in every wait (executable.children.limitsSeconds.parec).
func TestCaptureBoundedWhenChildClosesStdoutAndIgnoresSIGTERM(t *testing.T) {
	bin := t.TempDir()
	script(t, bin, "parec", `trap '' TERM; exec >&-; sleep 12`)
	r := newReal(t, bin)
	start := time.Now()
	p := r.Capture(parecVector, 1)
	if elapsed := time.Since(start); elapsed > 9*time.Second {
		t.Errorf("the capture waited %s, more than N plus 5 seconds", elapsed)
	}
	if p.OK() || classifyCause(p) != "timeout" {
		t.Errorf("a child that recorded nothing and hung must fail as a timeout: %+v", p)
	}
}

func TestCaptureBoundedWhenADescendantHoldsThePipe(t *testing.T) {
	if _, err := exec.LookPath("setsid"); err != nil {
		t.Skip("setsid is not installed")
	}
	bin := t.TempDir()
	script(t, bin, "parec", captureScript(18342)+"setsid sleep 12 &\nexec sleep 12\n")
	r := newReal(t, bin)
	start := time.Now()
	p := r.Capture(parecVector, 1)
	if elapsed := time.Since(start); elapsed > 9*time.Second {
		t.Errorf("the capture waited %s for a descendant outside the process group", elapsed)
	}
	if p.OK() {
		t.Errorf("a capture that needed the deadline must not pass: %+v", p)
	}
}

func TestCaptureExitWithoutASampleIsAFailure(t *testing.T) {
	bin := t.TempDir()
	script(t, bin, "parec", `exit 0`)
	r := newReal(t, bin)
	p := r.Capture(parecVector, 1)
	if p.OK() || classifyCause(p) != "unknown" {
		t.Errorf("an exit 0 without a sample is input_failed, not silent: %+v", p)
	}
}
