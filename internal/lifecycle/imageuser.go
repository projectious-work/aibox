package lifecycle

import (
	"errors"
	"fmt"
	"regexp"
	"slices"
	"strings"

	"github.com/projectious-work/aibox/internal/contract"
)

// The user that the pinned CLI writes unquoted into the build file that it
// generates for a Compose definition with a Feature, as
// writtenValues.imageUser determines it (LC-390).

// primaryService is what the Compose files say about the image of the primary
// service, merged in the order in which Compose applies them.
type primaryService struct {
	image      *string
	build      bool
	context    string // absolute
	dockerfile string
	inline     bool
	target     *string
	user       *string
	args       map[string]*string // nil value: an argument without one
	contexts   map[string]bool    // names of additional contexts, lower case
	file       []byte             // the Dockerfile
}

// declare adds one declaration of the primary service; dir is the folder
// against which its paths are resolved.
func (p *primaryService) declare(svc *cnode, dir, home string) {
	if image := svc.get("image"); image != nil && !image.null {
		p.image = &image.text
	}
	if user := svc.get("user"); user != nil && !user.null {
		p.user = &user.text
	}
	build := svc.get("build")
	if build == nil || build.null {
		return
	}
	at := func(path string) string {
		path = unescape(path)
		if path == "~" || strings.HasPrefix(path, "~/") {
			return home + path[1:]
		}
		return resolveAgainst(dir, path)
	}
	if !p.build {
		p.build, p.context, p.dockerfile = true, dir, "Dockerfile"
	}
	if build.isScalar() {
		p.context = at(build.text)
		return
	}
	if node := build.get("context"); node != nil {
		p.context = at(node.text)
	}
	if node := build.get("dockerfile"); node != nil {
		p.dockerfile = unescape(node.text)
	}
	if build.get("dockerfile_inline") != nil {
		p.inline = true
	}
	if node := build.get("target"); node != nil && !node.null {
		p.target = &node.text
	}
	set := func(name string, value *string) {
		if p.args == nil {
			p.args = map[string]*string{}
		}
		p.args[name] = value
	}
	if args := build.get("args"); args != nil {
		for i, name := range args.keys {
			value := args.vals[i]
			if value.null {
				set(name, nil)
			} else {
				set(name, &value.text)
			}
		}
		for _, entry := range args.items {
			if name, value, ok := strings.Cut(entry.text, "="); ok {
				set(name, &value)
			} else {
				set(name, nil)
			}
		}
	}
	if node := build.get("additional_contexts"); node != nil {
		if p.contexts == nil {
			p.contexts = map[string]bool{}
		}
		for _, name := range node.keys {
			p.contexts[strings.ToLower(name)] = true
		}
		for _, entry := range node.items {
			name, _, _ := strings.Cut(entry.text, "=")
			p.contexts[strings.ToLower(name)] = true
		}
	}
}

// composeValues are the values of composeVariables: those of environment.child
// and of the two .env files.
type composeValues struct {
	env   map[string]string
	files []dotEnv
}

// dotEnv is one .env file: the values of the lines that count, the names of
// the lines that do not, and whether a quote was left open, after which no
// line can be told from a part of a value.
type dotEnv struct {
	values map[string]string
	other  map[string]bool
	broken bool
}

var (
	envLine    = regexp.MustCompile(`^[ \t]*(?:export[ \t]+)?([A-Za-z_][A-Za-z0-9_.-]*)[ \t]*[=:](.*)$`)
	envCounted = regexp.MustCompile(`^(?:"([A-Za-z0-9._/:@+-]*)"|'([A-Za-z0-9._/:@+-]*)'|([A-Za-z0-9._/:@+-]*))$`)
	envPlain   = regexp.MustCompile(`^[A-Za-z_][A-Za-z0-9_.-]*=`)
)

func parseDotEnv(data []byte) dotEnv {
	file := dotEnv{values: map[string]string{}, other: map[string]bool{}}
	for _, line := range strings.Split(string(data), "\n") {
		line = strings.TrimSuffix(line, "\r")
		if trimmed := strings.TrimSpace(line); trimmed == "" || strings.HasPrefix(trimmed, "#") {
			continue
		}
		match := envLine.FindStringSubmatch(line)
		if match == nil {
			file.broken = true
			continue
		}
		name, rest := match[1], match[2]
		if quoted := strings.TrimLeft(rest, " \t"); quoted != "" && (quoted[0] == '"' || quoted[0] == '\'') {
			if strings.IndexByte(quoted[1:], quoted[0]) < 0 {
				file.broken = true
			}
		}
		value := envCounted.FindStringSubmatch(rest)
		if value == nil || !envPlain.MatchString(line) {
			file.other[name] = true
			delete(file.values, name)
			continue
		}
		file.values[name] = value[1] + value[2] + value[3]
		delete(file.other, name)
	}
	return file
}

