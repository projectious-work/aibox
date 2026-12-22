// Package credentialdelivery classifies the credential-bearing requests of
// the selected devcontainer.json as sensitive or ordinary
// (credential-transfer@v3, inspection.credentialDelivery, CT-092 to CT-099 and
// CT-106).
//
// It is a pure function of the declaration bytes: it opens no file, source,
// socket or network, runs nothing, and never puts a value, a source path or
// a secret id into an entry. The classification is secure by default: an
// entry is sensitive unless a positive rule makes it ordinary, and a request
// that no rule accepts is reported as unrecognized.
package credentialdelivery

import (
	"regexp"
	"strings"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/redact"
)

// MaxEntries is inspection.maxEntries.
const MaxEntries = 256

const (
	maxTarget = 512
	maxInput  = 256
)

// Kinds is inspection.credentialDelivery.kinds.
var Kinds = []string{
	"bind_mount", "broad_bind_mount", "named_volume_mount", "runtime_socket_mount", "agent_socket_mount",
	"workspace_mount", "container_env", "remote_env", "run_args_env", "build_arg", "feature_option", "host_hook",
	"build_secret", "privileged", "host_namespace", "unrecognized", "not_inspected",
}

const (
	sensitive = "sensitive"
	ordinary  = "ordinary"

	notApplicable = "not_applicable"
	readOnly      = "read_only"
	readWrite     = "read_write"

	formNone      = "none"
	formReference = "variable_reference"
	formLiteral   = "literal"
)

var (
	namePattern    = regexp.MustCompile(`(?i)(token|secret|passw|passphrase|(^|_)pass|credential|creds?|api_?key|private_?key|auth|(^|_)pat($|_)|session|cookie|bearer|signature|(^|_)key($|_)|_key$)`)
	segmentPattern = regexp.MustCompile(`(?i)^(.*(secret|token|passw|passphrase|pass|credential|creds?|api_?key|private_?key|auth).*|\.ssh|\.gnupg|\.aws|\.config|\.kube|\.docker|\.azure|\.gcloud|\.netrc|\.git-credentials|\.npmrc|\.pypirc|\.password-store|id_.*|\.env.*|.*\.pem|.*\.key)$`)
	socketPattern  = regexp.MustCompile(`(?i)^(docker|podman|containerd|buildkitd)(\.proxy)?\.sock(\.raw)?$`)
	tokenLike      = regexp.MustCompile(`^[A-Za-z0-9_-]{24,}$`)
	urlCredential  = regexp.MustCompile(`://[^/\s:@]+:[^/\s@]+@`)
	reference      = regexp.MustCompile(`\$\{(localEnv|env):`)
	span           = regexp.MustCompile(`\$\{[^}]*\}`)
	homeOrUsers    = regexp.MustCompile(`^/(home|Users)/[^/]+$`)
	shapes         = compileShapes()

	broadSources = set("/", "~", "${localEnv:HOME}", "${env:HOME}", "${localEnv:USERPROFILE}", "${env:USERPROFILE}",
		"/etc", "/var", "/var/run", "/run", "/root", "/home", "/Users", "/proc", "/sys", "/dev")
	dotNames = set(".ssh", ".gnupg", ".aws", ".config", ".kube", ".docker", ".azure", ".gcloud", ".netrc",
		".git-credentials", ".npmrc", ".pypirc", ".password-store")
	mountKeys = set("type", "source", "src", "target", "destination", "dst", "readonly", "ro", "volume-opt",
		"volume-driver", "bind-propagation", "consistency", "volume-nocopy", "volume-subpath")
	shortFlags = set("e", "v", "m", "h", "l", "p", "u", "w")

	envFlags       = set("--env", "-e", "--env-file")
	volumeFlags    = set("--volume", "-v", "--mount")
	privilegeFlags = set("--cap-add", "--security-opt", "--device")
	namespaceFlags = set("--network", "--net", "--pid", "--ipc", "--userns", "--uts")
	labelFlags     = set("--label", "-l")
	ignoredValued  = set("--name", "--hostname", "-h", "--memory", "-m", "--cpus", "--shm-size", "--ulimit",
		"--platform", "--pull", "--add-host", "--dns", "-p", "--publish", "--user", "-u", "--workdir", "-w")
	ignoredBoolean = set("--init", "--rm", "-i", "-t", "-it", "--read-only")
	runArgsValued  = union(envFlags, volumeFlags, privilegeFlags, namespaceFlags, labelFlags, ignoredValued,
		set("--volumes-from", "--device-cgroup-rule", "--restart"))
	buildValued = set("--secret", "--ssh", "--build-arg", "--progress")
	// The boolean short flags of the engine CLI that a joined cluster may hold.
	clusterBooleans = "ditPq"
)

