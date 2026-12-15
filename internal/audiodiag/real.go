//go:build unix

package audiodiag

import (
	"bytes"
	"errors"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
	"time"
)

// maxOutput bounds what is read of any child (a limit, not a contract).
const maxOutput = 1 << 20

// Real is the System of the executable. Root, Platform and ContainerMarkers
// are the seams of aibox-audio-test; the shipped binary leaves them empty
// (AU-064): every file is then read at its real path.
type Real struct {
	// Root is prefixed to every file read and to container detection.
	Root string
	// PlatformName overrides runtime-derived platform detection (test build).
	PlatformName string
	// GOOS is the runtime platform of the executable.
	GOOS string

	// Env is the process environment, as read by os.Environ.
	Env []string

	private string
}

// NewReal returns the System of the executable. The private HOME of the
// children (a temporary directory of mode 0700, executable.environment.private)
// is created when the first child starts and removed by Close.
func NewReal(root, platformName, goos string, env []string) (*Real, error) {
	return &Real{Root: root, PlatformName: platformName, GOOS: goos, Env: env}, nil
}

func (r *Real) privateDir() string {
	if r.private == "" {
		dir, err := os.MkdirTemp("", "aibox-audio-")
		if err != nil {
			return os.DevNull
		}
		r.private = dir
	}
	return r.private
}

// Close removes the private directory, and nothing else (AU-062).
func (r *Real) Close() error {
	if r.private == "" {
		return nil
	}
	dir := r.private
	r.private = ""
	return os.RemoveAll(dir)
}

func (r *Real) Getenv(key string) (string, bool) {
	prefix := key + "="
	for _, entry := range r.Env {
		if strings.HasPrefix(entry, prefix) {
			return entry[len(prefix):], true
		}
	}
	return "", false
}

// lookPath finds an executable on the PATH that the children get, which is
// the PATH of the invoking process (executable.environment.passed).
func (r *Real) lookPath(name string) (string, bool) {
	path, _ := r.Getenv("PATH")
	for _, dir := range filepath.SplitList(path) {
		if dir == "" {
			continue
		}
		candidate := filepath.Join(dir, name)
		info, err := os.Stat(candidate)
		if err == nil && !info.IsDir() && info.Mode()&0o111 != 0 {
			return candidate, true
		}
	}
	return "", false
}

func (r *Real) HasCommand(name string) bool {
	_, ok := r.lookPath(name)
	return ok
}

func (r *Real) Platform() string {
	if r.PlatformName != "" {
		return r.PlatformName
	}
	if r.GOOS == "darwin" {
		return "darwin"
	}
	return "linux"
}

func (r *Real) path(p string) string {
	if strings.HasPrefix(p, "~/") {
		home, _ := r.Getenv("HOME")
		p = filepath.Join(home, p[2:])
	}
	return filepath.Join(r.Root, p)
}

func (r *Real) ReadFile(p string) (string, bool) {
	file, err := os.Open(r.path(p))
	if err != nil {
		return "", false
	}
	defer file.Close()
	data, err := io.ReadAll(io.LimitReader(file, maxOutput))
	if err != nil {
		return "", false
	}
	return string(data), true
}

// Exists reports whether a path (or a glob pattern) names something.
func (r *Real) Exists(p string) bool {
	matches, err := filepath.Glob(r.path(p))
	return err == nil && len(matches) > 0
}

func (r *Real) InContainer() bool {
	return r.Exists("/.dockerenv") || r.Exists("/run/.containerenv")
}

// childEnv is the whole environment of a child (executable.environment): the
// variables passed, LC_ALL=C and the private HOME and XDG_CONFIG_HOME.
func (r *Real) childEnv(server *string) []string {
	private := r.privateDir()
	env := []string{"LC_ALL=C", "HOME=" + private, "XDG_CONFIG_HOME=" + private}
	for _, key := range []string{"PATH", "XDG_RUNTIME_DIR", "AUDIODRIVER"} {
		if v, ok := r.Getenv(key); ok {
			env = append(env, key+"="+v)
		}
	}
	if server != nil {
		env = append(env, "PULSE_SERVER="+*server)
	}
	return env
}

func (r *Real) command(argv []string, server *string) *exec.Cmd {
	// exec.Command with an argument vector never uses a shell (AU-063).
	program, ok := r.lookPath(argv[0])
	if !ok {
		program = argv[0]
	}
	cmd := exec.Command(program, argv[1:]...)
	cmd.Env = r.childEnv(server)
	cmd.Dir = r.privateDir()
	cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
	return cmd
}

type capped struct {
	buf bytes.Buffer
}

func (c *capped) Write(p []byte) (int, error) {
	if room := maxOutput - c.buf.Len(); room > 0 {
		c.buf.Write(p[:min(len(p), room)])
	}
	return len(p), nil
}

func signalGroup(cmd *exec.Cmd, sig syscall.Signal) {
	if cmd.Process != nil {
		_ = syscall.Kill(-cmd.Process.Pid, sig)
	}
}