// The reasons for which writtenValues.imageUser.undetermined holds a value as
// not determined. They name no name and no value.
const (
	whyExpression  = "it holds an expression that is not read"
	whyUnknownName = "it uses a name that has no value and no default"
	whyStageLoop   = "a FROM names its own or a later stage"
	whyInline      = "the service uses build.dockerfile_inline"
	whyFrontend    = "a # syntax= directive names another frontend than docker/dockerfile"
	whyContext     = "a FROM names an additional context"
	whyJoined      = "a FROM, USER, ARG or ENV instruction that decides it holds ONBUILD, a heredoc or a line continuation"
	whyEnvDiffer   = "the two .env files give a name that it uses different values"
	whyEnvForm     = "a .env file writes a name that it uses in a form that is not read"
	whyEnvBroken   = "a .env file holds an open quote or a line that is no assignment"
	whyDockerfile  = "the Dockerfile cannot be read into stages"
	whyTarget      = "the Dockerfile has no stage of the build target"
	whyOnBuild     = "an ONBUILD trigger sets ARG, ENV or USER in a stage that is built from it"
	whyEmptyUser   = "an empty USER means root, and the Dev Container CLI takes another user for it"
	whyDate        = "a build argument begins like a date, which the Dev Container CLI reads as another value"
	whyNoImage     = "the service names neither an image nor a readable Dockerfile"
	whyNoReference = "the image reference has not the permitted form"
)

// undetermined is a user that cannot be determined, with the reason.
type undetermined string

func (u undetermined) Error() string {
	return "the user of the image cannot be determined: " + string(u)
}

// lookup is the value of a name; known is false where no source holds it, and
// why is not empty where it cannot be determined.
func (v composeValues) lookup(name string) (value string, known bool, why string) {
	if value, found := v.env[name]; found {
		return value, true, ""
	}
	for _, file := range v.files {
		switch {
		case file.broken:
			return "", false, whyEnvBroken
		case file.other[name]:
			return "", false, whyEnvForm
		}
		found, has := file.values[name]
		if !has {
			continue
		}
		if known && found != value {
			return "", false, whyEnvDiffer
		}
		value, known = found, true
	}
	return value, known, ""
}

var variableName = regexp.MustCompile(`^[A-Za-z_][A-Za-z0-9_]*`)

// expand replaces the variables $NAME, ${NAME} and ${NAME<operator>word} of a
// text; why is not empty where it holds another expression or value cannot
// tell.
func expand(text string, dollarEscape bool, operators []string, value func(name, operator, word string) (string, string)) (expanded, why string) {
	var out strings.Builder
	for i := 0; i < len(text); i++ {
		if text[i] != '$' {
			out.WriteByte(text[i])
			continue
		}
		rest := text[i+1:]
		if dollarEscape && strings.HasPrefix(rest, "$") {
			out.WriteByte('$')
			i++
			continue
		}
		name, operator, word := "", "", ""
		if strings.HasPrefix(rest, "{") {
			end := strings.IndexByte(rest, '}')
			if end < 0 {
				return "", whyExpression
			}
			inner := rest[1:end]
			name = variableName.FindString(inner)
			if tail := inner[len(name):]; tail != "" {
				for _, candidate := range operators {
					if strings.HasPrefix(tail, candidate) {
						operator, word = candidate, tail[len(candidate):]
						break
					}
				}
				if operator == "" || strings.ContainsAny(word, "${\\\"'") {
					return "", whyExpression
				}
			}
			i += end + 1
		} else {
			name = variableName.FindString(rest)
			i += len(name)
		}
		if name == "" {
			return "", whyExpression
		}
		replaced, why := value(name, operator, word)
		if why != "" {
			return "", why
		}
		out.WriteString(replaced)
	}
	return out.String(), ""
}