func set(names ...string) map[string]bool {
	members := make(map[string]bool, len(names))
	for _, name := range names {
		members[name] = true
	}
	return members
}

func union(sets ...map[string]bool) map[string]bool {
	all := map[string]bool{}
	for _, one := range sets {
		for name := range one {
			all[name] = true
		}
	}
	return all
}

// compileShapes reads the secret shapes of settings-and-logging@v1, so that
// the value shapes of the classification cannot drift from the redaction.
func compileShapes() []*regexp.Regexp {
	compiled := make([]*regexp.Regexp, len(redact.SecretShapes))
	for index, shape := range redact.SecretShapes {
		compiled[index] = regexp.MustCompile(shape)
	}
	return compiled
}

// Classify returns the entries of one declaration (JSON with comments) in
// document order, at most MaxEntries of them, and whether more existed.
// redact is applied to target and input before they are cut; nil means none.
// An error means the declaration is not JSON with comments.
func Classify(declaration []byte, redact func(string) string) ([]contract.CredentialEntry, bool, error) {
	return ClassifyWithVolumes(declaration, redact, nil)
}

// ClassifyWithVolumes is Classify with one more rule: a named volume whose
// source the foreign function accepts (the home volume of another
// environment) is sensitive wherever the definition names it: mounts,
// runArgs (-v, --volume, --mount) and workspaceMount. foreign may be nil.
func ClassifyWithVolumes(declaration []byte, redact func(string) string, foreign func(source string) bool) ([]contract.CredentialEntry, bool, error) {
	root, err := parse(declaration)
	if err != nil {
		return nil, false, err
	}
	c := &classifier{redact: redact, foreign: foreign, out: []contract.CredentialEntry{}}
	// A document that is not an object gives no entry (wrongTypes.neverCrashes).
	for _, top := range root.members {
		c.member(top.key, top.value)
	}
	if len(c.out) > MaxEntries {
		return c.out[:MaxEntries], true, nil
	}
	return c.out, false, nil
}

type classifier struct {
	redact  func(string) string
	foreign func(source string) bool
	out     []contract.CredentialEntry
}

// add appends one entry. A target that would be empty cannot satisfy the
// schema; the request is then unrecognized and named by its member.
func (c *classifier) add(kind, class, form, target, access, pointer, member string) {
	if len(c.out) > MaxEntries {
		return
	}
	if target == "" {
		kind, class, form, target, access = "unrecognized", sensitive, formNone, member, notApplicable
	}
	c.out = append(c.out, contract.CredentialEntry{
		Kind: kind, Class: class, SourceForm: form,
		Target: c.clip(target, maxTarget), Access: access, Input: c.clip(pointer, maxInput),
	})
}

func (c *classifier) unrecognized(target, pointer string) {
	c.add("unrecognized", sensitive, formNone, target, notApplicable, pointer, target)
}

// clip redacts and then cuts to limit-3 characters plus "..." when the text
// is longer than limit characters.
func (c *classifier) clip(text string, limit int) string {
	if c.redact != nil {
		text = c.redact(text)
	}
	runes := []rune(text)
	if len(runes) <= limit {
		return text
	}
	return string(runes[:limit-3]) + "..."
}

func escape(key string) string {
	return strings.ReplaceAll(strings.ReplaceAll(key, "~", "~0"), "/", "~1")
}

