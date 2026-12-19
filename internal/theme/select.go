package theme

import (
	"fmt"
	"sort"
	"strconv"
	"strings"
)

// Defaults of the intent (Q5, Q6).
const (
	DefaultFamily = "gruvbox"
	DefaultPrompt = "default"
)

// Selection is the result of resolving (family, mode, variant).
type Selection struct {
	Family, Mode, EffectiveMode, ModeSource string
	Variant                                 *string
	VariantApplied                          bool
	ID                                      string
}

// ResolveMode resolves the mode: auto follows the recorded COLORFGBG signal (7 and 15 light), else dark (TH-023).
func ResolveMode(mode string, colorfgbg *string) (string, string, error) {
	switch mode {
	case "light", "dark":
		return mode, "configured", nil
	case "auto":
	default:
		return "", "", invalid("mode %q is not auto, light or dark", mode)
	}
	if colorfgbg != nil && *colorfgbg != "" {
		parts := strings.Split(*colorfgbg, ";")
		last := parts[len(parts)-1]
		if n, err := strconv.Atoi(last); err == nil && last != "" && isDigits(last) {
			if n == 7 || n == 15 {
				return "light", "terminal_signal", nil
			}
			return "dark", "terminal_signal", nil
		}
	}
	return "dark", "fallback", nil
}

func isDigits(s string) bool {
	for _, r := range s {
		if r < '0' || r > '9' {
			return false
		}
	}
	return s != ""
}

func sortedModes(f Family) []string {
	var m []string
	for k := range f.Modes {
		m = append(m, k)
	}
	sort.Strings(m)
	return m
}

// ResolveSelection is TH-022 to TH-024.
func ResolveSelection(family, mode string, variant *string, colorfgbg *string) (Selection, error) {
	fam, ok := FamilyByID(family)
	if !ok {
		return Selection{}, invalid("unknown theme family %q", family)
	}
	modes := sortedModes(fam)
	if _, has := fam.Modes[mode]; mode != "auto" && !has {
		return Selection{}, invalid("theme family %q does not support mode %q; available mode: %s", family, mode, strings.Join(modes, ", "))
	}
	eff, source, err := ResolveMode(mode, colorfgbg)
	if err != nil {
		return Selection{}, err
	}
	if _, has := fam.Modes[eff]; !has {
		eff, source = modes[0], "family"
	}
	entry := fam.Modes[eff]
	sel := Selection{Family: family, Mode: mode, EffectiveMode: eff, ModeSource: source, Variant: variant, VariantApplied: true}
	switch {
	case variant == nil:
		sel.ID = entry.Default
	default:
		if id, ok := entry.Variants[*variant]; ok {
			sel.ID = id
			break
		}
		other := false
		avail := map[string]bool{}
		for _, m := range fam.Modes {
			for k := range m.Variants {
				avail[k] = true
				if k == *variant {
					other = true
				}
			}
		}
		if mode == "auto" && other {
			sel.ID, sel.VariantApplied = entry.Default, false
			break
		}
		var names []string
		for k := range avail {
			names = append(names, k)
		}
		sort.Strings(names)
		if len(names) == 0 {
			names = []string{"no named variants"}
		}
		return Selection{}, invalid("theme family %q does not support variant %q with mode %q; available variants: %s", family, *variant, mode, strings.Join(names, ", "))
	}
	return sel, nil
}

// SelectionFromID maps a catalog id to its (family, mode, variant) (TH-026).
func SelectionFromID(id string) (family, mode string, variant *string, err error) {
	v, ok := VariantByID(id)
	if !ok {
		return "", "", nil, invalid("%q is not a theme variant id", id)
	}
	return v.Family, v.Mode, v.Variant, nil
}

var _ = fmt.Sprintf
