package tex

import (
	"fmt"
	"path"
	"sort"
	"strconv"
	"strings"
)

// ServiceName is previewSite.serviceName.
const ServiceName = "latex-preview"

func isLoop(h *string) bool {
	return h != nil && (*h == "127.0.0.1" || *h == "::1" || *h == "localhost" || strings.HasPrefix(*h, "127."))
}

func toInt(v any) int {
	switch x := v.(type) {
	case int:
		return x
	case int64:
		return int(x)
	case uint64:
		return int(x)
	case float64:
		return int(x)
	case string:
		n, _ := strconv.Atoi(x)
		return n
	}
	return 0
}

type portEntry struct {
	host   *string
	target int
}

func portEntries(svc map[string]any) []portEntry {
	var out []portEntry
	list, _ := svc["ports"].([]any)
	for _, p := range list {
		if m, ok := p.(map[string]any); ok {
			var h *string
			if s, ok := m["host_ip"].(string); ok {
				h = &s
			}
			out = append(out, portEntry{h, toInt(m["target"])})
			continue
		}
		s := strings.SplitN(fmt.Sprint(p), "/", 2)[0]
		var host *string
		var parts []string
		if strings.HasPrefix(s, "[") {
			end := strings.Index(s, "]")
			if end > 0 {
				h := s[1:end]
				host = &h
				parts = strings.Split(strings.TrimLeft(s[end+1:], ":"), ":")
			}
		} else {
			parts = strings.Split(s, ":")
			if len(parts) == 3 {
				host = &parts[0]
			}
		}
		if len(parts) == 0 {
			parts = []string{"0"}
		}
		out = append(out, portEntry{host, toInt(parts[len(parts)-1])})
	}
	return out
}

type mount struct {
	typ, source string
	ro          bool
}

func mounts(svc map[string]any) []mount {
	var out []mount
	list, _ := svc["volumes"].([]any)
	for _, v := range list {
		if m, ok := v.(map[string]any); ok {
			t, _ := m["type"].(string)
			if t == "" {
				t = "volume"
			}
			src, _ := m["source"].(string)
			ro, _ := m["read_only"].(bool)
			out = append(out, mount{t, src, ro})
			continue
		}
		parts := strings.Split(fmt.Sprint(v), ":")
		ro := len(parts) >= 3 && parts[len(parts)-1] == "ro"
		typ := "volume"
		if strings.HasPrefix(parts[0], ".") || strings.HasPrefix(parts[0], "/") || strings.HasPrefix(parts[0], "~") {
			typ = "bind"
		}
		out = append(out, mount{typ, parts[0], ro})
	}
	return out
}

func truthy(v any) bool {
	switch x := v.(type) {
	case nil:
		return false
	case bool:
		return x
	case string:
		return x != ""
	case []any:
		return len(x) > 0
	case map[string]any:
		return len(x) > 0
	}
	return true
}

// Exposure analyses a parsed Compose document (PV-187): composeDir is the directory of the Compose file and
// cacheDir the normalized workspace cache directory, both on the same footing (both relative to the workspace or
// both absolute).
func Exposure(compose map[string]any, composeDir, cacheDir string) []string {
	services, _ := compose["services"].(map[string]any)
	raw, named := services[ServiceName]
	svc, ok := raw.(map[string]any)
	if !named || (raw != nil && !ok) {
		return []string{"preview_service_absent"}
	}
	if raw == nil { // `latex-preview:` without a value: a service that restricts nothing
		svc = map[string]any{}
	}
	f := map[string]bool{}
	cache := path.Clean(cacheDir)
	for _, p := range portEntries(svc) {
		if !isLoop(p.host) {
			f["preview_public_bind"] = true
		}
	}
	for _, m := range mounts(svc) {
		if m.typ == "tmpfs" || !m.ro {
			f["preview_writable_mount"] = true
		}
		if m.typ == "bind" {
			if path.Clean(path.Join(composeDir, m.source)) != cache {
				f["preview_mounts_workspace"] = true
			}
			if m.source == "/var/run/docker.sock" || m.source == "/run/docker.sock" {
				f["preview_privileged"] = true
			}
		}
	}
	if truthy(svc["privileged"]) || truthy(svc["cap_add"]) || truthy(svc["devices"]) {
		f["preview_privileged"] = true
	}
	for _, k := range []string{"network_mode", "pid", "ipc", "volumes_from", "security_opt"} {
		if _, has := svc[k]; has {
			f["preview_privileged"] = true
		}
	}
	if img, _ := svc["image"].(string); !strings.Contains(img, "@sha256:") {
		f["preview_image_unpinned"] = true
	}
	if truthy(svc["environment"]) || truthy(svc["env_file"]) || truthy(svc["secrets"]) {
		f["preview_environment_set"] = true
	}
	if ro, _ := svc["read_only"].(bool); !ro {
		f["preview_rootfs_writable"] = true
	}
	user := strings.SplitN(fmt.Sprint(orEmpty(svc["user"])), ":", 2)[0]
	if user == "" || user == "0" || user == "root" {
		f["preview_user_root"] = true
	}
	cmd, _ := svc["command"].([]any)
	port := 8765
	for i, a := range cmd {
		if a == "--port" && i+1 < len(cmd) {
			port = toInt(cmd[i+1])
		}
	}
	pe := portEntries(svc)
	if len(pe) > 1 {
		f["preview_publishes_extra_port"] = true
	}
	for _, p := range pe {
		if p.target != port {
			f["preview_publishes_extra_port"] = true
		}
	}
	out := make([]string, 0, len(f))
	for k := range f {
		out = append(out, k)
	}
	sort.Strings(out)
	return out
}

func orEmpty(v any) any {
	if v == nil {
		return ""
	}
	return v
}

// ExposureLine is the summary line of `aibox-tex check` (PV-187).
func ExposureLine(ids []string, errorIDs map[string]bool) string {
	for _, id := range ids {
		if errorIDs[id] {
			return "preview exposure: not read-only loopback"
		}
	}
	return "preview exposure: loopback, read-only"
}
