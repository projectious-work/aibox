// Package audiobridge reads the audio declaration of a native
// devcontainer.json for audio-bridge@v1 (AU-030 to AU-036). It is pure: it
// parses text and starts no process, opens no connection and reads no file, so
// that inspect_workspace can never claim that a host prerequisite is met
// (AU-035). It mirrors scripts/spec/audio_bridge_reference.py.
package audiobridge

import (
	"encoding/json"
	"regexp"
	"sort"
	"strconv"
	"strings"

	"github.com/tailscale/hujson"
)

// Key is the configuration entry that carries the value of Entry.
const Key = "devcontainer.audio"

// MaxDefinitionBytes is the bound that OPC-110 puts on the definition.
const MaxDefinitionBytes = 2 << 20

var (
	voiceRef       = regexp.MustCompile(`^ghcr\.io/projectious-work/aibox-features/audio/voice(?:[:@].+)?$`)
	diagnosticsRef = regexp.MustCompile(`^ghcr\.io/projectious-work/aibox-features/audio/diagnostics(?:[:@].+)?$`)
	tcpServer      = regexp.MustCompile(`^tcp[46]?:([A-Za-z0-9.-]{1,253}|\[[0-9A-Fa-f:]{2,45}\])(?::([0-9]{1,5}))?$`)
	unixServer     = regexp.MustCompile(`^unix:(/[^\s,]+)$`)
)

var localHosts = map[string]bool{
	"host.docker.internal": true, "host.containers.internal": true,
	"localhost": true, "127.0.0.1": true, "[::1]": true,
}

// Prerequisites are the operator-owned conditions of each route
// (inspection.prerequisites). The entry names them and never states one met.
var Prerequisites = map[string][]string{
	"tcp":          {"host-pulse-server", "host-tcp-listener", "host-acl-scoped", "engine-reaches-host", "host-audio-permission"},
	"socket":       {"host-pulse-server", "host-socket-present", "container-uid-matches-host", "host-audio-permission"},
	"none":         {"bridge-declaration"},
	"unrecognized": {"bridge-declaration"},
}

// Client names the declared Feature references, or nil.
type Client struct {
	Feature       *string `json:"feature"`
	HelperFeature *string `json:"helperFeature"`
}

// Bridge is the declared bridge (schemas/audio-inspection.schema.json).
type Bridge struct {
	Route              string  `json:"route"`
	Server             *string `json:"server"`
	Host               *string `json:"host"`
	Port               *int    `json:"port"`
	HostGatewayAlias   bool    `json:"hostGatewayAlias"`
	PortForwardIgnored *bool   `json:"portForwardIgnored"`
	SocketMount        bool    `json:"socketMount"`
	AlsaConfig         bool    `json:"alsaConfig"`
}

// Entry is the value of the configuration entry devcontainer.audio. It holds
// identifiers and the recognized PULSE_SERVER string only (AU-033).
type Entry struct {
	Client        Client   `json:"client"`
	Bridge        Bridge   `json:"bridge"`
	Prerequisites []string `json:"prerequisites"`
	Findings      []string `json:"findings"`
}

// Server is a parsed PULSE_SERVER value (inspection.server).
type Server struct {
	Route    string // none, tcp, socket or unrecognized
	Host     string
	Port     int
	UnixPath string
}

// ParseServer classifies a PULSE_SERVER value (AU-032). Any form outside the
// two recognized ones is unrecognized.
func ParseServer(value *string) Server {
	if value == nil {
		return Server{Route: "none"}
	}
	if m := tcpServer.FindStringSubmatch(*value); m != nil {
		port := 4713
		if m[2] != "" {
			n, err := strconv.Atoi(m[2])
			if err != nil || n < 1 || n > 65535 {
				return Server{Route: "unrecognized"}
			}
			port = n
		}
		return Server{Route: "tcp", Host: m[1], Port: port}
	}
	// RE2 limits a repeat count to 1000, so the 4000 character bound is checked here.
	if m := unixServer.FindStringSubmatch(*value); m != nil && len(m[1]) <= 4001 {
		return Server{Route: "socket", UnixPath: m[1]}
	}
	return Server{Route: "unrecognized"}
}

type mount struct{ source, target string }

func mountsOf(doc map[string]any) []mount {
	list, _ := doc["mounts"].([]any)
	var out []mount
	for _, item := range list {
		switch m := item.(type) {
		case string:
			values := map[string]string{}
			for _, part := range strings.Split(m, ",") {
				key, value, _ := strings.Cut(part, "=")
				values[key] = value
			}
			out = append(out, mount{
				source: first(values["source"], values["src"]),
				target: first(values["target"], values["dst"], values["destination"]),
			})
		case map[string]any:
			source, _ := m["source"].(string)
			target, _ := m["target"].(string)
			out = append(out, mount{source: source, target: target})
		}
	}
	return out
}

func first(values ...string) string {
	for _, v := range values {
		if v != "" {
			return v
		}
	}
	return ""
}