// evaluate is composeVariables applied to a value of a Compose file.
func (v composeValues) evaluate(text string) (expanded, why string) {
	return expand(text, true, []string{":-", "-"}, func(name, operator, word string) (string, string) {
		value, known, why := v.lookup(name)
		switch {
		case why != "":
			return "", why
		case operator == ":-" && value == "", operator == "-" && !known:
			return word, ""
		case !known:
			return "", whyUnknownName
		}
		return value, ""
	})
}

// written is evaluate as LC-389 reads a value that the CLI writes on: an
// absent variable is empty, or its default.
func (v composeValues) written(text string) (expanded, why string) {
	return expand(text, true, []string{":-", "-"}, func(name, operator, word string) (string, string) {
		value, known, why := v.lookup(name)
		switch {
		case why != "":
			return "", why
		case operator == ":-" && value == "", operator == "-" && !known:
			return word, ""
		}
		return value, ""
	})
}

// engineName says that a builder or its client can set a variable without an
// instruction of the Dockerfile.
func engineName(name string) bool {
	switch name {
	case "PATH", "TARGETSTAGE", "BUILDPLATFORM", "BUILDOS", "BUILDARCH", "BUILDVARIANT",
		"TARGETPLATFORM", "TARGETOS", "TARGETARCH", "TARGETVARIANT":
		return true
	}
	switch strings.ToUpper(name) {
	case "HTTP_PROXY", "HTTPS_PROXY", "FTP_PROXY", "NO_PROXY", "ALL_PROXY":
		return name == strings.ToUpper(name) || name == strings.ToLower(name)
	}
	return false
}

// changesVariables says that an ONBUILD trigger is an ARG, ENV or USER.
func changesVariables(trigger string) bool {
	words := strings.Fields(trigger)
	if len(words) == 0 {
		return false
	}
	switch strings.ToUpper(words[0]) {
	case "ARG", "ENV", "USER":
		return true
	}
	return false
}

// instruction is one instruction of a Dockerfile.
type instruction struct {
	word, rest string
	// joined says that it spans lines or holds a heredoc or ONBUILD
	joined bool
}

type stage struct {
	from  instruction
	label string
	body  []instruction
}

var (
	directive = regexp.MustCompile(`^#\s*([A-Za-z]+)\s*=\s*(.*?)\s*$`)
	heredoc   = regexp.MustCompile(`^<<-?["']?([A-Za-z_][A-Za-z0-9_.-]*)["']?$`)
)

// dockerfileWords splits at spaces outside quotes; false where a quote stays
// open.
func dockerfileWords(text string) ([]string, bool) {
	var words []string
	var word strings.Builder
	quote := byte(0)
	for i := 0; i < len(text); i++ {
		c := text[i]
		switch {
		case quote == 0 && (c == ' ' || c == '\t'):
			if word.Len() > 0 {
				words = append(words, word.String())
				word.Reset()
			}
			continue
		case quote == 0 && (c == '"' || c == '\''):
			quote = c
		case c == quote:
			quote = 0
		case c == '\\' && quote != '\'' && i+1 < len(text):
			word.WriteByte(c)
			i++
			c = text[i]
		}
		word.WriteByte(c)
	}
	if word.Len() > 0 {
		words = append(words, word.String())
	}
	return words, quote == 0
}

