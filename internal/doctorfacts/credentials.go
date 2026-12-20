//go:build unix

package doctorfacts

import (
	"encoding/json"
	"errors"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
	"syscall"

	"github.com/projectious-work/aibox/internal/credentialdelivery"
	"github.com/projectious-work/aibox/internal/doctor"
	"github.com/projectious-work/aibox/internal/jsonc"
)

const maxCredentials = 64

// Credentials examines the host sources of the credential mounts of a
// definition by lstat, stat and access(2) only (DR-076): it never opens,
// reads or connects to a source.
func Credentials(definition []byte, home string) []doctor.Credential {
	entries, _, err := credentialdelivery.Classify(definition, func(s string) string { return s })
	if err != nil {
		return nil
	}
	standard, err := jsonc.Standardize(definition)
	if err != nil {
		return nil
	}
	var doc struct {
		Mounts []any `json:"mounts"`
	}
	if json.Unmarshal(standard, &doc) != nil {
		return nil
	}
	var out []doctor.Credential
	for _, e := range entries {
		if e.Class != "sensitive" || e.Kind != "bind_mount" && e.Kind != "agent_socket_mount" {
			continue
		}
		index, ok := mountIndex(e.Input)
		if !ok || index >= len(doc.Mounts) {
			continue
		}
		if len(out) >= maxCredentials {
			break
		}
		source := mountSource(doc.Mounts[index])
		switch e.SourceForm {
		case "absolute_path":
			out = append(out, doctor.Credential{Path: source, State: probe(source)})
		case "home_relative":
			out = append(out, doctor.Credential{Path: source, State: probe(filepath.Join(home, strings.TrimPrefix(source, "~")))})
		default:
			out = append(out, doctor.Credential{Path: source, State: "unknown"})
		}
	}
	return out
}

func mountIndex(pointer string) (int, bool) {
	rest, ok := strings.CutPrefix(pointer, "/mounts/")
	if !ok {
		return 0, false
	}
	n := 0
	for _, c := range rest {
		if c < '0' || c > '9' {
			return 0, false
		}
		n = n*10 + int(c-'0')
	}
	return n, rest != ""
}

func mountSource(m any) string {
	switch x := m.(type) {
	case string:
		for _, kv := range strings.Split(x, ",") {
			if k, v, ok := strings.Cut(kv, "="); ok && (k == "source" || k == "src") {
				return v
			}
		}
	case map[string]any:
		if s, ok := x["source"].(string); ok {
			return s
		}
	}
	return ""
}

func probe(path string) string {
	if path == "" {
		return "unknown"
	}
	if _, err := os.Lstat(path); err != nil {
		if errors.Is(err, fs.ErrNotExist) || errors.Is(err, syscall.ENOTDIR) {
			return "missing"
		}
		return "unknown"
	}
	if _, err := os.Stat(path); err != nil {
		if errors.Is(err, fs.ErrNotExist) || errors.Is(err, syscall.ENOTDIR) {
			return "missing" // a link whose target does not exist
		}
		return "unknown"
	}
	if syscall.Access(path, 4) != nil {
		return "unreadable"
	}
	return "present"
}
