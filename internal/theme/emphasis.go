package theme

import "strings"

// Levels in the order of emphasisMin.
var levels = []string{"none", "minimal", "standard", "full"}

// Attributes are the five decoration attributes; Roles the 35 decoration roles.
var (
	Attributes = []string{"bold", "italic", "dim", "underline", "strikethrough"}
	Roles      = []string{"code_keyword", "code_type", "code_function", "code_string", "code_number", "code_operator", "code_comment",
		"code_decorator", "code_invalid", "code_deprecated", "diff_add", "diff_delete", "diff_change", "diff_emphasis",
		"diff_header", "diff_hunk", "status_error", "status_warning", "status_success", "status_info", "status_ok",
		"status_disabled", "active_foreground", "pane_active_foreground", "inactive_foreground",
		"pane_inactive_foreground", "border_active", "border_inactive", "search_match", "search_current", "git_modified",
		"git_staged", "git_untracked", "git_ignored", "git_conflicted"}
	boldRoles = set("code_keyword", "code_type", "code_invalid", "diff_emphasis", "diff_header", "status_error", "status_warning",
		"active_foreground", "pane_active_foreground", "search_current", "git_modified", "git_staged", "git_conflicted")
	dimRoles = set("diff_hunk", "status_disabled", "inactive_foreground", "pane_inactive_foreground", "git_ignored")
)

func set(v ...string) map[string]bool {
	m := map[string]bool{}
	for _, s := range v {
		m[s] = true
	}
	return m
}

func levelIndex(l string) int {
	for i, s := range levels {
		if s == l {
			return i
		}
	}
	return -1
}

// ValidEmphasis reports whether v is one of the requested values.
func ValidEmphasis(v string) bool {
	switch v {
	case "auto", "full", "standard", "minimal", "none":
		return true
	}
	return false
}

// ResolveEmphasis is TH-040 and TH-043; italic nil means unknown.
func ResolveEmphasis(requested, minimum string, noColor bool, italic *bool) (string, bool, error) {
	if !ValidEmphasis(requested) {
		return "", false, invalid("emphasis %q is not auto, full, standard, minimal or none", requested)
	}
	if requested == "auto" {
		level := "minimal"
		if noColor || italic == nil || *italic {
			level = "standard"
		}
		if levelIndex(level) < levelIndex(minimum) {
			return minimum, true, nil
		}
		return level, false, nil
	}
	if levelIndex(requested) < levelIndex(minimum) {
		return "", false, invalid("emphasis %q is below the minimum %q of this theme", requested, minimum)
	}
	return requested, false, nil
}

func fallbackAttrs(level, role string) string {
	if level == "none" {
		return ""
	}
	if level == "full" && (role == "code_invalid" || role == "search_current" || role == "git_conflicted") {
		return "bold underline"
	}
	if level == "full" && role == "code_deprecated" {
		return "strikethrough dim"
	}
	if (level == "standard" || level == "minimal") && role == "code_deprecated" {
		return "dim"
	}
	if (level == "full" || level == "standard") && (role == "code_comment" || role == "code_decorator" || role == "git_untracked") {
		return "italic"
	}
	if level == "minimal" && (role == "code_comment" || role == "code_decorator") {
		return "dim"
	}
	if boldRoles[role] {
		return "bold"
	}
	if dimRoles[role] {
		return "dim"
	}
	return ""
}

// Clamp limits attributes to the level (TH-041).
func Clamp(level, attrs string) string {
	if level == "none" {
		return ""
	}
	var out []string
	for _, a := range strings.Fields(attrs) {
		d := ""
		switch level {
		case "full":
			d = a
		case "standard":
			switch a {
			case "underline":
				d = "bold"
			case "strikethrough":
				d = "dim"
			case "bold", "italic", "dim":
				d = a
			}
		default:
			switch a {
			case "italic", "strikethrough":
				d = "dim"
			case "underline":
				d = "bold"
			case "bold", "dim":
				d = a
			}
		}
		if d == "" {
			continue
		}
		dup := false
		for _, o := range out {
			if o == d {
				dup = true
			}
		}
		if !dup {
			out = append(out, d)
		}
	}
	return strings.Join(out, " ")
}

// RoleAttrs is the clamped attribute string of a decoration role.
func RoleAttrs(level, role string, overrides map[string]string) string {
	requested, ok := overrides[role]
	if !ok {
		requested = fallbackAttrs(level, role)
	}
	return Clamp(level, requested)
}

// ValidateOverrides is TH-042.
func ValidateOverrides(overrides map[string]string) error {
	for role, value := range overrides {
		known := false
		for _, r := range Roles {
			known = known || r == role
		}
		if !known {
			return invalid("unknown emphasis_overrides role %q", role)
		}
		for _, a := range strings.Fields(value) {
			ok := false
			for _, x := range Attributes {
				ok = ok || x == a
			}
			if !ok {
				return invalid("unknown decoration %q for emphasis_overrides.%s", a, role)
			}
		}
	}
	return nil
}
