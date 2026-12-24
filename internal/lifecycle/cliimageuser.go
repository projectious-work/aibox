package lifecycle

import (
	"regexp"
	"strconv"
	"strings"
	"unicode"
	"unicode/utf8"
)

// The reading of a Dockerfile by the pinned CLI 0.89.0 (its functions EG, DQ,
// uG, QG and Lj). The CLI matches single lines and knows no heredoc and no
// line continuation, and the user that it finds, not the one that Docker
// would, is what it writes unquoted into the Compose file of its build. So
// LC-390 takes a user only where both readings give it. The recorded answers
// of the CLI in testdata hold this port to the original.

// jsSpace is what \s of the CLI's patterns can meet in a Dockerfile that
// unreadable lets through; the byte order mark only as its first character.
const jsSpace = `\t\n\r \x{feff}`

// unreadable is the character rule of writtenValues.imageUser.cliReading, ahead
// of both readings: "" for a Dockerfile that holds no character that the two,
// or their patterns, could take differently, else what and in which line.
func unreadable(data []byte) string {
	line := 1
	for at := 0; at < len(data); {
		c, size := utf8.DecodeRune(data[at:])
		what := ""
		switch {
		case c == utf8.RuneError && size == 1:
			what = "bytes that are not UTF-8"
		case c == '\n':
			line++
		case c == '\t' || c == ' ':
		case c == '\r' && at+1 < len(data) && data[at+1] == '\n':
		case unicode.IsControl(c):
			what = "a control character"
		case unicode.In(c, unicode.Zs, unicode.Zl, unicode.Zp):
			what = "a space or separator other than U+0020"
		case c == '\ufeff' && at > 0, c == '\u017f', c == '\u212a':
			what = "the character " + strconv.QuoteRuneToASCII(c)
		}
		if what != "" {
			return atLine("the Dockerfile holds "+what, line)
		}
		at += size
	}
	return ""
}

func atLine(why string, line int) string {
	if line == 0 {
		return why
	}
	return why + " (line " + strconv.Itoa(line) + ")"
}

// prototypeNames are the members of Object.prototype, which the CLI's tables
// of labels and variables hold without the Dockerfile naming them.
var prototypeNames = map[string]bool{
	"constructor": true, "hasOwnProperty": true, "isPrototypeOf": true, "propertyIsEnumerable": true,
	"toLocaleString": true, "toString": true, "valueOf": true, "__proto__": true, "__defineGetter__": true,
	"__defineSetter__": true, "__lookupGetter__": true, "__lookupSetter__": true,
}

func cliPattern(pattern string) *regexp.Regexp {
	// spelled out, as (?i) would also fold characters that the CLI does not
	return regexp.MustCompile(strings.NewReplacer(
		`\s`, `[`+jsSpace+`]`, `\S`, `[^`+jsSpace+`]`,
		"FROM", "[Ff][Rr][Oo][Mm]", "AS", "[Aa][Ss]", "ARG", "[Aa][Rr][Gg]", "ENV", "[Ee][Nn][Vv]", "USER", "[Uu][Ss][Ee][Rr]",
		"PLATFORM", "[Pp][Ll][Aa][Tt][Ff][Oo][Rr][Mm]",
	).Replace(pattern))
}

var (
	cliStage    = cliPattern(`(?m)^[\t ]*FROM`)
	cliFromLine = cliPattern(`(?m)^\s*FROM.*`)
	cliFrom     = cliPattern(`FROM\s+(?:--PLATFORM=\S+\s+)?("?[^` + jsSpace + `]+"?)(?:\s+AS\s+(\S+))?`)
	cliFromHead = cliPattern(`(?m)^\s*FROM\s+(?:--PLATFORM=\S+\s+)?("?[^` + jsSpace + `]+"?)(?:\s+AS\s+(\S+))?`)
	cliWord     = cliPattern(`(?m)^\s*(ARG|ENV|USER)\s+([^` + jsSpace + `=]+)(?:[ =]+(?:"(\S+)"|(\S+)))?`)
	cliComment  = cliPattern(`^\s*#\s*(\S+)\s*=\s*(.+)`)
	cliVariable = regexp.MustCompile(`\$\{?([a-zA-Z0-9_]+)(:([-+])([^\}]+))?\}?`)
	cliPlatform = regexp.MustCompile(`^(BUILD|TARGET)(PLATFORM|OS|ARCH|VARIANT)$`)
)

