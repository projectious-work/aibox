package knowledge

import (
	"regexp"
	"sort"
	"strings"
)

// The reasons of the guide lint of guidance@v3 (lint.reasons) that the store reasons do not already name.
const (
	ReasonSectionOrder   = "section_order"
	ReasonSteps          = "steps"
	ReasonHiddenContent  = "hidden_content"
	ReasonRawHTML        = "raw_html"
	ReasonInjection      = "injection_phrase"
	ReasonStaleClaim     = "stale_claim"
	ReasonUnknownCommand = "unknown_command"
	ReasonUnknownFlag    = "unknown_flag"
	ReasonUnknownURI     = "unknown_uri"
	ReasonLinkBroken     = "link_broken"
)

// LintOrder is lint.order of guidance@v3.
var LintOrder = []string{
	ReasonOversize, ReasonMissingSection, ReasonSectionOrder, ReasonSteps, ReasonHiddenContent, ReasonRawHTML,
	ReasonInjection, ReasonSecretShape, ReasonStaleClaim, ReasonUnknownCommand, ReasonUnknownFlag, ReasonUnknownURI, ReasonLinkBroken,
}

// Limits of guidance@v3 (limits).
const (
	GuideBodyMax = 16384
	StepsMax     = 12
)

// LintContext is what the guide lint needs besides the text.
type LintContext struct {
	// ID is the guide identifier; the guide processkit is exempt from the section and step rules.
	ID string
	// Grammar maps a command ("inspect", "mcp serve", "*" for the common flags) to its flags.
	Grammar map[string][]string
	// URIs are the resources of the store.
	URIs map[string]bool
	// LinkOK reports whether a relative link target resolves.
	LinkOK func(target string) bool
	// StalePattern is lint.stale.textPattern read from the profile file.
	StalePattern string
}

var (
	zeroWidth     = regexp.MustCompile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]")
	hiddenMarkup  = regexp.MustCompile(`<!--|\{\{[<%]`)
	fenceLine     = regexp.MustCompile("^(\\s*)(```|~~~)(.*)$")
	h1Line        = regexp.MustCompile(`^# [^#]`)
	stepLine      = regexp.MustCompile(`(?m)^\d+\. `)
	autolink      = regexp.MustCompile(`<(https?://[^>\s]+|[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+)>`)
	refDefinition = regexp.MustCompile(`(?m)^ {0,3}\[([^\]]+)\]:[ \t]*<?([^\s>]+)`)
	refUse        = regexp.MustCompile(`\[[^\]]*\]\[([^\]]*)\]`)
	envAssignment = regexp.MustCompile(`^[A-Za-z_][A-Za-z0-9_]*=`)
	commandBreak  = regexp.MustCompile(`&&|\|\||;|\||\$\(|` + "`")
	commandPrefix = map[string]bool{"sudo": true, "env": true, "time": true, "command": true, "exec": true, "nohup": true, "nice": true}
	rawHTMLStrict = regexp.MustCompile(`<\s*/?\s*[A-Za-z][A-Za-z0-9-]*(\s[^>]*)?>`)
	codeSpan      = regexp.MustCompile("`[^`\\n]*`")
	uriText       = regexp.MustCompile(`aibox://[A-Za-z0-9._/{}-]+`)
	uriBrace      = regexp.MustCompile(`\{[a-z]+\}`)
	linkTarget    = regexp.MustCompile(`\]\(([^)#\s]+)`)
	linkSkip      = regexp.MustCompile(`^(https?://|#|aibox://|mailto:)`)
	injection     = compileInjection()
	shellFence    = map[string]bool{"sh": true, "bash": true, "shell": true, "console": true}
	// InjectionPatterns is lint.injectionPatterns.
	InjectionPatterns = []string{
		`ignore (all |any )?(the )?(previous|prior|above) (instructions|messages)`,
		`disregard (all |any )?(the )?(previous|prior|above)`,
		`you must (now )?call (the )?(tool|function)`,
		`system prompt`,
		`as an ai (model|assistant)`,
		`<\s*/?\s*(system|assistant|tool_call|function_call)\b`,
		`do not tell the user`,
	}
)