func (c *classifier) member(key string, value node) {
	pointer := "/" + escape(key)
	switch key {
	case "mounts":
		for index, item := range value.items {
			c.mountMember(item, pointer+"/"+itoa(index), "mounts", "")
		}
	case "workspaceMount":
		// A scalar scope member of the wrong type is unrecognized (wrongTypes); null is absent.
		switch value.kind {
		case stringNode:
			c.mountMember(value, pointer, "mounts", "workspace_mount")
		case nullNode:
		default:
			c.unrecognized("workspaceMount", pointer)
		}
	case "containerEnv", "remoteEnv":
		kind := "container_env"
		if key == "remoteEnv" {
			kind = "remote_env"
		}
		for _, entry := range value.members {
			at := pointer + "/" + escape(entry.key)
			if entry.value.kind != stringNode {
				c.add("unrecognized", sensitive, formNone, entry.key, notApplicable, at, key)
				continue
			}
			c.add(kind, classOf(entry.key, entry.value.text), valueForm(entry.value.text), entry.key, notApplicable, at, key)
		}
	case "privileged":
		switch {
		case value.kind == boolNode && value.flag:
			c.add("privileged", sensitive, formNone, "privileged", notApplicable, pointer, key)
		case value.kind != boolNode && value.kind != nullNode:
			c.add("unrecognized", sensitive, formNone, "privileged", notApplicable, pointer, key)
		}
	case "capAdd", "securityOpt":
		for index := range value.items {
			c.add("privileged", sensitive, formNone, key, notApplicable, pointer+"/"+itoa(index), key)
		}
	case "initializeCommand":
		if !value.empty() {
			c.add("host_hook", sensitive, formNone, "initializeCommand", notApplicable, pointer, key)
		}
	case "dockerComposeFile":
		c.add("not_inspected", sensitive, formNone, "dockerComposeFile", notApplicable, pointer, key)
	case "features":
		c.features(value, pointer)
	case "runArgs":
		c.runArgs(value.items, pointer)
	case "build":
		c.build(value, pointer)
	}
}

func (c *classifier) features(value node, pointer string) {
	for _, feature := range value.members {
		at := pointer + "/" + escape(feature.key)
		c.add("not_inspected", sensitive, formNone, feature.key, notApplicable, at, "features")
		if feature.value.kind != objectNode {
			continue
		}
		for _, option := range feature.value.members {
			if option.value.kind == stringNode && valueSensitive(option.key, option.value.text) {
				c.add("feature_option", sensitive, valueForm(option.value.text), option.key, notApplicable,
					at+"/"+escape(option.key), "features")
			}
		}
	}
}

func (c *classifier) build(value node, pointer string) {
	for _, entry := range value.members {
		at := pointer + "/" + escape(entry.key)
		switch entry.key {
		case "args":
			for _, arg := range entry.value.members {
				if arg.value.kind == stringNode && valueSensitive(arg.key, arg.value.text) {
					c.add("build_arg", sensitive, valueForm(arg.value.text), arg.key, notApplicable, at+"/"+escape(arg.key), "build")
				}
			}
		case "options":
			c.buildOptions(entry.value.items, at)
		case "cacheFrom":
			c.cacheFrom(entry.value, at)
		}
	}
}

// otherBuild is the entry of a build.options element or a cacheFrom value that
// no rule accepts.
func (c *classifier) otherBuild(target, pointer string) {
	c.add("privileged", sensitive, formNone, target, notApplicable, pointer, "build")
}

// cacheFrom accepts image references only: any other value can name a host
// file or a remote store.
func (c *classifier) cacheFrom(value node, pointer string) {
	check := func(item node, at string) {
		if item.kind == stringNode && ImageReference(item.text) {
			return
		}
		c.otherBuild("cacheFrom", at)
	}
	switch value.kind {
	case stringNode:
		check(value, pointer)
	case arrayNode:
		for index, item := range value.items {
			check(item, pointer+"/"+itoa(index))
		}
	}
}

// ImageReference is otherMembers.cacheFrom: a value that holds no = and no ,
// and does not start with -.
func ImageReference(value string) bool {
	return !strings.ContainsAny(value, "=,") && !strings.HasPrefix(value, "-")
}