// Parse reads a devcontainer.json (JSON with comments). A document that is
// not an object gives an empty object, so every member is absent.
func Parse(declaration []byte) (map[string]any, error) {
	standard, err := hujson.Standardize(append([]byte(nil), declaration...))
	if err != nil {
		return nil, err
	}
	var value any
	if err := json.Unmarshal(standard, &value); err != nil {
		return nil, err
	}
	if object, ok := value.(map[string]any); ok {
		return object, nil
	}
	return map[string]any{}, nil
}

// FromDeclaration returns the value of devcontainer.audio for one definition
// text, or nil where the entry is absent (AU-030).
func FromDeclaration(declaration []byte) (*Entry, error) {
	doc, err := Parse(declaration)
	if err != nil {
		return nil, err
	}
	return Inspect(doc), nil
}

// Inspect applies the rules of interfaces.json inspection to a parsed
// definition. The result is nil where no signal of bridge.signals is present.
func Inspect(doc map[string]any) *Entry {
	features, _ := doc["features"].(map[string]any)
	refs := make([]string, 0, len(features))
	for ref := range features {
		refs = append(refs, ref)
	}
	sort.Strings(refs)
	var feature, helper *string
	for i := range refs {
		if feature == nil && voiceRef.MatchString(refs[i]) {
			feature = &refs[i]
		}
		if helper == nil && diagnosticsRef.MatchString(refs[i]) {
			helper = &refs[i]
		}
	}
	env, _ := doc["containerEnv"].(map[string]any)
	var server *string
	if s, ok := env["PULSE_SERVER"].(string); ok {
		server = &s
	}
	mounts := mountsOf(doc)
	socketTarget, hasSocketMount, alsa := "", false, false
	for _, m := range mounts {
		if !hasSocketMount && (strings.HasSuffix(m.target, "/pulse/native") || strings.HasSuffix(m.target, "/pulse")) {
			socketTarget, hasSocketMount = m.target, true
		}
		if m.target == "/etc/asound.conf" {
			alsa = true
		}
	}
	if feature == nil && helper == nil && server == nil && !hasSocketMount && !alsa {
		return nil
	}
	parsed := ParseServer(server)
	route := parsed.Route
	if route == "none" && hasSocketMount {
		route = "socket"
	}
	hasAlias := false
	runArgs, _ := doc["runArgs"].([]any)
	for _, a := range runArgs {
		if s, ok := a.(string); ok && s == "--add-host=host.docker.internal:host-gateway" {
			hasAlias = true
		}
	}
	var ignored *bool
	if route == "tcp" {
		ports, _ := doc["portsAttributes"].(map[string]any)
		attr, _ := ports[strconv.Itoa(parsed.Port)].(map[string]any)
		v := attr != nil && attr["onAutoForward"] == "ignore"
		ignored = &v
	}
	bridge := route == "tcp" || route == "socket" || route == "unrecognized"
	findings := map[string]bool{}
	if feature != nil && !bridge {
		findings["client_without_bridge"] = true
	}
	if feature != nil && helper == nil {
		findings["diagnostics_helper_absent"] = true
	}
	if bridge && feature == nil {
		findings["bridge_without_client"] = true
	}
	if feature == nil && helper != nil {
		findings["helper_without_client"] = true
	}
	if route == "tcp" || route == "socket" {
		findings["bridge_exposes_input"] = true
	}
	if route == "unrecognized" {
		findings["server_unrecognized"] = true
	}
	if route == "tcp" {
		if !localHosts[parsed.Host] {
			findings["server_remote"] = true
		}
		if parsed.Host == "host.docker.internal" && !hasAlias {
			findings["host_alias_needs_add_host"] = true
		}
		if !*ignored {
			findings["port_forward_not_ignored"] = true
		}
	}
	if route == "socket" {
		if server == nil {
			findings["server_unset"] = true
		}
		if !hasSocketMount || (parsed.UnixPath != "" && parsed.UnixPath != socketTarget && parsed.UnixPath != socketTarget+"/native") {
			findings["socket_path_mismatch"] = true
		}
	}
	if (feature != nil || bridge) && !alsa {
		findings["alsa_config_missing"] = true
	}
	if bridge && env["AUDIODRIVER"] != "pulseaudio" {
		findings["audio_driver_unset"] = true
	}
	entry := &Entry{
		Client: Client{Feature: feature, HelperFeature: helper},
		Bridge: Bridge{
			Route: route, HostGatewayAlias: hasAlias, PortForwardIgnored: ignored,
			SocketMount: hasSocketMount, AlsaConfig: alsa,
		},
		Prerequisites: append([]string(nil), Prerequisites[route]...),
		Findings:      []string{},
	}
	if route == "tcp" || route == "socket" {
		entry.Bridge.Server = server
	}
	if route == "tcp" {
		host, port := parsed.Host, parsed.Port
		entry.Bridge.Host, entry.Bridge.Port = &host, &port
	}
	for id := range findings {
		entry.Findings = append(entry.Findings, id)
	}
	sort.Strings(entry.Findings)
	return entry
}