// parseDockerfile reads the stages and the instructions before the first one.
func parseDockerfile(data []byte) (global []instruction, stages []stage, why string) {
	lines := strings.Split(strings.TrimPrefix(string(data), "\ufeff"), "\n")
	for i := range lines {
		lines[i] = strings.TrimSuffix(lines[i], "\r")
	}
	escape := `\`
	for _, line := range lines {
		match := directive.FindStringSubmatch(line)
		if match == nil {
			break
		}
		switch strings.ToLower(match[1]) {
		case "escape":
			escape = match[2]
		case "syntax": // another frontend reads the file in its own way
			if !strings.HasPrefix(match[2], "docker/dockerfile:") && match[2] != "docker/dockerfile" {
				return nil, nil, whyFrontend
			}
		}
	}
	comment := func(line string) bool {
		trimmed := strings.TrimSpace(line)
		return trimmed == "" || strings.HasPrefix(trimmed, "#")
	}
	for i := 0; i < len(lines); i++ {
		if comment(lines[i]) {
			continue
		}
		text, joined := strings.TrimSpace(lines[i]), false
		for escape != "" && strings.HasSuffix(text, escape) {
			text, joined = strings.TrimSuffix(text, escape), true
			for i++; i < len(lines) && comment(lines[i]); i++ {
			}
			if i >= len(lines) {
				break
			}
			text += strings.TrimRight(lines[i], " \t")
		}
		word, rest := text, ""
		if at := strings.IndexAny(text, " \t"); at >= 0 {
			word, rest = text[:at], strings.TrimSpace(text[at:])
		}
		next := instruction{word: strings.ToUpper(word), rest: rest, joined: joined}
		switch next.word {
		case "RUN", "COPY", "ADD", "ONBUILD":
			words, _ := dockerfileWords(rest)
			for _, candidate := range words {
				match := heredoc.FindStringSubmatch(candidate)
				if match == nil {
					continue
				}
				for i++; i < len(lines) && strings.TrimLeft(lines[i], "\t") != match[1]; i++ {
				}
				if i >= len(lines) {
					return nil, nil, whyDockerfile
				}
			}
		case "FROM", "USER", "ARG", "ENV":
			if strings.Contains(rest, "<<") || strings.HasPrefix(strings.ToUpper(rest), "ONBUILD ") {
				next.joined = true
			}
		}
		switch {
		case next.word == "FROM":
			words, closed := dockerfileWords(rest)
			for len(words) > 0 && strings.HasPrefix(words[0], "--") {
				words = words[1:]
			}
			one := stage{from: next}
			if closed && len(words) == 3 && strings.EqualFold(words[1], "as") {
				one.label, words = strings.ToLower(words[2]), words[:1]
			}
			if !closed || len(words) != 1 {
				return nil, nil, whyDockerfile
			}
			one.from.rest = words[0]
			stages = append(stages, one)
		case len(stages) == 0:
			global = append(global, next)
		default:
			stages[len(stages)-1].body = append(stages[len(stages)-1].body, next)
		}
	}
	if len(stages) == 0 {
		return nil, nil, whyDockerfile
	}
	return global, stages, ""
}

// declaration reads what an ARG or ENV says of name: found, its value where it
// has one, and why that cannot be told.
func declaration(one instruction, name string) (value string, found, valued, literal bool, why string) {
	words, closed := dockerfileWords(one.rest)
	if one.word == "ENV" && len(words) > 1 && !strings.Contains(words[0], "=") {
		words = []string{words[0] + "=" + strings.TrimSpace(strings.TrimPrefix(one.rest, words[0]))}
	}
	for _, word := range words {
		key, text, has := strings.Cut(word, "=")
		if strings.Trim(key, `"'`) != name {
			continue
		}
		if found && (has != valued || text != value) {
			return "", true, false, false, whyExpression
		}
		found, valued, value = true, has, text
	}
	if !found {
		return "", false, false, false, ""
	}
	switch {
	case one.joined:
		return "", true, false, false, whyJoined
	case !closed:
		return "", true, false, false, whyExpression
	}
	if len(value) >= 2 && (value[0] == '"' || value[0] == '\'') && value[len(value)-1] == value[0] {
		literal = value[0] == '\''
		value = value[1 : len(value)-1]
	}
	if strings.ContainsAny(value, `"'\`) {
		return "", true, false, false, whyExpression
	}
	return value, true, valued, literal, ""
}

// usesEarlierPair says that a value of name in the instruction holds a name
// that the same instruction defines before it, which the builders do not read
// the same way.
func usesEarlierPair(one instruction, name string) bool {
	words, _ := dockerfileWords(one.rest)
	if one.word == "ENV" && len(words) > 0 && !strings.Contains(words[0], "=") {
		return false
	}
	defined := map[string]bool{}
	for _, word := range words {
		key, value, has := strings.Cut(word, "=")
		if !has {
			defined[strings.Trim(key, `"'`)] = true
			continue
		}
		key = strings.Trim(key, `"'`)
		if key == name {
			for _, used := range usedName.FindAllStringSubmatch(value, -1) {
				if defined[used[1]] {
					return true
				}
			}
		}
		defined[key] = true
	}
	return false
}

var usedName = regexp.MustCompile(`\$\{?([A-Za-z_][A-Za-z0-9_]*)`)

// imageConfig is Config.User, Config.Env and Config.OnBuild of an image.
type imageConfig struct {
	user    string
	env     []string
	onBuild []string
}