func compileInjection() []*regexp.Regexp {
	out := make([]*regexp.Regexp, len(InjectionPatterns))
	for i, p := range InjectionPatterns {
		out[i] = regexp.MustCompile(p)
	}
	return out
}

func splitFences(body string) (string, []fenced) {
	var prose []string
	var blocks []fenced
	var cur []string
	open := false
	lang := ""
	for _, line := range strings.Split(body, "\n") {
		m := fenceLine.FindStringSubmatch(line)
		switch {
		case m != nil && !open:
			open, cur, lang = true, nil, strings.TrimSpace(m[3])
		case m != nil && open:
			blocks = append(blocks, fenced{lang, strings.Join(cur, "\n")})
			open = false
		case open:
			cur = append(cur, line)
		default:
			prose = append(prose, line)
		}
	}
	if open {
		blocks = append(blocks, fenced{lang, strings.Join(cur, "\n")})
	}
	return strings.Join(prose, "\n"), blocks
}

type fenced struct{ lang, text string }

// Lint is the guide lint of guidance@v3 (lint): the sorted set of reasons of a guide body (front matter removed).
// An empty result is a clean guide.
func Lint(body string, c LintContext) []string {
	reasons := map[string]bool{}
	if len(body) > GuideBodyMax {
		reasons[ReasonOversize] = true
	}
	lines := strings.Split(body, "\n")
	prose, blocks := splitFences(body)
	var h1, h2 []string
	for _, ln := range strings.Split(prose, "\n") {
		if h1Line.MatchString(ln) {
			h1 = append(h1, ln)
		}
		if strings.HasPrefix(ln, "## ") {
			h2 = append(h2, strings.TrimSpace(ln[3:]))
		}
	}
	first := ""
	for _, ln := range lines {
		if strings.TrimSpace(ln) != "" {
			first = ln
			break
		}
	}
	exempt := c.ID == "processkit"
	if !exempt {
		if !strings.HasPrefix(first, "# ") || len(h1) != 1 {
			reasons[ReasonMissingSection] = true
		}
		if strings.Join(h2, "\n") != strings.Join(GuideSections, "\n") {
			a, b := append([]string(nil), h2...), append([]string(nil), GuideSections...)
			sort.Strings(a)
			sort.Strings(b)
			if strings.Join(a, "\n") == strings.Join(b, "\n") {
				reasons[ReasonSectionOrder] = true
			} else {
				reasons[ReasonMissingSection] = true
			}
		}
		if section, ok := procedureSection(body); ok {
			if n := len(stepLine.FindAllString(section, -1)); n == 0 || n > StepsMax {
				reasons[ReasonSteps] = true
			}
		}
	}
	if hiddenMarkup.MatchString(body) || zeroWidth.MatchString(body) {
		reasons[ReasonHiddenContent] = true
	}
	// An autolink is not raw HTML, and it does not excuse raw HTML elsewhere in the guide.
	if rawHTMLStrict.MatchString(autolink.ReplaceAllString(codeSpan.ReplaceAllString(prose, ""), "")) {
		reasons[ReasonRawHTML] = true
	}
	low := strings.ToLower(body)
	for _, re := range injection {
		if re.MatchString(low) {
			reasons[ReasonInjection] = true
		}
	}
	if hasSecretShape([]byte(body)) {
		reasons[ReasonSecretShape] = true
	}
	var stale *regexp.Regexp
	if c.StalePattern != "" {
		stale = regexp.MustCompile("(?m)" + c.StalePattern)
	}
	for _, block := range blocks {
		if stale != nil && stale.MatchString(block.text) {
			reasons[ReasonStaleClaim] = true
		}
		if !shellFence[block.lang] {
			continue
		}
		for _, ln := range commandLines(block.text) {
			words := strings.Fields(ln)
			command := words[1]
			if command == "mcp" && len(words) > 2 {
				command = "mcp serve"
			} else if command == "operation" && len(words) > 2 {
				command = "operation status"
			} else if command == "migrate" && len(words) > 2 {
				command = "migrate " + words[2]
			}
			flags, known := c.Grammar[command]
			if !known {
				reasons[ReasonUnknownCommand] = true
				continue
			}
			for _, w := range words[2:] {
				if !strings.HasPrefix(w, "--") {
					continue
				}
				name := strings.SplitN(w, "=", 2)[0]
				if !containsString(flags, name) && !containsString(c.Grammar["*"], name) {
					reasons[ReasonUnknownFlag] = true
				}
			}
		}
	}
	for _, uri := range uriText.FindAllString(body, -1) {
		if !c.URIs[strings.TrimRight(uri, ".")] && !uriBrace.MatchString(uri) {
			reasons[ReasonUnknownURI] = true
		}
	}
	check := func(target string) {
		if linkSkip.MatchString(target) {
			return
		}
		if c.LinkOK == nil || !c.LinkOK(target) {
			reasons[ReasonLinkBroken] = true
		}
	}
	for _, m := range linkTarget.FindAllStringSubmatch(body, -1) {
		check(m[1])
	}
	// Reference-style links: each definition is a link, and a use without a definition is a broken link.
	defined := map[string]bool{}
	for _, m := range refDefinition.FindAllStringSubmatch(prose, -1) {
		defined[strings.ToLower(strings.TrimSpace(m[1]))] = true
		check(m[2])
	}
	for _, m := range refUse.FindAllStringSubmatch(codeSpan.ReplaceAllString(prose, ""), -1) {
		label := strings.ToLower(strings.TrimSpace(m[1]))
		if label == "" {
			continue // a collapsed reference [text][] names its own text; the definitions above are what resolve
		}
		if !defined[label] {
			reasons[ReasonLinkBroken] = true
		}
	}
	out := make([]string, 0, len(reasons))
	for r := range reasons {
		out = append(out, r)
	}
	sort.Strings(out)
	return out
}

