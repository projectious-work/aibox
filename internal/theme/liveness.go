package theme

import (
	"regexp"
	"strconv"
	"strings"
)

// Surfaces of liveness.surfaces.
var Surfaces = []string{"tmux", "starship", "shell", "yazi", "lnav"}

// CompatibleMajor is delivery.feature.theme.compatibleMajor of terminal-workspace@v3.
const CompatibleMajor = 1

// LiveState is the input of Liveness.
type LiveState struct {
	FeatureSelected bool
	MarkerState     string // absent, compatible or incompatible
	TmuxServer      bool
	NativeOverrides []string
}

// Liveness is the golden of fixtures/liveness/cases.json.
type Liveness struct {
	RebuildRequired        bool                         `json:"rebuildRequired"`
	SessionRestartRequired bool                         `json:"sessionRestartRequired"`
	Renders                bool                         `json:"renders"`
	StatusAvailable        bool                         `json:"statusAvailable"`
	Surfaces               map[string]map[string]string `json:"surfaces"`
}

func surfaceMap(f func(string) string) map[string]map[string]string {
	m := map[string]map[string]string{}
	for _, s := range Surfaces {
		m[s] = map[string]string{"state": f(s)}
	}
	return m
}

func contains(l []string, s string) bool {
	for _, x := range l {
		if x == s {
			return true
		}
	}
	return false
}

// ComputeLiveness is TH-065 and TH-070.
func ComputeLiveness(st LiveState) Liveness {
	if st.MarkerState == "" {
		st.MarkerState = "absent"
	}
	if st.FeatureSelected && st.MarkerState != "compatible" {
		l := Liveness{RebuildRequired: true, StatusAvailable: st.MarkerState == "incompatible"}
		if st.MarkerState == "incompatible" {
			l.Surfaces = surfaceMap(func(string) string { return "rebuild" })
		}
		return l
	}
	if !st.FeatureSelected {
		l := Liveness{StatusAvailable: st.MarkerState == "compatible"}
		if l.StatusAvailable {
			l.Surfaces = surfaceMap(func(string) string { return "unavailable" })
		}
		return l
	}
	return Liveness{Renders: true, StatusAvailable: true, Surfaces: surfaceMap(func(s string) string {
		switch s {
		case "tmux":
			if st.TmuxServer {
				return "live"
			}
			return "next_session"
		case "starship":
			if contains(st.NativeOverrides, "starship") {
				return "native_override"
			}
			return "next_prompt"
		case "shell":
			return "next_prompt"
		case "yazi":
			if contains(st.NativeOverrides, "yazi") {
				return "native_override"
			}
			return "next_start"
		}
		return "next_start"
	})}
}

var featureTag = regexp.MustCompile(`^[0-9]+(\.[0-9]+)*$`)
var digestSuffix = regexp.MustCompile(`@sha256:[0-9a-f]+$`)

// FeatureSelects is the matching rule of TW-281: does a key of the `features` object select workspace/<name>? It
// returns the numeric major of a numeric tag (-1 where there is none or it is not numeric).
func FeatureSelects(key, name string) (bool, int) {
	k := strings.TrimSuffix(key, "/")
	k = digestSuffix.ReplaceAllString(k, "")
	i := strings.LastIndex(k, "/")
	head, last := "", k
	if i >= 0 {
		head, last = k[:i], k[i+1:]
	}
	tag := ""
	if j := strings.Index(last, ":"); j >= 0 {
		last, tag = last[:j], last[j+1:]
	}
	last = strings.TrimSuffix(last, ".tgz")
	path := last
	if head != "" {
		path = head + "/" + last
	}
	want := "workspace/" + name
	if path != want && !strings.HasSuffix(path, "/"+want) {
		return false, -1
	}
	if tag != "" && featureTag.MatchString(tag) {
		n, _ := strconv.Atoi(strings.Split(tag, ".")[0])
		return true, n
	}
	return true, -1
}

// Native paths of overrides.consumers.
type nativeSpec struct{ path, kind, rule string }

