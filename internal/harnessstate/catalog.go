// Package harnessstate computes the harness state projection of
// harness-state@v2: which harnesses are installed, which are launched and in
// which pane order, where the private home state lives and whether the
// definition asks for host authority. It is a pure function of the text of
// .devcontainer/devcontainer.json; the optional probe (probe.go) only looks at
// the local filesystem.
package harnessstate

import "regexp"

// Identity is one row of interfaces.json harnesses.identities.
type Identity struct {
	ID        string
	Name      string
	HostOnly  bool
	Feature   string // "ai/<id>", empty for the host-only identity
	Pin       string // pinned version, empty for the host-only identity
	Binary    string // executable name in BinDir, empty for the host-only identity
	StateDirs []string
	// MCPTarget and HookTarget are informative copies of the spec; the merge
	// owns its own tables.
	MCPTarget  string
	HookTarget string
}

// BinDir is harnesses.binDir: the image directory of every harness executable.
const BinDir = "/usr/local/bin"

// Catalog is harnesses.order: the twelve identities in catalog order.
var Catalog = []Identity{
	{ID: "claude", Name: "Claude Code", Feature: "ai/claude", Pin: "2.1.308", Binary: "claude", StateDirs: []string{".claude", ".claude.json"}, MCPTarget: ".mcp.json", HookTarget: ".claude/settings.json"},
	{ID: "codex", Name: "OpenAI Codex CLI", Feature: "ai/codex", Pin: "0.165.0", Binary: "codex", StateDirs: []string{".codex"}, MCPTarget: ".codex/config.toml", HookTarget: ".codex/hooks.json"},
	{ID: "gemini", Name: "Gemini CLI", Feature: "ai/gemini", Pin: "0.66.0", Binary: "gemini", StateDirs: []string{".gemini"}, MCPTarget: ".gemini/settings.json", HookTarget: ".gemini/settings.json"},
	{ID: "aider", Name: "Aider", Feature: "ai/aider", Pin: "0.86.2", Binary: "aider", StateDirs: []string{".aider"}},
	{ID: "continue", Name: "Continue CLI", Feature: "ai/continue", Pin: "1.5.47", Binary: "cn", StateDirs: []string{".continue"}, MCPTarget: ".continue/mcpServers/{name}.json"},
	{ID: "cursor", Name: "Cursor (host editor)", HostOnly: true, StateDirs: []string{}, MCPTarget: ".cursor/mcp.json", HookTarget: ".cursor/hooks.json"},
	{ID: "copilot", Name: "GitHub Copilot CLI", Feature: "ai/copilot", Pin: "1.0.105", Binary: "copilot", StateDirs: []string{".copilot"}},
	{ID: "opencode", Name: "opencode (anomalyco)", Feature: "ai/opencode", Pin: "1.19.5", Binary: "opencode", StateDirs: []string{".config/opencode", ".local/share/opencode", ".local/state/opencode"}},
	{ID: "hermes", Name: "Hermes Agent", Feature: "ai/hermes", Pin: "0.19.0", Binary: "hermes", StateDirs: []string{".hermes"}},
	{ID: "tau", Name: "Tau", Feature: "ai/tau", Pin: "0.3.13", Binary: "tau", StateDirs: []string{".tau"}},
	{ID: "vibe", Name: "Mistral Vibe", Feature: "ai/vibe", Pin: "3.0.3", Binary: "vibe", StateDirs: []string{".vibe"}},
	{ID: "pi", Name: "pi coding agent", Feature: "ai/pi", Pin: "1.8.0", Binary: "pi", StateDirs: []string{".pi"}, MCPTarget: ".pi/mcp.json"},
}

// Lookup returns the identity of a catalog id.
func Lookup(id string) (Identity, bool) {
	for _, identity := range Catalog {
		if identity.ID == id {
			return identity, true
		}
	}
	return Identity{}, false
}

// index returns the catalog position of an id, -1 when it is not one.
func index(id string) int {
	for position, identity := range Catalog {
		if identity.ID == id {
			return position
		}
	}
	return -1
}

var (
	// IDPattern is harnesses.idPattern.
	IDPattern = regexp.MustCompile(`^[a-z][a-z0-9_-]{0,31}$`)
	// featureKey is selection.installed.featureKeyPattern.
	featureKey = regexp.MustCompile(`^(?:[a-z0-9.-]+(?::[0-9]+)?/)(?:[a-z0-9._/-]+/)?aibox-features/ai/([a-z]+)(?:[:@].+)?$`)
	userName   = regexp.MustCompile(`^[a-z_][a-z0-9_-]{0,31}$`)
)

// sensitiveKinds is authority.sensitiveKinds.
var sensitiveKinds = []string{"broad_bind_mount", "runtime_socket_mount", "privileged", "host_namespace", "host_hook"}

// findingOrder is the order of findings.static; severity follows the list.
var findingOrder = []string{
	"launch_config_invalid", "harness_invalid_id", "harness_not_in_catalog", "launch_requested_not_installed",
	"installed_not_launched", "order_entry_disabled", "host_only_no_pane", "version_unsupported",
	"home_user_unknown", "home_not_persistent", "home_not_inspected", "home_read_only", "sensitive_request_present",
}

// probeFindingOrder is the order of findings.probe.
var probeFindingOrder = []string{
	"binary_missing", "binary_not_executable", "binary_version_mismatch", "home_copy_present", "runtime_endpoint_visible",
}

var severities = map[string]string{
	"launch_config_invalid": "warning", "harness_invalid_id": "warning", "harness_not_in_catalog": "warning",
	"launch_requested_not_installed": "warning", "installed_not_launched": "info", "order_entry_disabled": "info",
	"host_only_no_pane": "info", "version_unsupported": "warning", "home_user_unknown": "info",
	"home_not_persistent": "warning", "home_not_inspected": "info", "home_read_only": "warning",
	"sensitive_request_present": "warning",
	"binary_missing":            "warning", "binary_not_executable": "warning", "binary_version_mismatch": "warning",
	"home_copy_present": "info", "runtime_endpoint_visible": "warning",
}
