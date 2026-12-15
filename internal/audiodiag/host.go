package audiodiag

import (
	"fmt"
	"strconv"
	"strings"
)

// DefaultPort is the v0 and recipe port (AU-072).
const DefaultPort = 4714

// MinPort and MaxPort bound --port (AU-072).
const (
	MinPort = 1024
	MaxPort = 65535
)

// HostOptions are the flags of aibox-audio host check.
type HostOptions struct {
	Route string // tcp (default) or socket
	Port  int    // 0 means DefaultPort
}

var (
	pgrepVector      = []string{"pgrep", "-x", "pulseaudio"}
	modulesVector    = []string{"pactl", "list", "short", "modules"}
	ssVector         = []string{"ss", "-ltnH"}
	launchctlVector  = []string{"launchctl", "list"}
	hostPulseConfigs = []string{
		"~/.config/pulse/default.pa", "/etc/pulse/default.pa",
		"/opt/homebrew/etc/pulse/default.pa", "/usr/local/etc/pulse/default.pa",
	}
)

func lsofVector(port int) []string {
	return []string{"lsof", "-nP", "-iTCP:" + strconv.Itoa(port), "-sTCP:LISTEN"}
}

// HostProbeVectors lists every argument vector the host checks can start, with
// the port as the placeholder <port> (hostProbes.argv); a test compares it with
// the specification.
func HostProbeVectors() [][]string {
	return [][]string{pactlInfo, modulesVector, ssVector, lsofVector(0), launchctlVector, pgrepVector}
}

// module is the argument list of one module-native-protocol-tcp line.
type module map[string]string

func parseModule(line string) module {
	var args string
	if strings.Count(line, "\t") >= 2 {
		args = strings.Split(line, "\t")[2]
	} else if fields := strings.Fields(line); len(fields) > 2 {
		args = strings.Join(fields[2:], " ")
	}
	out := module{}
	for _, token := range strings.Fields(args) {
		if key, value, ok := strings.Cut(token, "="); ok {
			out[key] = value
		}
	}
	return out
}

func (m module) port() int {
	if v, ok := m["port"]; ok {
		if n, err := strconv.Atoi(v); err == nil {
			return n
		}
	}
	return 4713
}

var aclOrder = []string{"scoped", "cookie_only", "broad", "open"}

func aclRank(class string) int {
	for i, c := range aclOrder {
		if c == class {
			return i
		}
	}
	return 0
}

// aclClass classifies one module line by diagnostics.host.exposure (AU-075).
func aclClass(m module) string {
	var acl []string
	for _, entry := range strings.Split(m["auth-ip-acl"], ";") {
		if entry != "" {
			acl = append(acl, entry)
		}
	}
	switch strings.ToLower(m["auth-anonymous"]) {
	case "1", "true", "yes", "on":
		return "open"
	}
	for _, entry := range acl {
		if entry == "0.0.0.0/0" || entry == "::/0" {
			return "open"
		}
	}
	if len(acl) == 0 {
		return "cookie_only"
	}
	for _, entry := range acl {
		address, bits, ok := strings.Cut(entry, "/")
		if !ok {
			continue
		}
		prefix, err := strconv.Atoi(bits)
		if err != nil {
			continue
		}
		limit := 16
		if strings.Contains(address, ":") {
			limit = 64
		}
		if prefix < limit {
			return "broad"
		}
	}
	return "scoped"
}

// bindClass classifies a listener address (diagnostics.host.bindClasses).
func bindClass(address string) string {
	host := address
	if i := strings.LastIndex(address, ":"); i >= 0 {
		host = address[:i]
	}
	host = strings.Trim(host, "[]")
	switch {
	case host == "*" || host == "0.0.0.0" || host == "::" || host == "":
		return "any"
	case strings.HasPrefix(host, "127.") || host == "::1" || host == "localhost":
		return "loopback"
	}
	return "specific"
}

