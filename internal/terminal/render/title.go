package render

import (
	"errors"
	"fmt"
	"regexp"
	"strings"
)

// TitlePlaceholders is title.placeholders.
var TitlePlaceholders = []string{"state_symbol", "state", "project", "session", "window", "window_index", "pane", "directory",
	"directory_path", "repository", "branch", "harness", "agent", "agent_suffix", "task", "message", "elapsed"}

func isPlaceholder(name string) bool {
	for _, p := range TitlePlaceholders {
		if p == name {
			return true
		}
	}
	return false
}

// titleParts splits a validated or unvalidated format into literal and
// placeholder parts.
type titlePart struct {
	literal     string
	placeholder string
}

func parseTitle(format string) ([]titlePart, error) {
	if strings.TrimSpace(format) == "" {
		return nil, errors.New("the title format must not be blank")
	}
	if len(format) > 512 {
		return nil, errors.New("the title format must be at most 512 bytes")
	}
	var parts []titlePart
	var lit strings.Builder
	runes := []rune(format)
	for i := 0; i < len(runes); i++ {
		r := runes[i]
		switch {
		case r == '{':
			j := i + 1
			for j < len(runes) && runes[j] != '}' && runes[j] != '{' {
				j++
			}
			if j >= len(runes) {
				return nil, errors.New("unterminated placeholder")
			}
			if runes[j] == '{' {
				return nil, errors.New("nested opening brace")
			}
			name := string(runes[i+1 : j])
			if !isPlaceholder(name) {
				return nil, fmt.Errorf("unknown placeholder %q; the placeholders are %s", name, strings.Join(TitlePlaceholders, ", "))
			}
			if lit.Len() > 0 {
				parts = append(parts, titlePart{literal: lit.String()})
				lit.Reset()
			}
			parts = append(parts, titlePart{placeholder: name})
			i = j
		case r == '}':
			return nil, errors.New("closing brace without a placeholder")
		case hasControl(string(r)):
			return nil, errors.New("a control character in a literal")
		default:
			lit.WriteRune(r)
		}
	}
	if lit.Len() > 0 {
		parts = append(parts, titlePart{literal: lit.String()})
	}
	return parts, nil
}

func validateTitleFormat(format string) error {
	_, err := parseTitle(format)
	return err
}

var simpleExpr = map[string]string{
	"state_symbol": "#{@aibox_attention_symbol}", "state": "#{@aibox_attention_state}", "project": "#{@aibox_title_project}",
	"session": "#S", "window": "#W", "window_index": "#I", "pane": "#P", "directory_path": "#{pane_current_path}",
	"repository": "#{@aibox_attention_repository}", "branch": "#{@aibox_attention_branch}", "harness": "#{@aibox_attention_harness}",
	"agent": "#{@aibox_attention_agent}", "task": "#{@aibox_attention_task}", "message": "#{@aibox_attention_message}",
	"elapsed":      "#{@aibox_attention_elapsed}",
	"agent_suffix": "#{?#{@aibox_attention_harness}, — #{?#{@aibox_attention_agent},#{@aibox_attention_agent}@,}#{@aibox_attention_harness},}",
}

func placeholderExpr(name, directoryStyle string) string {
	if name == "directory" {
		switch directoryStyle {
		case "full":
			return "#{pane_current_path}"
		case "abbreviated":
			return "#{s|^/home/[^/]*/|~/|:pane_current_path}"
		}
		return "#{b:pane_current_path}"
	}
	return simpleExpr[name]
}

func titleExpression(format, directoryStyle string, maxLength int) string {
	parts, _ := parseTitle(format)
	var out strings.Builder
	esc := strings.NewReplacer("\\", "\\\\", "\"", "\\\"", "#", "##")
	for _, p := range parts {
		if p.placeholder != "" {
			out.WriteString(placeholderExpr(p.placeholder, directoryStyle))
		} else {
			out.WriteString(esc.Replace(p.literal))
		}
	}
	return fmt.Sprintf("#{=%d:%s}", maxLength, out.String())
}

var homePrefix = regexp.MustCompile(`^/home/[^/]*/`)

func titlePreview(format, directoryStyle string, maxLength int, v map[string]string) string {
	parts, _ := parseTitle(format)
	var out strings.Builder
	for _, p := range parts {
		switch p.placeholder {
		case "":
			out.WriteString(p.literal)
		case "directory":
			path := v["directory_path"]
			switch directoryStyle {
			case "full":
				out.WriteString(path)
			case "abbreviated":
				out.WriteString(homePrefix.ReplaceAllString(path, "~/"))
			default:
				if path == "/" {
					out.WriteString("/")
				} else {
					t := strings.TrimRight(path, "/")
					out.WriteString(t[strings.LastIndex(t, "/")+1:])
				}
			}
		case "agent_suffix":
			if h := v["harness"]; h != "" {
				a := v["agent"]
				if a != "" {
					a += "@"
				}
				out.WriteString(" — " + a + h)
			}
		default:
			out.WriteString(v[p.placeholder])
		}
	}
	r := []rune(out.String())
	if len(r) > maxLength {
		r = r[:maxLength]
	}
	return string(r)
}