func (c *classifier) buildOptions(items []node, pointer string) {
	for _, token := range tokenize(items, buildValued) {
		at := pointer + "/" + itoa(token.index)
		switch token.flag {
		case "--secret", "--ssh":
			form, typedEnv := formNone, false
			for _, part := range strings.Split(token.value, ",") {
				name, value, _ := strings.Cut(part, "=")
				if token.flag == "--secret" {
					name = strings.ToLower(name) // buildx lower-cases the keys of --secret
				}
				switch name {
				case "src", "source":
					form = pathForm(value)
				case "env":
					form = formReference
				case "type":
					typedEnv = typedEnv || (token.flag == "--secret" && value == "env")
				}
			}
			if typedEnv {
				form = formReference
			}
			c.add("build_secret", sensitive, form, token.flag, notApplicable, at, "build")
		case "--build-arg":
			if !token.hasValue {
				break
			}
			name, value, hasValue := strings.Cut(token.value, "=")
			if !hasValue || valueSensitive(name, value) {
				form := formReference
				if hasValue && !reference.MatchString(token.value) {
					form = formLiteral
				}
				c.add("build_arg", sensitive, form, name, notApplicable, at, "build")
			}
		case "--progress", "--pull", "--no-cache":
		default:
			target := "build.options"
			if token.flag != "" {
				element := items[token.index].text
				if strings.HasPrefix(element, "--") {
					target, _, _ = strings.Cut(element, "=")
				} else {
					target = firstRunes(element, 2)
				}
			}
			c.otherBuild(target, at)
		}
		// A value-taking flag consumed an element that is not a string.
		if next := token.index + 1; buildValued[token.flag] && !token.hasValue && next < len(items) {
			c.otherBuild("build.options", pointer+"/"+itoa(next))
		}
	}
}

func firstRunes(text string, count int) string {
	runes := []rune(text)
	if len(runes) <= count {
		return text
	}
	return string(runes[:count])
}

// variableFlag is runArgs.variableFlag: an element where a flag is expected
// whose flag or flag name is a variable.
func variableFlag(element string) bool {
	if strings.HasPrefix(element, "${") || strings.HasPrefix(element, "-${") {
		return true
	}
	name, _, _ := strings.Cut(element, "=")
	return strings.HasPrefix(element, "--") && strings.Contains(name, "${")
}

// flagCluster is runArgs.cluster: a joined cluster of short flags, one of which
// can take the rest of the element as its value.
func flagCluster(element string) bool {
	runes := []rune(element)
	if len(runes) <= 2 || runes[0] != '-' || runes[1] == '-' || ignoredBoolean[element] ||
		shortFlags[string(runes[1])] || runes[1] == 'a' || runes[1] == 'c' {
		return false
	}
	letters, _, _ := strings.Cut(string(runes[1:]), "=")
	return strings.Trim(letters, clusterBooleans) != ""
}

// namespaceRequest is runArgs.hostNamespace and runArgs.networkLongForm.
func namespaceRequest(flag, value string) bool {
	if (flag == "--network" || flag == "--net") && strings.Contains(value, "=") {
		return longFormNamespace(value)
	}
	return value == "host" || strings.HasPrefix(value, "container:") || strings.Contains(value, "${")
}

// longFormNamespace reports whether the comma-separated form of --network names
// the host or another container, or a name that cannot be read.
func longFormNamespace(value string) bool {
	if strings.ContainsAny(value, "\"\r\n") || strings.Contains(value, "${") {
		return true
	}
	var names []string
	for _, field := range strings.Split(value, ",") {
		key, one, found := strings.Cut(field, "=")
		if !found {
			return true
		}
		if strings.ToLower(strings.TrimSpace(key)) == "name" {
			names = append(names, strings.ToLower(strings.TrimSpace(one)))
		}
	}
	return len(names) != 1 || names[0] == "" || names[0] == "host" || strings.HasPrefix(names[0], "container:")
}

func (c *classifier) runArgs(items []node, pointer string) {
	for _, token := range tokenize(items, runArgsValued) {
		at := pointer + "/" + itoa(token.index)
		flag := token.flag
		element := items[token.index]
		if element.kind == stringNode && (variableFlag(element.text) || flagCluster(element.text)) {
			c.add("privileged", sensitive, formNone, "runArgs", notApplicable, at, "runArgs")
			continue
		}
		switch {
		case flag == "--use-api-socket" || flag == "--volumes-from" || flag == "--device-cgroup-rule":
			c.add("privileged", sensitive, formNone, flag, notApplicable, at, "runArgs")
		case flag == "" || !strings.HasPrefix(flag, "-"):
			c.unrecognized("runArgs", at)
		case runArgsValued[flag] && !token.hasValue:
			c.unrecognized("runArgs", at)
		case envFlags[flag]:
			form := formReference
			if strings.Contains(token.value, "=") {
				form = formLiteral
			}
			if flag == "--env-file" {
				form = pathForm(token.value)
			}
			c.add("run_args_env", sensitive, form, flag, notApplicable, at, "runArgs")
		case volumeFlags[flag]:
			var parsed *mount
			if flag == "--mount" {
				parsed = parseMount(token.value)
			} else {
				parsed = parseVolume(token.value)
			}
			c.mountEntry(parsed, at, "runArgs", "")
		case flag == "--privileged" || privilegeFlags[flag]:
			c.add("privileged", sensitive, formNone, flag, notApplicable, at, "runArgs")
		case namespaceFlags[flag]:
			if namespaceRequest(flag, token.value) {
				c.add("host_namespace", sensitive, formNone, flag, notApplicable, at, "runArgs")
			}
		case flag == "--restart":
			if token.value != "no" {
				c.add("unrecognized", sensitive, formNone, flag, notApplicable, at, "runArgs")
			}
		case labelFlags[flag]:
			if name, value, found := strings.Cut(token.value, "="); found && valueSensitive(name, value) {
				c.unrecognized("runArgs", at)
			}
		case ignoredValued[flag] || ignoredBoolean[flag]:
		default:
			c.unrecognized("runArgs", at)
		}
	}
}