const (
	whyDiffers   = "the Dev Container CLI, which reads the Dockerfile line by line without heredocs and line continuations, reads another USER or last FROM than Docker does"
	cliStepBound = 10000
)

type cliInstruction struct {
	word, name, value string
	valued            bool
	line              int
}

type cliStageOf struct {
	from         string // the image of the FROM; "" in the preamble
	preamble     bool
	line         int // of the FROM
	instructions []cliInstruction
}

type cliReading struct {
	preamble *cliStageOf
	stages   []*cliStageOf
	labels   map[string]*cliStageOf

	arg func(name string) (value string, given bool, why string)
	// baseImage is the image that the chain of the build target ends at; its
	// configuration is read only where the answer depends on it
	baseImage string
	config    func(reference string) (imageConfig, error)
	why       string // the first thing that cannot be told
	err       error  // of config
	steps     int
	// at is the line of the expression that is expanded; userLine and
	// fromLine are those of the USER and of the last FROM that decide
	at, userLine, fromLine int
}

func (r *cliReading) image() imageConfig {
	if r.baseImage == "" || r.config == nil {
		return imageConfig{}
	}
	found, err := r.config(r.baseImage)
	if err != nil && r.err == nil {
		r.err = err
	}
	return found
}

// problem is what keeps the reading from having an answer.
func (r *cliReading) problem() error {
	switch {
	case r.err != nil:
		return r.err
	case r.why != "":
		return undetermined(r.why)
	}
	return nil
}

func (r *cliReading) fail(why string) string {
	if r.why == "" {
		r.why = atLine(why, r.at)
	}
	return ""
}

func cliInstructions(text string, line int) (out []cliInstruction) {
	for _, m := range cliWord.FindAllStringSubmatchIndex(text, -1) {
		group := func(n int) string {
			if m[2*n] < 0 {
				return ""
			}
			return text[m[2*n]:m[2*n+1]]
		}
		value := group(3) + group(4)
		out = append(out, cliInstruction{word: strings.ToUpper(group(1)), name: group(2), value: value,
			valued: value != "", line: line + strings.Count(text[:m[2]], "\n")})
	}
	return out
}

func cliText(data []byte) string { return strings.ReplaceAll(string(data), "\r\n", "\n") }

// parseCLI is EG; syntax is the frontend that the CLI copies into the file
// that it generates.
func parseCLI(data []byte) (r *cliReading, syntax string) {
	text := cliText(data)
	starts := cliStage.FindAllStringIndex(text, -1)
	preamble := text
	r = &cliReading{labels: map[string]*cliStageOf{}}
	line, counted := 1, 0
	for i, start := range starts {
		if i == 0 {
			preamble = text[:start[0]]
		}
		end := len(text)
		if i+1 < len(starts) {
			end = starts[i+1][0]
		}
		chunk := text[start[0]:end]
		line, counted = line+strings.Count(text[counted:start[0]], "\n"), start[0]
		stage := &cliStageOf{from: "unknown", line: line, instructions: cliInstructions(chunk, line)}
		if m := cliFromHead.FindStringSubmatch(chunk); m != nil {
			stage.from = unquoted(m[1])
			if m[2] != "" {
				r.labels[m[2]] = stage
				if prototypeNames[m[2]] {
					r.at = line
					r.fail("a stage label is a name that the CLI knows on its own")
				}
			}
		}
		r.stages = append(r.stages, stage)
	}
	r.preamble = &cliStageOf{preamble: true, instructions: cliInstructions(preamble, 1)}
	for _, line := range strings.Split(preamble, "\n") {
		m := cliComment.FindStringSubmatch(line)
		if m == nil {
			break
		}
		if m[1] == "syntax" && syntax == "" {
			syntax = m[2]
		}
	}
	return r, syntax
}

// stage is the stage of a label, nil where the name is none.
func (r *cliReading) stage(name string) *cliStageOf {
	if prototypeNames[name] {
		r.fail("a FROM names an image that the CLI takes for a stage of its own")
		return nil
	}
	return r.labels[name]
}

// from is the FROM of a stage, expanded with the preamble.
func (r *cliReading) from(stage *cliStageOf) string {
	r.at = stage.line
	return r.expand(stage.from, r.preamble, len(r.preamble.instructions))
}

// unquoted takes one quote from each end.
func unquoted(s string) string {
	if s != "" && (s[0] == '"' || s[0] == '\'') {
		s = s[1:]
	}
	if s != "" && (s[len(s)-1] == '"' || s[len(s)-1] == '\'') {
		s = s[:len(s)-1]
	}
	return s
}

