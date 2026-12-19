package review

import (
	"encoding/json"
	"fmt"
	"regexp"
	"strings"

	"github.com/projectious-work/aibox/internal/theme"
)

// Selection is the record theme/selection.json of workspace-theme@v1 (selection-record.schema.json); the renderer uses
// only id, family, effectiveMode, emphasis, emphasisOverrides and signals.noColor (RV-070).
type Selection struct {
	ID                string            `json:"id"`
	Family            string            `json:"family"`
	EffectiveMode     string            `json:"effectiveMode"`
	Emphasis          string            `json:"emphasis"`
	EmphasisRaised    bool              `json:"emphasisRaised"`
	EmphasisOverrides map[string]string `json:"emphasisOverrides"`
	NoColor           bool
}

var (
	selIDRe       = regexp.MustCompile(`^[a-z0-9]+(-[a-z0-9]+)*$`)
	selOverrideRe = regexp.MustCompile(`^(bold|italic|dim|underline|strikethrough)( (bold|italic|dim|underline|strikethrough))*$`)
	colorfgbgRe   = regexp.MustCompile(`^[0-9]{1,3}(;[0-9]{1,3}){0,2}$`)
)

func oneOf(v any, allowed ...string) bool {
	s, ok := v.(string)
	if !ok {
		return false
	}
	for _, a := range allowed {
		if a == s {
			return true
		}
	}
	return false
}

// ParseSelection validates the whole record against selection-record.schema.json of workspace-theme@v1 (a hand-written
// check of that closed schema, compared with the schema file by the tests) and returns the members that the renderer
// uses. A record that does not validate is refused with invalid_input (RV-070).
func ParseSelection(data []byte) (Selection, error) {
	bad := func(format string, a ...any) (Selection, error) {
		return Selection{}, NewError("invalid_input", "theme/selection.json is not valid: "+fmt.Sprintf(format, a...))
	}
	var m map[string]any
	dec := json.NewDecoder(strings.NewReader(string(data)))
	if err := dec.Decode(&m); err != nil || m == nil {
		return bad("not a JSON object")
	}
	required := []string{"schemaVersion", "id", "family", "mode", "effectiveMode", "modeSource", "variant", "variantApplied", "from", "prompt",
		"promptFontClass", "emphasis", "emphasisRaised", "emphasisOverrides", "signals"}
	for _, k := range required {
		if _, ok := m[k]; !ok {
			return bad("%s is missing", k)
		}
	}
	for k := range m {
		found := false
		for _, r := range required {
			found = found || r == k
		}
		if !found {
			return bad("%s is not a member", k)
		}
	}
	if m["schemaVersion"] != "aibox.theme-selection/v1" {
		return bad("schemaVersion")
	}
	id, ok := m["id"].(string)
	if !ok || !selIDRe.MatchString(id) {
		return bad("id")
	}
	var families []string
	for _, f := range theme.Families() {
		families = append(families, f.ID)
	}
	if !oneOf(m["family"], families...) {
		return bad("family")
	}
	enums := map[string][]string{
		"mode": {"auto", "light", "dark"}, "effectiveMode": {"light", "dark"}, "modeSource": {"configured", "terminal_signal", "fallback", "family"},
		"from": {"settings", "choice"}, "prompt": {"default", "plain", "minimal", "nerd-font", "pastel", "powerline-pastel", "bracketed", "arrow"},
		"promptFontClass": {"ascii", "unicode", "powerline", "nerd-font"}, "emphasis": {"full", "standard", "minimal", "none"},
	}
	for k, vals := range enums {
		if !oneOf(m[k], vals...) {
			return bad("%s", k)
		}
	}
	if v := m["variant"]; v != nil {
		if _, ok := v.(string); !ok {
			return bad("variant")
		}
	}
	for _, k := range []string{"variantApplied", "emphasisRaised"} {
		if _, ok := m[k].(bool); !ok {
			return bad("%s", k)
		}
	}
	over, ok := m["emphasisOverrides"].(map[string]any)
	if !ok {
		return bad("emphasisOverrides")
	}
	sel := Selection{ID: id, Family: m["family"].(string), EffectiveMode: m["effectiveMode"].(string), Emphasis: m["emphasis"].(string),
		EmphasisRaised: m["emphasisRaised"].(bool), EmphasisOverrides: map[string]string{}}
	for role, v := range over {
		s, ok := v.(string)
		if !ok || !selOverrideRe.MatchString(s) {
			return bad("emphasisOverrides.%s", role)
		}
		sel.EmphasisOverrides[role] = s
	}
	if err := theme.ValidateOverrides(sel.EmphasisOverrides); err != nil {
		return bad("emphasisOverrides role")
	}
	sig, ok := m["signals"].(map[string]any)
	if !ok || len(sig) != 3 {
		return bad("signals")
	}
	switch v := sig["colorfgbg"].(type) {
	case nil:
		if _, present := sig["colorfgbg"]; !present {
			return bad("signals.colorfgbg")
		}
	case string:
		if !colorfgbgRe.MatchString(v) {
			return bad("signals.colorfgbg")
		}
	default:
		return bad("signals.colorfgbg")
	}
	nc, ok := sig["noColor"].(bool)
	if !ok {
		return bad("signals.noColor")
	}
	if v, present := sig["italic"]; !present {
		return bad("signals.italic")
	} else if _, isBool := v.(bool); v != nil && !isBool {
		return bad("signals.italic")
	}
	sel.NoColor = nc
	return sel, nil
}

// RenderInputFor builds the input of the renderer from a selection and the embedded catalog (RV-070, RV-075). themeKnown
// is false where the id is not in the catalog: the input is then neutral and doctor reports theme_unknown.
func RenderInputFor(sel *Selection, delta bool) (in RenderInput, themeKnown bool) {
	in = RenderInput{Delta: delta}
	if sel == nil {
		return in, true
	}
	in.NoColor = sel.NoColor
	v, ok := theme.VariantByID(sel.ID)
	if !ok {
		return in, false
	}
	bold := func(role string) any {
		for _, a := range strings.Fields(theme.RoleAttrs(sel.Emphasis, role, sel.EmphasisOverrides)) {
			if a == "bold" {
				return true
			}
		}
		return false
	}
	in.Theme = &Theme{
		ID: sel.ID, Family: sel.Family, EffectiveMode: sel.EffectiveMode,
		Colors: map[string]string{
			"fg": v.Palette["fg"], "muted": v.Palette["muted"], "cyan": v.Palette["cyan"], "red": v.Palette["red"], "green": v.Palette["green"], "yellow": v.Palette["yellow"],
			"accent_text": v.Chrome["accent_text"], "selection_bg": v.Chrome["selection_bg"], "diff_add_bg": v.Chrome["diff_add_bg"], "diff_del_bg": v.Chrome["diff_del_bg"],
			"diff_change_bg": v.Chrome["diff_change_bg"], "border_active": v.Chrome["border_active"], "border_inactive": v.Chrome["border_inactive"],
		},
		Bold: map[string]any{"active_foreground": bold("active_foreground"), "status_warning": bold("status_warning"), "diff_header": bold("diff_header"), "diff_emphasis": bold("diff_emphasis")},
	}
	return in, true
}