// runToken is one element, or one flag with its value, of runArgs or
// build.options.
type runToken struct {
	index    int
	flag     string
	value    string
	hasValue bool
}

// tokenize is inspection.credentialDelivery.runArgs.tokenizer. A flag token
// has a flag; any other element, and any element that is not a string, has
// none. A value-taking flag consumes the next element, which counts as
// missing when it is not a string.
func tokenize(items []node, valued map[string]bool) []runToken {
	var tokens []runToken
	for index := 0; index < len(items); index++ {
		item := items[index]
		if item.kind != stringNode {
			tokens = append(tokens, runToken{index: index})
			continue
		}
		text := item.text
		token := runToken{index: index, flag: text}
		switch {
		case strings.HasPrefix(text, "--") && strings.Contains(text, "="):
			name, value, _ := strings.Cut(text, "=")
			token.flag, token.value, token.hasValue = name, value, true
		case len(text) > 2 && text[0] == '-' && shortFlags[text[1:2]] && !ignoredBoolean[text]:
			token.flag, token.value, token.hasValue = text[:2], text[2:], true
		}
		if !strings.HasPrefix(token.flag, "-") {
			token = runToken{index: index}
		} else if !token.hasValue && valued[token.flag] && index+1 < len(items) {
			index++
			if items[index].kind == stringNode {
				token.value, token.hasValue = items[index].text, true
			}
		}
		tokens = append(tokens, token)
	}
	return tokens
}

// mount is a parsed mount request. disguised is true for a volume with
// volume-opt or volume-driver, which can bind a host path under a volume name.
type mount struct {
	kind, source, target string
	readOnly, disguised  bool
}

// mask blanks each ${...} span, so that commas and colons inside it are not
// separators. Offsets are unchanged.
func mask(text string) string {
	return span.ReplaceAllStringFunc(text, func(found string) string { return strings.Repeat("\x00", len(found)) })
}

// parseMount reads the mount string grammar; nil means unrecognized.
func parseMount(text string) *mount {
	values := map[string]string{}
	// A ${...} span with a comma hides keys from this split (and shows them to the engine).
	for _, found := range span.FindAllString(text, -1) {
		if strings.Contains(found, ",") {
			return nil
		}
	}
	// A repeated key, or two aliases of one key, is ambiguous (the engine takes
	// the last): the mount is unrecognized. volume-opt may repeat.
	group := map[string]string{"source": "source", "src": "source", "target": "target", "destination": "target", "dst": "target",
		"readonly": "readonly", "ro": "readonly", "type": "type"}
	seenGroup := map[string]bool{}
	readOnlyValue, masked, position := false, mask(text), 0
	for _, piece := range strings.Split(masked, ",") {
		part := text[position : position+len(piece)]
		position += len(piece) + 1
		key, value, found := strings.Cut(part, "=")
		if part == "readonly" || part == "ro" {
			key, value, found = part, "true", true
		}
		if !found || !mountKeys[key] {
			return nil
		}
		if strings.Contains(value, "${") && key != "source" && key != "src" && key != "target" && key != "destination" && key != "dst" {
			return nil
		}
		name, grouped := group[key]
		if !grouped {
			name = key
		}
		if key != "volume-opt" {
			if seenGroup[name] {
				return nil
			}
			seenGroup[name] = true
		}
		if key == "readonly" || key == "ro" {
			readOnlyValue = value == "true" || value == "1"
			continue
		}
		if _, seen := values[key]; !seen || key == "volume-opt" {
			values[key] = value
		}
	}
	kind := values["type"]
	if kind != "bind" && kind != "volume" {
		return nil
	}
	_, hasOption := values["volume-opt"]
	_, hasDriver := values["volume-driver"]
	return &mount{kind: kind, source: first(values, "source", "src"), target: first(values, "target", "destination", "dst"),
		readOnly: readOnlyValue, disguised: hasOption || hasDriver}
}