// imageUser is the user that the CLI writes; inspect gives the configuration
// of an image and pulls it where the engine lacks it.
func (p *primaryService) imageUser(values composeValues, inspect func(reference string) (imageConfig, error)) (string, error) {
	inspected := map[string]imageConfig{}
	image := func(reference string) (imageConfig, error) {
		if !formImage.MatchString(reference) {
			return imageConfig{}, undetermined(whyNoReference)
		}
		if config, seen := inspected[reference]; seen {
			return config, nil
		}
		config, err := inspect(reference)
		if err == nil && slices.ContainsFunc(config.onBuild, changesVariables) {
			return imageConfig{}, undetermined(whyOnBuild)
		}
		if err == nil {
			inspected[reference] = config
		}
		return config, err
	}
	if !p.build {
		if p.image == nil {
			return "", undetermined(whyNoImage)
		}
		reference, why := values.evaluate(*p.image)
		if why != "" {
			return "", undetermined(why)
		}
		config, err := image(reference)
		return config.user, err
	}
	switch {
	case p.inline:
		return "", undetermined(whyInline)
	case p.file == nil:
		return "", undetermined(whyNoImage)
	}
	if why := unreadable(p.file); why != "" {
		return "", undetermined(why)
	}
	global, stages, why := parseDockerfile(p.file)
	if why != "" {
		return "", undetermined(why)
	}
	labelled := func(name string) int {
		for i := len(stages) - 1; i >= 0; i-- {
			if stages[i].label == strings.ToLower(name) {
				return i
			}
		}
		return -1
	}
	start := len(stages) - 1
	if p.target != nil {
		target, why := values.evaluate(*p.target)
		if why != "" {
			return "", undetermined(why)
		}
		if target != "" {
			if start = labelled(target); start < 0 {
				return "", undetermined(whyTarget)
			}
		}
	}

	var (
		chain    = []int{}
		base     string // the image at the bottom of the chain
		baseConf *imageConfig
		failure  error
		find     func(scopes [][]instruction, name string) (string, bool, string)
	)
	config := func() (imageConfig, bool) {
		if base == "scratch" {
			return imageConfig{user: "root"}, true
		}
		if baseConf == nil {
			found, err := image(base)
			if err != nil {
				failure = err
				return imageConfig{}, false
			}
			baseConf = &found
		}
		return *baseConf, true
	}
	// evaluate applies dockerfileVariables with the scopes that are seen from
	// a place: the instructions before it, nearest scope last.
	evaluate := func(text string, scopes [][]instruction) (string, string) {
		return expand(text, false, []string{":-", ":+"}, func(name, operator, word string) (string, string) {
			value, known, why := find(scopes, name)
			switch {
			case why != "":
				return "", why
			case operator == ":-" && value == "":
				return word, ""
			case operator == ":+" && known:
				if value == "" {
					return "", ""
				}
				return word, ""
			case !known:
				return "", whyUnknownName
			}
			return value, ""
		})
	}
	// find is writtenValues.imageUser.dockerfileVariables: a name has a value
	// only where every place that defines it gives the same one, so that the
	// order in which an engine takes the places cannot matter. The places are
	// the ARG and ENV instructions in scopes, the build argument of the name
	// and, inside a stage, the environment of the base image. The first scope
	// holds the ARG instructions before the first FROM; a stage does not see
	// them without an ARG or ENV of the name of its own.
	type lookedUp struct {
		value string
		known bool
		why   string
	}
	seen := map[string]lookedUp{}
	define := func(scopes [][]instruction, name string) (string, bool, string) {
		if engineName(name) {
			return "", false, "the builder or its client can set " + name + " itself"
		}
		inStage := len(scopes) > 1
		var all []string
		add := func(value, why string) string {
			if why == "" && len(value) > 1024 {
				why = whyExpression
			}
			all = append(all, value)
			return why
		}
		arg, isArg := p.args[name]
		// passed is the value of build.args for name
		passed := func() (value, why string) {
			if arg != nil {
				return values.evaluate(*arg)
			}
			value, known, why := values.lookup(name)
			if why == "" && !known {
				why = whyUnknownName
			}
			return value, why
		}
		// bare is an ARG of this stage without a value of its own
		visible, bare, preamble := false, false, false
		for s := range scopes {
			for i, one := range scopes[s] {
				if one.word != "ARG" && one.word != "ENV" {
					continue
				}
				value, has, valued, literal, why := declaration(one, name)
				if why != "" {
					return "", false, why
				}
				if !has {
					continue
				}
				// an ENV of the stages, or an ARG of this one that has a value
				own := one.word == "ARG" && s == len(scopes)-1
				visible = visible || s > 0 && (one.word == "ENV" && valued || own && (valued || isArg))
				bare = bare || s > 0 && own && !valued && !isArg
				preamble = preamble || s == 0 && one.word == "ARG" && (valued || isArg)
				if valued && !(one.word == "ARG" && isArg) && usesEarlierPair(one, name) {
					return "", false, "an instruction uses a name that it defines before, for " + name
				}
				switch {
				case one.word == "ARG" && isArg:
					// the build argument takes the place of the default
					value, why = passed()
				case !valued:
					continue
				case !literal:
					value, why = evaluate(value, append(append([][]instruction{}, scopes[:s]...), scopes[s][:i]))
				case strings.Contains(value, "$"):
					why = whyExpression
				}
				if why = add(value, why); why != "" {
					return "", false, why
				}
			}
		}
		image := false
		if inStage {
			// the environment of the base image
			config, ok := config()
			if !ok {
				return "", false, whyNoReference
			}
			for _, entry := range config.env {
				if key, value, set := strings.Cut(entry, "="); set && key == name {
					image = true
					all = append(all, value)
				}
			}
		}
		if len(all) == 0 {
			return "", false, ""
		}
		for _, value := range all[1:] {
			if value != all[0] {
				return "", false, "the places that define " + name + " give it different values"
			}
		}
		if inStage && !visible && !(bare && preamble) && !image {
			return "", false, "the stage has no ARG " + name + " of its own with a value, so that the build may not see it"
		}
		return all[0], true, ""
	}
	find = func(scopes [][]instruction, name string) (string, bool, string) {
		key := fmt.Sprint(name, " ", len(scopes), " ", len(scopes[len(scopes)-1]))
		one, ok := seen[key]
		if !ok {
			one.value, one.known, one.why = define(scopes, name)
			seen[key] = one
		}
		return one.value, one.known, one.why
	}

	for at := start; ; {
		one := stages[at]
		if one.from.joined {
			return "", undetermined(whyJoined)
		}
		reference, why := evaluate(one.from.rest, [][]instruction{global})
		switch {
		case why != "":
			return "", undetermined(why)
		case p.contexts[strings.ToLower(reference)]:
			return "", undetermined(whyContext)
		}
		chain = append(chain, at)
		parent := labelled(reference)
		if parent >= at {
			return "", undetermined(whyStageLoop)
		}
		if parent < 0 {
			base = reference
			break
		}
		at = parent
	}
	// chain runs from the start stage down to the one that names the image; a
	// stage that is built from another one runs its triggers
	for _, at := range chain[1:] {
		for _, one := range stages[at].body {
			if one.word == "ONBUILD" && changesVariables(one.rest) {
				return "", undetermined(whyOnBuild)
			}
		}
	}
	for n, at := range chain {
		body := stages[at].body
		for i := len(body) - 1; i >= 0; i-- {
			if body[i].word != "USER" {
				continue
			}
			scopes := [][]instruction{global}
			for m := len(chain) - 1; m > n; m-- {
				scopes = append(scopes, stages[chain[m]].body)
			}
			user, why := evaluate(body[i].rest, append(scopes, body[:i]))
			switch {
			case failure != nil:
				return "", failure
			case body[i].joined:
				return "", undetermined(whyJoined)
			case why != "":
				return "", undetermined(why)
			}
			empty := user == ""
			if empty {
				// the engine then runs as root, never as the user of the
				// base image
				user = "root"
			}
			got, err := p.asTheCLIReads(values, stages, base, user, image)
			var reason undetermined
			if empty && errors.As(err, &reason) {
				if line, differs := strings.CutPrefix(string(reason), whyDiffers); differs {
					err = undetermined(whyEmptyUser + line)
				}
			}
			return got, err
		}
	}
	found, ok := config()
	if !ok {
		return "", failure
	}
	return p.asTheCLIReads(values, stages, base, found.user, image)
}

