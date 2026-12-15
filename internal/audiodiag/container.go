package audiodiag

import (
	"fmt"
	"io"
	"regexp"
	"strings"
	"time"

	"github.com/projectious-work/aibox/internal/audiobridge"
)

// Limits and vectors of executable.children (AU-063).
const (
	PactlLimit = 5 * time.Second
	PlayLimit  = 10 * time.Second
	// DefaultSeconds, MinSeconds and MaxSeconds bound --seconds (executable.seconds).
	DefaultSeconds = 2
	MinSeconds     = 1
	MaxSeconds     = 5
)

var (
	pactlInfo       = []string{"pactl", "info"}
	pactlSinks      = []string{"pactl", "list", "short", "sinks"}
	pactlSources    = []string{"pactl", "list", "short", "sources"}
	pactlDefaultSrc = []string{"pactl", "get-default-source"}
	playVector      = []string{"play", "-q", "-n", "synth", "0.5", "sine", "440"}
	parecVector     = []string{"parec", "--raw", "--format=s16le", "--rate=16000", "--channels=1", "--device=@DEFAULT_SOURCE@"}
)

// ChildVectors lists every argument vector the container checks can start
// (executable.children.container); a test compares it with the specification.
func ChildVectors() [][]string {
	return [][]string{pactlInfo, pactlSinks, pactlSources, pactlDefaultSrc, playVector, parecVector}
}

var containerBinaries = []string{"pactl", "parec", "sox", "play"}

// ContainerOptions are the flags of aibox-audio check.
type ContainerOptions struct {
	Play      bool
	InputTest bool
	Seconds   int
	// Notice receives the one line printed before the microphone is read
	// (standard error). It may be nil.
	Notice io.Writer
}

// InputNotice is the line of executable.consent.
func InputNotice(seconds int) string {
	return fmt.Sprintf("aibox-audio: reading the microphone for %d seconds; no audio is kept.", seconds)
}