// expand is Cg: the variables of text as seen before instruction at of stage.
func (r *cliReading) expand(text string, stage *cliStageOf, at int) string {
	return cliVariable.ReplaceAllStringFunc(text, func(found string) string {
		m := cliVariable.FindStringSubmatch(found)
		value := r.lookup(m[1], stage, at)
		switch {
		case m[2] == "":
			return value
		case m[3] == "-" && value == "":
			return unquoted(m[4])
		case m[3] == "+" && value != "":
			return unquoted(m[4])
		}
		return unquoted(value)
	})
}

// lookup is Lj.
func (r *cliReading) lookup(name string, stage *cliStageOf, at int) string {
	seen := map[*cliStageOf]bool{}
	arguments, expression := true, r.at
	if prototypeNames[name] {
		return r.fail("it uses a name that the CLI knows on its own")
	}
	for !seen[stage] {
		if r.steps++; r.steps > cliStepBound {
			return r.fail(whyExpression)
		}
		seen[stage] = true
		for i := at - 1; i >= 0; i-- {
			one := stage.instructions[i]
			if one.name != name {
				continue
			}
			r.at = one.line
			if one.word == "USER" {
				r.at = expression
				return r.fail("it uses a name that a USER line has, which the CLI takes for a definition")
			}
			if one.word == "ENV" {
				if !one.valued {
					return r.fail(whyExpression)
				}
				return r.expand(one.value, stage, i)
			}
			if !arguments {
				continue
			}
			value, given, why := r.arg(name)
			if why != "" {
				return r.fail(why)
			}
			if !given {
				value, given = one.value, one.valued
			}
			if given {
				return r.expand(value, stage, i)
			}
		}
		r.at = expression
		if stage.preamble {
			value, found := "", false
			for _, entry := range r.image().env {
				if key, text, has := strings.Cut(entry, "="); has && key == name {
					value, found = text, true
				}
			}
			if !found && cliPlatform.MatchString(name) {
				return r.fail(whyUnknownName)
			}
			return value
		}
		next := r.stage(r.from(stage))
		if next == nil {
			next = r.preamble
		}
		stage, at, arguments = next, len(next.instructions), next == r.preamble
	}
	return ""
}

func (r *cliReading) start(target string) *cliStageOf {
	if target != "" {
		return r.labels[target]
	}
	if len(r.stages) > 0 {
		return r.stages[len(r.stages)-1]
	}
	return nil
}

// base is uG: the image that the chain of the start stage ends at, "" where it
// ends at no stage. It reads no environment of an image.
func (r *cliReading) base(target string) string {
	for stage, seen := r.start(target), map[*cliStageOf]bool{}; stage != nil && !seen[stage]; {
		seen[stage] = true
		name, line := r.from(stage), stage.line
		if stage = r.stage(name); stage == nil {
			r.fromLine = line
			return name
		}
	}
	return ""
}

// user is QG: the user that the CLI writes for the build target, "" for the
// last stage.
func (r *cliReading) user(target string, config func(reference string) (imageConfig, error)) (string, error) {
	start, base := r.start(target), r.base(target)
	r.baseImage, r.config = base, config
	user := ""
search:
	for stage, seen := start, map[*cliStageOf]bool{}; stage != nil && !seen[stage]; {
		seen[stage] = true
		for i := len(stage.instructions) - 1; i >= 0; i-- {
			if stage.instructions[i].word == "USER" {
				r.at, r.userLine = stage.instructions[i].line, stage.instructions[i].line
				user = r.expand(stage.instructions[i].name, stage, i)
				break search
			}
		}
		stage = r.stage(r.from(stage))
	}
	if user == "" && r.problem() == nil {
		user = r.image().user
	}
	if user == "" {
		user = "root"
	}
	return user, r.problem()
}

// lastFrom is DQ: the image, the stage name and the line number of the line
// that the CLI takes for the last FROM where the service names no build
// target.
func lastFrom(data []byte) (image, label string, line int, ok bool) {
	text := cliText(data)
	lines := cliFromLine.FindAllStringIndex(text, -1)
	if len(lines) == 0 {
		return "", "", 0, false
	}
	last := lines[len(lines)-1]
	// the match may begin with empty lines; .* ends it in the line of FROM
	line = 1 + strings.Count(text[:last[1]], "\n")
	m := cliFrom.FindStringSubmatch(text[last[0]:last[1]])
	if m == nil {
		return "", "", line, false
	}
	return unquoted(m[1]), m[2], line, true
}
