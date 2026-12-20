package sidebar

import (
	"bytes"
	"encoding/json"
	"strconv"

	"github.com/projectious-work/aibox/internal/jsonc"
)

// Settings are the effective settings of customizations.aibox.workspace.sidebar (SB-060 to SB-063).
type Settings struct {
	Enabled      bool `json:"enabled"`
	Width        int  `json:"width"`
	ShowUnknown  bool `json:"showUnknown"`
	WidthClamped bool `json:"widthClamped"`
}

// DefaultSettings are settings.defaults.
func DefaultSettings() Settings {
	return Settings{Enabled: false, Width: DefaultWidth, ShowUnknown: true}
}

// SettingsResult is the golden form of ResolveSettings.
type SettingsResult struct {
	OK       bool      `json:"ok"`
	Settings *Settings `json:"settings"`
	Error    *string   `json:"error"`
}

// MaxDefinitionBytes is the size limit of a definition (settings.parser).
const MaxDefinitionBytes = 1048576

// ParseDefinition parses a definition as JSONC (comments and trailing commas allowed). ok is false where the file does
// not parse, is larger than 1 MiB or is not an object.
func ParseDefinition(raw []byte) (map[string]any, bool) {
	if len(raw) > MaxDefinitionBytes {
		return nil, false
	}
	std, err := jsonc.Standardize(raw) // the depth is checked first: a deep document is refused, not a crash
	if err != nil {
		return nil, false
	}
	dec := json.NewDecoder(bytes.NewReader(std))
	dec.UseNumber()
	var v any
	if dec.Decode(&v) != nil {
		return nil, false
	}
	m, ok := v.(map[string]any)
	return m, ok
}

func invalid() SettingsResult {
	e := "definition_invalid"
	return SettingsResult{Error: &e}
}

// ResolveSettings resolves the section of a decoded definition (nil where there is no definition).
func ResolveSettings(def map[string]any) SettingsResult {
	out := DefaultSettings()
	var sb any
	if c, ok := def["customizations"].(map[string]any); ok {
		if a, ok := c["aibox"].(map[string]any); ok {
			if w, ok := a["workspace"].(map[string]any); ok {
				sb = w["sidebar"]
			}
		}
	}
	if sb == nil {
		return SettingsResult{OK: true, Settings: &out}
	}
	obj, ok := sb.(map[string]any)
	if !ok {
		return invalid()
	}
	for k, v := range obj {
		switch k {
		case "width":
			n, ok := v.(json.Number)
			if !ok || !intRe.MatchString(n.String()) {
				return invalid()
			}
			w, err := parseInt(n.String())
			if err != nil || w < MinWidth {
				return invalid()
			}
			out.Width = w
		case "enabled", "showUnknown":
			b, ok := v.(bool)
			if !ok {
				return invalid()
			}
			if k == "enabled" {
				out.Enabled = b
			} else {
				out.ShowUnknown = b
			}
		default:
			return invalid()
		}
	}
	if out.Width > MaxWidth {
		out.Width, out.WidthClamped = MaxWidth, true
	}
	return SettingsResult{OK: true, Settings: &out}
}

func parseInt(s string) (int, error) { return strconv.Atoi(s) }