// asTheCLIReads returns user where the pinned CLI finds the same image and the
// same user in the Dockerfile (writtenValues.imageUser.cliReading), and the
// same last FROM where no build target names a stage: it labels that line.
func (p *primaryService) asTheCLIReads(values composeValues, stages []stage, base, user string,
	image func(reference string) (imageConfig, error)) (string, error) {
	target := ""
	if p.target != nil {
		var why string
		if target, why = values.evaluate(*p.target); why != "" {
			return "", undetermined(why)
		}
	}
	reading, syntax := parseCLI(p.file)
	if frontend, _, _ := strings.Cut(syntax, ":"); syntax != "" && strings.TrimSpace(frontend) != "docker/dockerfile" {
		return "", undetermined(whyFrontend)
	}
	// build.args as `compose config` gives them to the CLI
	reading.arg = func(name string) (string, bool, string) {
		given, declared := p.args[name]
		switch {
		case !declared:
			return "", false, ""
		case given == nil:
			return values.lookup(name)
		}
		value, why := values.evaluate(*given)
		if why == "" && dateLike.MatchString(value) {
			why = whyDate
		}
		if why == "" && strings.Contains(value, "$") {
			why = whyExpression // `compose config` doubles it
		}
		return value, true, why
	}
	if target == "" {
		if _, _, why := sameLastFrom(p.file, stages); why != "" {
			return "", undetermined(why)
		}
	}
	// only the image of the other reading is ever inspected or pulled
	switch found := reading.base(target); {
	case reading.why != "":
		return "", undetermined(reading.why)
	case found != unquoted(base):
		return "", undetermined(atLine(whyDiffers, reading.fromLine))
	}
	found, err := reading.user(target, func(string) (imageConfig, error) {
		if base == "scratch" {
			return imageConfig{}, nil
		}
		return image(base)
	})
	if err != nil {
		return "", err
	}
	named := user
	if named == "" {
		named = "root"
	}
	if found != named {
		return "", undetermined(atLine(whyDiffers, reading.userLine))
	}
	return user, nil
}