var nativePaths = map[string]nativeSpec{
	"tmux":     {"tmux/user.conf", "file", "layered"},
	"starship": {"starship.toml", "file", "replaces"},
	"yazi":     {"yazi", "directory", "replaces"},
	"lnav":     {"lnav/config.json", "file", "layered"},
}

// NativePath returns the path relative to $XDG_CONFIG_HOME and the expected kind of a consumer's native override.
func NativePath(consumer string) (path, kind string) {
	n, ok := nativePaths[consumer]
	if !ok {
		return "", ""
	}
	return n.path, n.kind
}

// OverrideState is one row of the overrides golden.
type OverrideState struct {
	Source  string  `json:"source"`
	Rule    *string `json:"rule"`
	Path    *string `json:"path"`
	Symlink bool    `json:"symlink"`
	Reason  string  `json:"reason,omitempty"`
}

// ComputeOverrides is TH-080: existing maps a relative path to file, directory, symlink-file, symlink-directory, symlink-broken or other.
func ComputeOverrides(existing map[string]string) map[string]OverrideState {
	out := map[string]OverrideState{}
	sp := func(s string) *string { return &s }
	for c, n := range nativePaths {
		have, ok := existing[n.path]
		switch {
		case !ok:
			out[c] = OverrideState{Source: "generated", Path: sp(n.path)}
		case have == n.kind || have == "symlink-"+n.kind:
			out[c] = OverrideState{Source: "native", Rule: sp(n.rule), Path: sp(n.path), Symlink: strings.HasPrefix(have, "symlink-")}
		default:
			out[c] = OverrideState{Source: "ignored", Path: sp(n.path), Symlink: strings.HasPrefix(have, "symlink-"), Reason: "not_a_regular_" + n.kind}
		}
	}
	out["shell"] = OverrideState{Source: "generated"}
	return out
}

// Choice is the content of the choice file (schemas/theme-choice.schema.json).
type Choice struct {
	SchemaVersion string  `json:"schemaVersion"`
	Family        string  `json:"family"`
	Mode          string  `json:"mode"`
	Variant       *string `json:"variant"`
}

// ChoiceTheme is `choose --theme ID` (TH-091).
func ChoiceTheme(id string) (Choice, error) {
	f, m, v, err := SelectionFromID(id)
	if err != nil {
		return Choice{}, err
	}
	return Choice{SchemaVersion: "aibox.theme-choice/v1", Family: f, Mode: m, Variant: v}, nil
}

// ChoiceToggle is `choose --toggle-mode`: it flips the effective mode, keeps the family and drops the variant.
func ChoiceToggle(cur *Choice) (Choice, error) {
	c := Choice{Family: DefaultFamily, Mode: "dark"}
	if cur != nil {
		c = *cur
	}
	eff := "dark"
	if c.Mode == "light" || c.Mode == "dark" {
		eff = c.Mode
	}
	next := "light"
	if eff == "light" {
		next = "dark"
	}
	fam, ok := FamilyByID(c.Family)
	if !ok {
		return Choice{}, invalid("unknown theme family %q", c.Family)
	}
	if _, has := fam.Modes[next]; !has {
		return Choice{}, invalid("theme family %q has no %s variant", c.Family, next)
	}
	return Choice{SchemaVersion: "aibox.theme-choice/v1", Family: c.Family, Mode: next}, nil
}

// ValidChoice reports whether a decoded choice file is valid (mode not auto; the family and variant exist).
func ValidChoice(c Choice) bool {
	if c.SchemaVersion != "aibox.theme-choice/v1" || (c.Mode != "light" && c.Mode != "dark") {
		return false
	}
	_, err := ResolveSelection(c.Family, c.Mode, c.Variant, nil)
	return err == nil
}

// ChoiceID returns the catalog id of a valid choice.
func ChoiceID(c Choice) (string, error) {
	s, err := ResolveSelection(c.Family, c.Mode, c.Variant, nil)
	return s.ID, err
}