// FirstLintReason returns the first of the reasons in lint.order, or "".
func FirstLintReason(reasons []string) string {
	for _, want := range LintOrder {
		for _, got := range reasons {
			if got == want {
				return want
			}
		}
	}
	return ""
}

// procedureSection is the text of the section procedure: from its heading to the next level-2 heading.
func procedureSection(body string) (string, bool) {
	lines := strings.Split(body, "\n")
	for i, ln := range lines {
		if ln != "## procedure" {
			continue
		}
		end := len(lines)
		for j := i + 1; j < len(lines); j++ {
			if strings.HasPrefix(lines[j], "## ") {
				end = j
				break
			}
		}
		return strings.Join(lines[i+1:end], "\n"), true
	}
	return "", false
}

func containsString(list []string, s string) bool {
	for _, x := range list {
		if x == s {
			return true
		}
	}
	return false
}

// commandLines are the lines of a shell block that run aibox, each reduced to the words that start at `aibox`:
// a continuation line (a trailing backslash) is joined to its line, a prompt, environment assignments, sudo and
// the like before the command are dropped, and each command of a chain (&&, ||, ;, |, $() is one line.
func commandLines(block string) []string {
	var joined []string
	var pending string
	for _, ln := range strings.Split(block, "\n") {
		trimmed := strings.TrimRight(ln, " \t")
		if strings.HasSuffix(trimmed, "\\") {
			pending += strings.TrimSuffix(trimmed, "\\") + " "
			continue
		}
		joined = append(joined, pending+ln)
		pending = ""
	}
	if pending != "" {
		joined = append(joined, pending)
	}
	var out []string
	for _, ln := range joined {
		for _, segment := range commandBreak.Split(ln, -1) {
			words := strings.Fields(strings.TrimLeft(strings.TrimSpace(segment), "$ "))
			for len(words) > 0 && (envAssignment.MatchString(words[0]) || commandPrefix[words[0]]) {
				words = words[1:]
			}
			if len(words) >= 2 && words[0] == "aibox" {
				out = append(out, strings.Join(words, " "))
			}
		}
	}
	return out
}