// Run starts one argument vector and waits for it up to the limit.
func (r *Real) Run(argv []string, server *string, limit time.Duration) Probe {
	cmd := r.command(argv, server)
	var stdout, stderr capped
	cmd.Stdout, cmd.Stderr = &stdout, &stderr
	if err := cmd.Start(); err != nil {
		return Probe{Exit: 127}
	}
	done := make(chan error, 1)
	go func() { done <- cmd.Wait() }()
	timer := time.NewTimer(limit)
	defer timer.Stop()
	probe := Probe{}
	select {
	case err := <-done:
		probe.Exit = exitCode(err)
	case <-timer.C:
		probe.TimedOut = true
		signalGroup(cmd, syscall.SIGKILL)
		<-done
		probe.Exit = -1
	}
	probe.Stdout, probe.Stderr = stdout.buf.String(), stderr.buf.String()
	return probe
}

func exitCode(err error) int {
	if err == nil {
		return 0
	}
	var exit *exec.ExitError
	if errors.As(err, &exit) {
		return exit.ExitCode()
	}
	return -1
}

// sampleBytesPerSecond is the raw s16le stream of the parec vector (16 kHz, mono).
const sampleBytesPerSecond = 16000 * 2

// Capture starts the parec vector, reads at most `seconds` of samples in
// memory, reduces them to the peak magnitude and stops the child: SIGTERM
// after the duration, SIGKILL after 2 more seconds (executable.parec). No
// sample is written anywhere (AU-062).
func (r *Real) Capture(argv []string, seconds int) Probe {
	cmd := r.command(argv, nil)
	// parec reads PULSE_SERVER from the environment of the caller (container check).
	if v, ok := r.Getenv("PULSE_SERVER"); ok {
		cmd.Env = append(cmd.Env, "PULSE_SERVER="+v)
	}
	reader, writer, err := os.Pipe()
	if err != nil {
		return Probe{Exit: -1}
	}
	var stderr capped
	cmd.Stdout, cmd.Stderr = writer, &stderr
	if err := cmd.Start(); err != nil {
		reader.Close()
		writer.Close()
		return Probe{Exit: 127}
	}
	writer.Close()
	defer reader.Close()

	type result struct {
		peak, bytes int
		eof         bool
	}
	read := make(chan result, 1)
	go func() {
		budget := seconds * sampleBytesPerSecond
		buf := make([]byte, 4096)
		var peak, total int
		var carry []byte
		eof := false
		for {
			n, err := reader.Read(buf)
			// Only the first `seconds` of samples count; a faster stream is drained so that the child is
			// stopped by the duration, not by the volume (AU-061).
			if room := budget - total; room > 0 {
				use := min(n, room)
				chunk := append(carry, buf[:use]...)
				total += use
				i := 0
				for ; i+1 < len(chunk); i += 2 {
					v := int(int16(uint16(chunk[i]) | uint16(chunk[i+1])<<8))
					if v < 0 {
						v = -v
					}
					peak = max(peak, v)
				}
				carry = append([]byte(nil), chunk[i:]...)
			}
			if err != nil {
				eof = true
				break
			}
		}
		read <- result{peak, total, eof}
	}()
	done := make(chan error, 1)
	go func() { done <- cmd.Wait() }()

	// One deadline of N plus 5 seconds covers every wait (executable.children.limitsSeconds.parec). The
	// duration timer sends SIGTERM at N seconds and SIGKILL 2 seconds later; the deadline sends SIGKILL to the
	// group and closes the reader, so a child that closes stdout and ignores SIGTERM, or a descendant that left
	// the process group and holds the pipe, cannot keep the check waiting.
	var got result
	var waitErr error
	haveRead, haveDone := false, false
	stopped, forced := false, false
	soft := time.NewTimer(time.Duration(seconds) * time.Second)
	hard := time.NewTimer(time.Duration(seconds+5) * time.Second)
	defer soft.Stop()
	defer hard.Stop()
	var kill <-chan time.Time
	for !(haveRead && haveDone) {
		select {
		case waitErr = <-done:
			haveDone = true
		case got = <-read:
			haveRead = true
		case <-soft.C:
			stopped = true
			signalGroup(cmd, syscall.SIGTERM)
			kill = time.After(2 * time.Second)
		case <-kill:
			signalGroup(cmd, syscall.SIGKILL)
			kill = nil
		case <-hard.C:
			stopped, forced = true, true
			signalGroup(cmd, syscall.SIGKILL)
			_ = cmd.Process.Kill()
			reader.Close()
			// the child is dead; give the two goroutines a moment, then report what is known
			grace := time.After(2 * time.Second)
			for !(haveRead && haveDone) {
				select {
				case waitErr = <-done:
					haveDone = true
				case got = <-read:
					haveRead = true
				case <-grace:
					haveRead, haveDone = true, true
				}
			}
		}
	}
	probe := Probe{Peak: got.peak}
	switch {
	case stopped:
		// A child that was stopped without having delivered a sample did not record: a timeout, not a
		// silent microphone.
		if got.bytes == 0 || forced {
			probe.TimedOut = true
			probe.Exit = -1
		}
	default:
		probe.Exit = exitCode(waitErr)
		if probe.Exit == 0 && got.bytes == 0 {
			// parec ended by itself without one sample: nothing was recorded, which is a failure.
			probe.Exit = -1
		}
	}
	probe.Stderr = stderr.buf.String()
	return probe
}