// Container runs the container checks of diagnostics.container.checks in
// order and changes nothing (AU-052).
func Container(sys System, opts ContainerOptions) Document {
	if opts.Seconds == 0 {
		opts.Seconds = DefaultSeconds
	}
	var checks []Check

	// client-binaries: a PATH lookup and a file lookup, no run.
	var missing []string
	for _, name := range containerBinaries {
		if !sys.HasCommand(name) {
			missing = append(missing, name)
		}
	}
	if !sys.Exists("/usr/lib/*/alsa-lib/libasound_module_pcm_pulse.so") {
		missing = append(missing, "alsa-plugin")
	}
	c1 := newCheck("client-binaries", "pass", true)
	if len(missing) > 0 {
		c1.Status = "fail"
		c1 = c1.with("missing", missing).withClass("client_missing")
	}
	checks = append(checks, c1)

	// bridge-env
	serverValue, serverSet := sys.Getenv("PULSE_SERVER")
	var serverPtr *string
	if serverSet {
		serverPtr = &serverValue
	}
	parsed := audiobridge.ParseServer(serverPtr)
	var c2 Check
	switch {
	case !serverSet:
		c2 = newCheck("bridge-env", "fail", true).withClass("client_misconfigured")
	case parsed.Route == "unrecognized":
		c2 = newCheck("bridge-env", "warn", true)
	default:
		status := "pass"
		if driver, _ := sys.Getenv("AUDIODRIVER"); driver != "pulseaudio" {
			status = "warn"
		}
		c2 = newCheck("bridge-env", status, true).with("server", serverValue)
	}
	checks = append(checks, c2)

	// server-reachable
	var c3 Check
	if c1.Status == "fail" || c2.Status == "fail" {
		c3 = skipped("server-reachable", true, "prerequisite_failed")
	} else if p := sys.Run(pactlInfo, serverPtr, PactlLimit); p.OK() {
		c3 = newCheck("server-reachable", "pass", true).with("flavor", flavorOf(p.Stdout))
	} else {
		c3 = newCheck("server-reachable", "fail", true).with("cause", classifyCause(p)).withClass("host_service_unreachable")
	}
	checks = append(checks, c3)

	// sink-present
	var c4 Check
	if c3.Status != "pass" {
		c4 = skipped("sink-present", true, "prerequisite_failed")
	} else if p := sys.Run(pactlSinks, serverPtr, PactlLimit); !p.OK() {
		c4 = newCheck("sink-present", "fail", true).with("cause", classifyCause(p)).withClass("host_service_unreachable")
	} else {
		n := countLines(p.Stdout)
		c4 = newCheck("sink-present", "pass", true).with("count", n)
		if n == 0 {
			c4.Status = "fail"
			c4 = c4.withClass("host_service_no_device")
		}
	}
	checks = append(checks, c4)

	// source-present
	sources := 0
	var c5 Check
	if c3.Status != "pass" {
		c5 = skipped("source-present", false, "prerequisite_failed")
	} else if p := sys.Run(pactlSources, serverPtr, PactlLimit); !p.OK() {
		c5 = newCheck("source-present", "fail", false).with("cause", classifyCause(p)).withClass("host_service_unreachable")
	} else {
		for _, line := range strings.Split(p.Stdout, "\n") {
			if strings.TrimSpace(line) == "" {
				continue
			}
			columns := strings.Split(line, "\t")
			if len(columns) > 1 && !strings.HasSuffix(columns[1], ".monitor") {
				sources++
			}
		}
		c5 = newCheck("source-present", "pass", false).with("count", sources)
		if sources == 0 {
			c5.Status = "warn"
		}
	}
	checks = append(checks, c5)

	// alsa-route
	c6 := newCheck("alsa-route", "warn", false)
	if text, ok := sys.ReadFile("/etc/asound.conf"); ok && RoutesToPulse(text) {
		c6.Status = "pass"
	}
	checks = append(checks, c6)

	// output-play (AU-060)
	var c7 Check
	switch {
	case !opts.Play:
		c7 = skipped("output-play", false, "not_requested")
	case c3.Status != "pass" || c4.Status != "pass":
		c7 = skipped("output-play", false, "prerequisite_failed")
	default:
		if p := sys.Run(playVector, serverPtr, PlayLimit); p.OK() {
			c7 = newCheck("output-play", "pass", false)
		} else {
			c7 = newCheck("output-play", "fail", false).withClass("output_failed")
		}
	}
	checks = append(checks, c7)

	// input-level (AU-061, AU-062)
	var c8 Check
	switch {
	case !opts.InputTest:
		c8 = skipped("input-level", false, "not_requested")
	case c3.Status != "pass" || c5.Status != "pass" || sources == 0:
		c8 = skipped("input-level", false, "prerequisite_failed")
	default:
		defaultSource := sys.Run(pactlDefaultSrc, serverPtr, PactlLimit)
		if defaultSource.OK() && strings.HasSuffix(strings.TrimSpace(defaultSource.Stdout), ".monitor") {
			c8 = skipped("input-level", false, "prerequisite_failed")
			break
		}
		if opts.Notice != nil {
			fmt.Fprintln(opts.Notice, InputNotice(opts.Seconds))
		}
		p := sys.Capture(parecVector, opts.Seconds)
		if !p.OK() {
			c8 = newCheck("input-level", "fail", false).with("cause", classifyCause(p)).withClass("input_failed")
		} else {
			class, status := "silent", "warn"
			if p.Peak > SilentPeak {
				class, status = "signal", "pass"
			}
			c8 = newCheck("input-level", status, false).with("peak", class).with("seconds", opts.Seconds)
		}
	}
	checks = append(checks, c8)

	route := parsed.Route
	if route != "tcp" && route != "socket" {
		route = "unknown"
	}
	return finish("container", route, checks, OptionalTests{Play: opts.Play, InputTest: opts.InputTest})
}

// SilentPeak is the largest peak magnitude of the class silent (executable.peakClasses).
const SilentPeak = 3

func countLines(text string) int {
	n := 0
	for _, line := range strings.Split(text, "\n") {
		if strings.TrimSpace(line) != "" {
			n++
		}
	}
	return n
}

var (
	pcmDefault = regexp.MustCompile(`^\s*pcm\.!default\b(.*)$`)
	typePulse  = regexp.MustCompile(`\btype\s+pulse\b`)
)

// RoutesToPulse reports whether an uncommented pcm.!default block (or the
// single line form) selects the pulse plugin; ctl.!default does not count (AU-055).
func RoutesToPulse(text string) bool {
	var lines []string
	for _, line := range strings.Split(text, "\n") {
		line = strings.TrimSuffix(line, "\r")
		if !strings.HasPrefix(strings.TrimLeft(line, " \t"), "#") {
			lines = append(lines, line)
		}
	}
	for n, line := range lines {
		m := pcmDefault.FindStringSubmatch(line)
		if m == nil {
			continue
		}
		rest := strings.TrimSpace(m[1])
		if strings.HasPrefix(rest, "{") {
			body := []string{rest[1:]}
			depth := 1 + strings.Count(rest[1:], "{") - strings.Count(rest, "}")
			for k := n; depth > 0 && k+1 < len(lines); {
				k++
				depth += strings.Count(lines[k], "{") - strings.Count(lines[k], "}")
				body = append(body, lines[k])
			}
			for _, b := range body {
				if typePulse.MatchString(b) {
					return true
				}
			}
			return false
		}
		return strings.Trim(rest, `"`) == "pulse"
	}
	return false
}