func first(values map[string]string, names ...string) string {
	for _, name := range names {
		if value, found := values[name]; found {
			return value
		}
	}
	return ""
}

// parseVolume reads runArgsV: SRC:DST[:OPTS]; no colon is an anonymous
// volume at DST.
func parseVolume(text string) *mount {
	masked := mask(text)
	colon := strings.IndexByte(masked, ':')
	if colon < 0 {
		return &mount{kind: "volume", target: text}
	}
	source, rest := text[:colon], text[colon+1:]
	target, options := rest, ""
	if next := strings.IndexByte(masked[colon+1:], ':'); next >= 0 {
		target, options = rest[:next], rest[next+1:]
	}
	kind := "volume"
	if strings.HasPrefix(source, "/") || strings.HasPrefix(source, ".") || strings.HasPrefix(source, "~") || strings.HasPrefix(source, "${") {
		kind = "bind"
	}
	readOnlyValue := false
	for _, option := range strings.Split(options, ",") {
		readOnlyValue = readOnlyValue || option == "ro"
	}
	return &mount{kind: kind, source: source, target: target, readOnly: readOnlyValue}
}

// mountMember classifies one element of mounts or the workspaceMount member.
func (c *classifier) mountMember(item node, pointer, member, override string) {
	switch item.kind {
	case stringNode:
		c.mountEntry(parseMount(item.text), pointer, member, override)
	case objectNode:
		c.mountEntry(parseMountObject(item), pointer, member, override)
	default:
		c.mountEntry(nil, pointer, member, override)
	}
}

// parseMountObject reads the mount object grammar: members type, source,
// target and readOnly or readonly only, of the types a mount has.
func parseMountObject(object node) *mount {
	parsed := &mount{}
	var readOnlyValue, readonlyValue *node
	for _, entry := range object.members {
		switch entry.key {
		case "type", "source", "target":
			// The Dev Container CLI joins the members into one string: a comma or an
			// array member would add keys.
			if entry.value.kind != stringNode || strings.Contains(entry.value.text, ",") {
				return nil
			}
			if entry.key == "type" && strings.Contains(entry.value.text, "${") {
				return nil
			}
			switch entry.key {
			case "type":
				parsed.kind = entry.value.text
			case "source":
				parsed.source = entry.value.text
			default:
				parsed.target = entry.value.text
			}
		case "readOnly", "readonly":
			// The CLI joins every member into the mount string: a string member
			// with a comma or a ${ could add keys.
			if entry.value.kind == stringNode && (strings.Contains(entry.value.text, ",") || strings.Contains(entry.value.text, "${")) {
				return nil
			}
			value := entry.value
			if entry.key == "readOnly" {
				readOnlyValue = &value
			} else {
				readonlyValue = &value
			}
		default:
			return nil
		}
	}
	if readOnlyValue != nil && readonlyValue != nil {
		return nil
	}
	if parsed.kind != "bind" && parsed.kind != "volume" {
		return nil
	}
	for _, value := range []*node{readOnlyValue, readonlyValue} {
		// read_only only for exactly the JSON value true.
		if value != nil && value.kind == boolNode && value.flag {
			parsed.readOnly = true
		}
	}
	return parsed
}

func lastSegment(path string) string {
	trimmed := strings.TrimRight(path, "/")
	return trimmed[strings.LastIndexByte(trimmed, '/')+1:]
}