// sameLastFrom compares the last FROM that the CLI takes with that of the
// stages; label is the stage name that the CLI takes, "" for none.
func sameLastFrom(data []byte, stages []stage) (label string, line int, why string) {
	last := stages[len(stages)-1]
	from, label, line, ok := lastFrom(data)
	if !ok || from != unquoted(last.from.rest) || strings.ToLower(label) != last.label {
		return "", line, atLine(whyDiffers, line)
	}
	return label, line, ""
}

// baseStage is why the stage that the CLI builds the Features or its own
// labels on cannot be accepted, or "": the character rule, the same last FROM
// and the form of a build target for its name, with and without Features.
func (p *primaryService) baseStage(values composeValues, data []byte) string {
	if why := unreadable(data); why != "" {
		return why
	}
	if p.target != nil {
		// the CLI then writes the target, whose form is checked
		if target, why := values.evaluate(*p.target); why != "" || target != "" {
			return ""
		}
	}
	_, stages, why := parseDockerfile(data)
	if why != "" {
		return why
	}
	label, line, why := sameLastFrom(data, stages)
	switch {
	case why != "":
		return why
	case label != "" && !formTarget.MatchString(label):
		return atLine("the stage name of the last FROM has not the form of a build target", line)
	}
	return ""
}

// checkImageUser is LC-390, before every delegated build and up.
func (f *flow) checkImageUser() *contract.Result {
	compose := f.def.Compose
	if compose == nil || !f.def.HasFeatures {
		return nil
	}
	var childFailed bool
	user, err := compose.primary.imageUser(compose.values, func(reference string) (imageConfig, error) {
		image, err := f.rt.InspectImage(f.ctx, reference)
		if errors.Is(err, ErrNotFound) {
			if err = f.rt.Pull(f.ctx, reference); err == nil {
				image, err = f.rt.InspectImage(f.ctx, reference)
			}
		}
		if err != nil {
			childFailed = true
			return imageConfig{}, err
		}
		return imageConfig{user: image.User, env: image.Env, onBuild: image.OnBuild}, nil
	})
	const way = "; write `USER <name>` with a literal name in the last stage of the Dockerfile, or a literal image."
	var unknown undetermined
	switch {
	case f.ctx.Err() != nil:
		return f.interrupted(f.ctx.Err())
	case childFailed:
		return f.failedOrPartial(CodeChildFailed, "The image of the service "+visible(compose.Service)+" cannot be pulled or inspected.")
	case errors.As(err, &unknown):
		return f.refusedOrPartial(CodeUnsupportedDefinition, "The user of the image of the service "+visible(compose.Service)+
			" cannot be determined: "+string(unknown)+way)
	case err != nil || !formUser.MatchString(user):
		return f.refusedOrPartial(CodeUnsupportedDefinition, "The user of the image of the service "+visible(compose.Service)+
			" has not the form of a user name"+way)
	}
	return nil
}