// Host runs the host checks of diagnostics.host.checks in order. It starts
// only the probes of hostProbes, never in a container, and changes nothing
// (AU-070 to AU-079).
func Host(sys System, opts HostOptions) Document {
	port := opts.Port
	if port == 0 {
		port = DefaultPort
	}
	route := opts.Route
	if route == "" {
		route = "tcp"
	}
	tcp := route == "tcp"
	moduleID := "tcp-module"
	if !tcp {
		moduleID = "unix-socket"
	}
	none := OptionalTests{}

	if sys.InContainer() {
		ids := []struct {
			id       string
			required bool
		}{{"pactl-present", true}, {"server-running", true}, {moduleID, true}, {"tcp-exposure", tcp}, {"tcp-listening", tcp},
			{"persistence", false}, {"autostart", false}, {"loopback-connect", false}}
		var checks []Check
		for _, i := range ids {
			checks = append(checks, skipped(i.id, i.required, "not_authorized"))
		}
		d := finish("host", route, checks, none)
		d.Diagnosis = Diagnosis{Class: "host_scope_refused"}
		return d
	}

	darwin := sys.Platform() == "darwin"
	var checks []Check

	// pactl-present
	c1 := newCheck("pactl-present", "pass", true)
	if !sys.HasCommand("pactl") {
		c1.Status = "fail"
		c1 = c1.withClass("host_tools_missing")
	}
	checks = append(checks, c1)

	// server-running: the server address is always explicit, so libpulse
	// never starts a server (AU-079).
	runtimeDir, runtimeSet := sys.Getenv("XDG_RUNTIME_DIR")
	runtimeSet = runtimeSet && runtimeDir != ""
	unixServer := "unix:" + runtimeDir + "/pulse/native"
	flavor := ""
	var c2 Check
	switch {
	case c1.Status != "pass":
		c2 = skipped("server-running", true, "prerequisite_failed")
	case darwin && tcp:
		if !sys.HasCommand("pgrep") {
			c2 = skipped("server-running", true, "command_absent")
		} else if p := sys.Run(pgrepVector, nil, PactlLimit); p.Exit == 0 && !p.TimedOut {
			flavor = "pulseaudio"
			c2 = newCheck("server-running", "pass", true).with("flavor", flavor)
		} else {
			c2 = newCheck("server-running", "fail", true).withClass("server_not_running")
		}
	case !runtimeSet:
		c2 = skipped("server-running", true, "prerequisite_failed")
	case tcp && !sys.Exists(runtimeDir+"/pulse/native"):
		c2 = newCheck("server-running", "fail", true).withClass("server_not_running")
	default:
		if p := sys.Run(pactlInfo, &unixServer, PactlLimit); p.OK() {
			flavor = flavorOf(p.Stdout)
			c2 = newCheck("server-running", "pass", true).with("flavor", flavor)
		} else {
			c2 = newCheck("server-running", "fail", true).withClass("server_not_running")
		}
	}
	checks = append(checks, c2)

	loopback := "tcp:127.0.0.1:" + strconv.Itoa(port)
	var modules []module
	bind := ""
	if tcp {
		// tcp-module
		var c3 Check
		if c2.Status != "pass" {
			c3 = skipped("tcp-module", true, "prerequisite_failed")
		} else {
			server := &unixServer
			if darwin {
				server = &loopback
			}
			p := sys.Run(modulesVector, server, PactlLimit)
			if !p.OK() {
				cause := classifyCause(p)
				class := "tcp_module_missing"
				if cause == "access_denied" || cause == "connection_terminated" {
					class = "acl_refuses_loopback"
				}
				c3 = newCheck("tcp-module", "fail", true).with("cause", cause).withClass(class)
			} else {
				for _, line := range strings.Split(p.Stdout, "\n") {
					if strings.Contains(line, "module-native-protocol-tcp") {
						modules = append(modules, parseModule(line))
					}
				}
				if len(modules) == 0 {
					c3 = newCheck("tcp-module", "fail", true).withClass("tcp_module_missing")
				} else {
					chosen := modules[0]
					for _, m := range modules {
						if m.port() == port {
							chosen = m
							break
						}
					}
					c3 = newCheck("tcp-module", "pass", true).with("port", chosen.port())
					if chosen.port() != port {
						c3.Status = "warn"
					}
				}
			}
		}
		checks = append(checks, c3)

		// tcp-exposure
		var c4 Check
		if len(modules) == 0 {
			c4 = skipped("tcp-exposure", true, "prerequisite_failed")
		} else {
			worst := "scoped"
			for _, m := range modules {
				if class := aclClass(m); aclRank(class) > aclRank(worst) {
					worst = class
				}
			}
			status := map[string]string{"scoped": "pass", "broad": "warn", "cookie_only": "warn", "open": "fail"}[worst]
			c4 = newCheck("tcp-exposure", status, true).with("acl", worst).withClass("exposure_open")
		}
		checks = append(checks, c4)

		// tcp-listening
		var c5 Check
		switch {
		case len(modules) == 0:
			c5 = skipped("tcp-listening", true, "prerequisite_failed")
		case sys.HasCommand("ss") || sys.HasCommand("lsof"):
			var addresses []string
			if sys.HasCommand("ss") {
				out := sys.Run(ssVector, nil, PactlLimit).Stdout
				for _, line := range strings.Split(out, "\n") {
					if f := strings.Fields(line); len(f) >= 4 && strings.HasSuffix(f[3], ":"+strconv.Itoa(port)) {
						addresses = append(addresses, f[3])
					}
				}
			} else {
				out := sys.Run(lsofVector(port), nil, PactlLimit).Stdout
				lines := strings.Split(out, "\n")
				for i, line := range lines {
					f := strings.Fields(line)
					if i == 0 || len(f) == 0 {
						continue
					}
					if strings.HasSuffix(strings.TrimRight(line, " \t\r"), "(LISTEN)") && len(f) >= 2 {
						addresses = append(addresses, f[len(f)-2])
					} else {
						addresses = append(addresses, f[len(f)-1])
					}
				}
			}
			if len(addresses) == 0 {
				c5 = newCheck("tcp-listening", "fail", true).withClass("port_not_listening")
			} else {
				bind = bindClass(addresses[0])
				c5 = newCheck("tcp-listening", "pass", true).with("bind", bind)
				if bind == "loopback" && !darwin {
					c5.Status = "warn"
				}
			}
		default:
			c5 = skipped("tcp-listening", true, "command_absent")
		}
		checks = append(checks, c5)
	} else {
		var c3 Check
		switch {
		case c2.Status != "pass":
			c3 = skipped("unix-socket", true, "prerequisite_failed")
		case sys.Exists(runtimeDir + "/pulse/native"):
			c3 = newCheck("unix-socket", "pass", true)
		default:
			c3 = newCheck("unix-socket", "fail", true).withClass("socket_missing")
		}
		checks = append(checks, c3,
			skipped("tcp-exposure", false, "not_applicable"), skipped("tcp-listening", false, "not_applicable"))
	}

	// persistence
	switch {
	case !tcp || flavor == "pipewire":
		checks = append(checks, skipped("persistence", false, "not_applicable"))
	case c2.Status != "pass":
		checks = append(checks, skipped("persistence", false, "prerequisite_failed"))
	default:
		c := newCheck("persistence", "warn", false)
		if persistsPort(sys, port) {
			c.Status = "pass"
		}
		checks = append(checks, c)
	}

	// autostart
	if !darwin {
		checks = append(checks, skipped("autostart", false, "not_applicable"))
	} else {
		c := newCheck("autostart", "warn", false)
		if p := sys.Run(launchctlVector, nil, PactlLimit); strings.Contains(strings.ToLower(p.Stdout), "pulseaudio") {
			c.Status = "pass"
		}
		checks = append(checks, c)
	}

	// loopback-connect
	switch {
	case !tcp || darwin:
		checks = append(checks, skipped("loopback-connect", false, "not_applicable"))
	case len(modules) == 0:
		checks = append(checks, skipped("loopback-connect", false, "prerequisite_failed"))
	case bind == "specific":
		checks = append(checks, skipped("loopback-connect", false, "not_applicable"))
	default:
		c := newCheck("loopback-connect", "warn", false)
		if p := sys.Run(pactlInfo, &loopback, PactlLimit); p.Exit == 0 && !p.TimedOut {
			c.Status = "pass"
		}
		checks = append(checks, c)
	}
	return finish("host", route, checks, none)
}

// persistsPort reads the first existing server configuration of
// hostProbes.files and looks for an uncommented module line with the port.
func persistsPort(sys System, port int) bool {
	text := ""
	for _, path := range hostPulseConfigs {
		if t, ok := sys.ReadFile(path); ok && t != "" {
			text = t
			break
		}
	}
	want := fmt.Sprintf("port=%d", port)
	for _, line := range strings.Split(text, "\n") {
		if strings.HasPrefix(strings.TrimLeft(line, " \t"), "#") || !strings.Contains(line, "module-native-protocol-tcp") {
			continue
		}
		for _, token := range strings.Fields(line) {
			if token == want {
				return true
			}
		}
	}
	return false
}