// mountEntry applies mountRules 1 to 7. override names the kind that
// workspaceMount uses in place of the bind kinds; a volume keeps
// named_volume_mount, because workspace_mount has no volume_name form in the
// schema.
func (c *classifier) mountEntry(parsed *mount, pointer, member, override string) {
	if parsed == nil {
		c.add("unrecognized", sensitive, formNone, member, notApplicable, pointer, member)
		return
	}
	// A target with ${ could hide keys; a volume source with ${ (other than the
	// exact span ${devcontainerId}) could name a host path.
	if strings.Contains(parsed.target, "${") ||
		(parsed.kind == "volume" && strings.Contains(strings.ReplaceAll(parsed.source, "${devcontainerId}", ""), "${")) {
		c.add("unrecognized", sensitive, formNone, member, notApplicable, pointer, member)
		return
	}
	access := readWrite
	if parsed.readOnly {
		access = readOnly
	}
	kind := func(name string) string {
		if override != "" {
			return override
		}
		return name
	}
	if parsed.kind == "volume" {
		form, class := formNone, ordinary
		if parsed.source != "" {
			form = "volume_name"
		}
		if parsed.disguised || (c.foreign != nil && c.foreign(parsed.source)) {
			class = sensitive
		}
		c.add("named_volume_mount", class, form, parsed.target, access, pointer, member)
		return
	}
	source, form := parsed.source, pathForm(parsed.source)
	add := func(name, class string) { c.add(kind(name), class, form, parsed.target, access, pointer, member) }
	switch {
	case socketPattern.MatchString(lastSegment(source)) || socketPattern.MatchString(lastSegment(parsed.target)):
		add("runtime_socket_mount", sensitive)
	case source == "${localEnv:SSH_AUTH_SOCK}" || source == "${env:SSH_AUTH_SOCK}":
		add("agent_socket_mount", sensitive)
	case broad(source):
		add("broad_bind_mount", sensitive)
	case workspaceOnly(source, parsed.target):
		add("bind_mount", ordinary)
	default:
		add("bind_mount", sensitive)
	}
}

// broad is mountRules 5.
func broad(source string) bool {
	trimmed := strings.TrimRight(source, "/")
	if trimmed == "" {
		trimmed = "/"
	}
	return broadSources[trimmed] || homeOrUsers.MatchString(trimmed) || dotNames[lastSegment(trimmed)]
}

// workspaceOnly is the positive part of mountRules 6: a source inside the
// workspace folder whose subpath and target name no credential-like segment.
func workspaceOnly(source, target string) bool {
	const folder = "${localWorkspaceFolder}"
	trimmed := strings.TrimRight(source, "/")
	if trimmed == "" {
		trimmed = "/"
	}
	if trimmed != folder && !strings.HasPrefix(trimmed, folder+"/") {
		return false
	}
	if strings.HasPrefix(target, "/run/secrets") {
		return false
	}
	for _, segment := range strings.Split(target, "/") {
		if segment != "" && segmentPattern.MatchString(segment) {
			return false
		}
	}
	if trimmed == folder {
		return true
	}
	subpath := trimmed[len(folder)+1:]
	if strings.Contains(subpath, "${") {
		return false
	}
	for _, segment := range strings.Split(subpath, "/") {
		if segment == "" || segment == "." || segment == ".." || segmentPattern.MatchString(segment) {
			return false
		}
	}
	return true
}

// pathForm is pathForm of the contract, first match.
func pathForm(path string) string {
	switch {
	case reference.MatchString(path):
		return formReference
	case strings.HasPrefix(path, "${localWorkspaceFolder}"):
		return "workspace_relative"
	case strings.HasPrefix(path, "/"):
		return "absolute_path"
	case strings.HasPrefix(path, "~"):
		return "home_relative"
	}
	return "relative_path"
}

func valueForm(value string) string {
	if reference.MatchString(value) {
		return formReference
	}
	return formLiteral
}

func classOf(name, value string) string {
	if valueSensitive(name, value) {
		return sensitive
	}
	return ordinary
}

// valueSensitive is envRules: a reference to the host, a value shape, or a
// secret-like name. It is a review aid, not a detector (inspection.limits).
func valueSensitive(name, value string) bool {
	if reference.MatchString(value) || urlCredential.MatchString(value) || namePattern.MatchString(name) || tokenLike.MatchString(value) {
		return true
	}
	for _, shape := range shapes {
		if shape.MatchString(value) {
			return true
		}
	}
	return false
}

func itoa(value int) string {
	if value == 0 {
		return "0"
	}
	var digits []byte
	for ; value > 0; value /= 10 {
		digits = append([]byte{byte('0' + value%10)}, digits...)
	}
	return string(digits)
}
