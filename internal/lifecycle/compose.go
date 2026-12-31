package lifecycle

import (
	"errors"
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/project"
)

// Entry is one element of data.declared.classification: a credential entry
// with the Compose service that declares it (empty for devcontainer.json).
type Entry struct {
	Service string
	contract.CredentialEntry
}

// String is the form <service>/<kind>:<class>, or <kind>:<class>.
func (e Entry) String() string {
	text := e.Kind + ":" + e.Class
	if e.Service != "" {
		return e.Service + "/" + text
	}
	return text
}

// inspectedServiceKeys, inspectedBuildKeys, topKeys and the ordinary lists are
// interfaces.json compose.inspectedKeys, compose.ordinaryKeys and
// compose.buildKeys.ordinary.
var (
	inspectedServiceKeys = set("volumes", "privileged", "cap_add", "security_opt", "devices", "network_mode", "pid", "ipc",
		"uts", "userns_mode", "environment", "env_file", "secrets", "configs", "extends", "build", "profiles", "image",
		"command", "entrypoint", "labels", "post_start", "pre_stop", "networks", "deploy")
	ordinaryServiceKeys = set("container_name", "depends_on", "expose", "ports", "healthcheck", "restart", "working_dir",
		"user", "hostname", "domainname", "stop_grace_period", "stop_signal", "init", "tty", "stdin_open", "read_only",
		"tmpfs", "shm_size", "ulimits", "sysctls", "dns", "dns_search", "extra_hosts", "platform", "pull_policy",
		"logging", "cpus", "mem_limit", "mem_reservation", "memswap_limit", "cpu_shares",
		"oom_kill_disable", "pids_limit", "runtime", "scale", "annotations", "attach",
		"develop", "group_add", "mac_address", "cap_drop", "links", "external_links")
	inspectedBuildKeys = set("context", "dockerfile", "args", "secrets", "ssh", "additional_contexts", "network",
		"privileged", "entitlements", "cache_from")
	ordinaryBuildKeys = set("target", "shm_size", "labels", "platforms", "tags", "pull", "isolation",
		"extra_hosts", "ulimits", "no_cache", "dockerfile_inline")
	topKeys = set("services", "volumes", "networks", "secrets", "configs", "name", "version")
	// The pinned CLI 0.89.0 (function eW) names the build file by the time alone and the containerFeatures file by the
	// time and a random UUID.
	extraConfigFile = regexp.MustCompile(`^docker-compose\.devcontainer\.(build-[0-9]+|containerFeatures-[0-9]+(-[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12})?)\.yml$`)
	projectNameLine = regexp.MustCompile(`^COMPOSE_PROJECT_NAME=(.+)$`)
	nameNormalizer  = regexp.MustCompile(`[^-_a-z0-9]`)
)

func set(names ...string) map[string]bool {
	out := make(map[string]bool, len(names))
	for _, name := range names {
		out[name] = true
	}
	return out
}

// Compose is the analysis of a Compose-based definition (LC-330 to LC-357):
// the primary service, the input files in digest order, the classification of
// every service and the derived project name. It is built by loadCompose and
// is a pure function of the files; it runs nothing.
type Compose struct {
	// EnvFiles are the env_file paths of the services, relative to the root.
	EnvFiles    []string
	Root        string // canonical root
	Service     string // primary service of devcontainer.json
	RunServices []string
	// Files are the dockerComposeFile entries, relative to the root, in order.
	Files []string
	// Services are the service names of the Files, sorted: the member names.
	Services []string
	// ProjectName is the project name of LC-336, normalized.
	ProjectName string
	// WorkingDir is the directory of the first Compose file (absolute).
	WorkingDir string
	// InputFiles are the Compose input files of LC-332 in digest order, relative to the root.
	InputFiles []string
	// Entries are the classification entries of every service.
	Entries []Entry
	// DeviceServices are the services with a device reservation under deploy.
	DeviceServices []string

	absFiles []string
	// unwritable is the first value of the files that has not the form of
	// writtenValues (LC-389).
	unwritable *refusal
	// primary and values serve LC-390.
	primary primaryService
	values  composeValues
}

// composeDoc is one parsed Compose file.
type composeDoc struct {
	abs, rel string
	// dir is the folder against which the paths of the file are resolved.
	dir      string
	root     *cnode
	services map[string]*cnode
	order    []string
	volumes  *cnode
	secrets  *cnode
	configs  *cnode
	networks *cnode
	// version is the first line that matches ^\s*version:, which the CLI
	// copies to the head of the files that it generates.
	version string
}

type serviceFiles struct {
	service string
	files   []string
}

type composeLoader struct {
	root      string
	canonical string
	// mainDocs are the Compose files of the definition in Compose's override
	// order; their top-level volumes, secrets and configs are merged.
	mainDocs   []*composeDoc
	docs       map[string]*composeDoc
	total      int64
	allNames   map[string]bool
	extends    []string
	envFiles   []serviceFiles
	buildFiles []serviceFiles
	entries    []Entry
	primary    string

	in             *inputs
	sources        *sources
	networksOf     map[string]map[string]bool
	hasNetworkMode map[string]bool
	deviceServices map[string]bool
	binds          []composeBind
	named          []namedVolume
	unwritable     *refusal
	image          primaryService
}

// written records the first value of the files that has not its form.
func (l *composeLoader) written(member string, ok bool) {
	if !ok && l.unwritable == nil {
		l.unwritable = unwritable(member)
	}
}

// namedVolume is a named volume that a service mounts.
type namedVolume struct {
	key, name, device string
	external          bool
}

func unsupported(file, service, key, reason string) *refusal {
	where := safeName(file)
	if service != "" {
		where += " service " + safeName(service)
	}
	if key != "" {
		where += " key " + safeName(key)
	}
	return refuse(CodeUnsupportedDefinition, "the Compose definition cannot be inspected: "+where+": "+reason)
}

func invalidFile(file, reason string) *refusal {
	return refuse(CodeInvalidInput, "a Compose input file is refused: "+safeName(file)+": "+reason)
}

// insideRoot returns the path of abs relative to root and whether it lies in
// or equals root.
func insideRoot(root, abs string) (string, bool) {
	rel, err := filepath.Rel(root, abs)
	if err != nil || rel == ".." || strings.HasPrefix(rel, ".."+string(filepath.Separator)) {
		return "", false
	}
	return rel, true
}

func resolveAgainst(dir, path string) string {
	if filepath.IsAbs(path) {
		return filepath.Clean(path)
	}
	return filepath.Join(dir, path)
}

// readBounded reads a regular file inside the canonical root within the
// per-file bound.
func (l *composeLoader) readBounded(abs string) ([]byte, error) {
	data, err := l.in.read(abs, composeFileBytes)
	if err != nil {
		return nil, err
	}
	l.total += int64(len(data))
	if l.total > composeTotalBytes {
		return nil, errors.New("total over bound")
	}
	return data, nil
}

// loadDoc reads and validates one Compose file. extendsFile selects the
// refusal code of a file problem (LC-334 for extends, LC-332 for the list).
func (l *composeLoader) loadDoc(abs string, extendsFile bool) (*composeDoc, *refusal) {
	if doc, ok := l.docs[abs]; ok {
		return doc, nil
	}
	rel, inside := insideRoot(l.root, abs)
	if !inside || rel == "." {
		if extendsFile {
			return nil, unsupported(filepath.Base(abs), "", "extends", "the file is outside the project root")
		}
		return nil, invalidFile(filepath.Base(abs), "the file is outside the project root")
	}
	data, err := l.readBounded(abs)
	if err != nil {
		if extendsFile {
			return nil, unsupported(rel, "", "extends", "the file is absent, not readable or beyond the bounds")
		}
		return nil, invalidFile(rel, "the file is absent, not readable, outside the root or beyond the bounds")
	}
	tree, reason := parseComposeYAML(data)
	if reason != "" {
		return nil, unsupported(rel, "", "", reason)
	}
	doc := &composeDoc{abs: abs, rel: filepath.ToSlash(rel), dir: filepath.Dir(abs), root: tree, services: map[string]*cnode{}}
	// a line ends at LF, CR, U+2028 or U+2029
	for _, line := range strings.FieldsFunc(string(data), func(r rune) bool { return r == '\n' || r == '\r' || r == 0x2028 || r == 0x2029 }) {
		if at := versionLine.FindStringIndex(line); at != nil {
			doc.version = line[at[1]-len("version:"):] // what the CLI copies
			break
		}
	}
	for i, key := range tree.keys {
		value := tree.vals[i]
		switch {
		case key == "include":
			return nil, unsupported(doc.rel, "", "include", "the key is not supported")
		case strings.HasPrefix(key, "x-"):
		case !topKeys[key]:
			return nil, unsupported(doc.rel, "", key, "the top-level key is not known")
		case key == "version": // ordinary; its line is checked (LC-389)
		case key == "services":
			if value.kind != cMap {
				return nil, unsupported(doc.rel, "", key, "the member is not a mapping")
			}
			for j, name := range value.keys {
				if value.vals[j].kind != cMap {
					return nil, unsupported(doc.rel, name, "", "the service is not a mapping")
				}
				doc.services[name] = value.vals[j]
				doc.order = append(doc.order, name)
			}
		case key == "name":
			if value.kind != cScalar || value.null {
				return nil, unsupported(doc.rel, "", key, "the member is not a string")
			}
			if unescapedDollar(value) {
				return nil, unsupported(doc.rel, "", "name", "the project name holds an interpolation")
			}
		default:
			if value.kind != cMap && !value.null {
				return nil, unsupported(doc.rel, "", key, "the member is not a mapping")
			}
			switch key {
			case "volumes":
				doc.volumes = value
			case "secrets":
				doc.secrets = value
			case "configs":
				doc.configs = value
			case "networks":
				doc.networks = value
			}
		}
	}
	if refusal := topLevelVariables(doc); refusal != nil {
		return nil, refusal
	}
	l.docs[abs] = doc
	return doc, nil
}

// loadCompose analyzes the Compose files named by dockerComposeFile (entries
// relative to configDir, absolute accepted) for the primary service.
func loadCompose(root, configDir string, files []string, service string, runServices []string, in *inputs, found *sources) (*Compose, *refusal) {
	canonical, err := project.CanonicalRoot(root)
	if err != nil {
		return nil, refuse(CodeInvalidInput, "the project root cannot be resolved")
	}
	if len(files) == 0 || len(files) > composeMaxFiles {
		return nil, refuse(CodeUnsupportedDefinition, "dockerComposeFile names no file or too many files")
	}
	l := &composeLoader{root: root, canonical: canonical, docs: map[string]*composeDoc{}, allNames: map[string]bool{}, primary: service,
		in: in, sources: found, networksOf: map[string]map[string]bool{}, hasNetworkMode: map[string]bool{}, deviceServices: map[string]bool{}}
	c := &Compose{Root: root, Service: service, RunServices: runServices}
	var docs []*composeDoc
	seen := map[string]bool{}
	for _, file := range files {
		abs := resolveAgainst(configDir, file)
		if seen[abs] {
			return nil, refuse(CodeUnsupportedDefinition, "dockerComposeFile names a file twice: "+safeName(file))
		}
		seen[abs] = true
		doc, refusal := l.loadDoc(abs, false)
		if refusal != nil {
			return nil, refusal
		}
		docs = append(docs, doc)
		c.Files = append(c.Files, doc.rel)
		c.absFiles = append(c.absFiles, abs)
		for _, name := range doc.order {
			l.allNames[name] = true
		}
	}
	l.mainDocs = docs
	// LC-379: Compose resolves every path of these files against the folder of
	// the first one
	for _, doc := range docs {
		doc.dir = docs[0].dir
	}
	if len(l.allNames) > composeMaxServices {
		return nil, refuse(CodeUnsupportedDefinition, "the Compose files define more than 64 services")
	}
	if !l.allNames[service] {
		return nil, refuse(CodeUnsupportedDefinition, "the service of the definition is in no Compose file: "+safeName(service))
	}
	for name := range l.allNames {
		c.Services = append(c.Services, name)
	}
	sort.Strings(c.Services)
	for _, doc := range docs {
		for _, name := range doc.order {
			if refusal := l.analyze(doc, name, doc.services[name], name, nil); refusal != nil {
				return nil, refusal
			}
		}
	}
	l.classifyNetworks()
	l.siblingBinds()
	c.DeviceServices = sortedKeys(l.deviceServices)
	c.WorkingDir = docs[0].dir
	name, refusal := deriveProjectName(root, docs, in)
	if refusal != nil {
		return nil, refusal
	}
	c.ProjectName = name
	if version := docs[0].version; version != "" && !formVersionLine.MatchString(version) {
		l.written("the version line of the first Compose file", false)
	}
	if refusal := l.readPrimary(c, docs[0].dir); refusal != nil {
		return nil, refusal
	}
	for _, volume := range l.named {
		real := volume.name
		switch {
		case real != "":
		case volume.external:
			real = volume.key
		default:
			real = name + "_" + volume.key
		}
		l.sources.volume(real, volume.device)
	}
	c.Entries = l.entries
	input, refusal := l.inputFiles(c, docs)
	if refusal != nil {
		return nil, refusal
	}
	c.InputFiles = input
	l.characters(c, docs[0].dir)
	c.unwritable = l.unwritable
	return c, nil
}

// unreadExpression is the name and operator of `${NAME:?…}` and `${NAME:+…}`.
var unreadExpression = regexp.MustCompile(`\$\{([A-Za-z_][A-Za-z0-9_]{0,63})(:?[?+])`)

// dateLike is writtenValues.dateLike: `compose config` may write such a string
// without quotes, and the CLI then reads a date and not the string.
var dateLike = regexp.MustCompile(`^[0-9]{4}-[0-9]{1,2}-[0-9]{1,2}`)

// expression names the expression of a value of the primary service that is
// not read, never its word.
func (l *composeLoader) expression(member, text, why string) {
	if form := unreadExpression.FindStringSubmatch(text); why == whyExpression && form != nil && l.unwritable == nil {
		l.unwritable = refuse(CodeUnsupportedDefinition, "The "+member+" uses the expression ${"+
			form[1]+form[2]+"…}, which aibox does not read; write $NAME, ${NAME}, ${NAME:-word} or ${NAME-word}")
	}
}

// readPrimary keeps what LC-389 and LC-390 need of the primary service: its
// declarations, the Dockerfile and the values of the variables.
func (l *composeLoader) readPrimary(c *Compose, dir string) *refusal {
	c.values = composeValues{env: l.sources.env}
	// inputFiles has refused a .env outside the root
	for _, folder := range []string{dir, l.root} {
		env := filepath.Join(folder, ".env")
		if info, err := os.Stat(env); err == nil && info.Mode().IsRegular() {
			data, err := l.in.read(env, envFileBytesBound)
			if err != nil {
				return invalidFile(".env", "the file is not readable")
			}
			c.values.files = append(c.values.files, parseDotEnv(data))
		}
	}
	p := l.image
	// the image can reach the file of `up`, with and without a build
	if p.image != nil {
		image, why := c.values.written(*p.image)
		l.expression("image of the service "+visible(c.Service), *p.image, why)
		l.written("image of the service "+visible(c.Service), why == "" && formImage.MatchString(image) && !dateLike.MatchString(image))
	}
	if p.build && p.inline && l.unwritable == nil {
		l.unwritable = refuse(CodeUnsupportedDefinition, "The service "+visible(c.Service)+" declares build.dockerfile_inline; "+
			"the Dev Container CLI reads another file for the stage name that it writes into a Compose file")
	}
	if p.build {
		file := resolveAgainst(p.context, p.dockerfile)
		var data []byte
		err := os.ErrPermission
		if _, inside := insideRoot(l.root, file); inside {
			if _, confined := project.ConfinedRegularFile(l.canonical, file); confined == nil {
				data, err = l.readBounded(file)
			}
		}
		if _, absent := os.Stat(file); err == nil {
			p.file = data
			l.baseStage(c, p, data)
		} else if !errors.Is(absent, fs.ErrNotExist) && l.unwritable == nil {
			l.unwritable = refuse(CodeUnsupportedDefinition, "The Dockerfile of the service "+visible(c.Service)+" is not a file inside the project root that aibox can read, "+
				"so the stage name that the Dev Container CLI writes from it into a Compose file cannot be checked")
		}
	}
	if p.target != nil {
		target, why := c.values.evaluate(*p.target)
		l.written("build.target of the service "+visible(c.Service), why == "" && (target == "" || formTarget.MatchString(target) && !dateLike.MatchString(target)))
	}
	if p.user != nil {
		user, why := c.values.written(*p.user)
		l.expression("user of the service "+visible(c.Service), *p.user, why)
		l.written("user of the service "+visible(c.Service), why == "" && !dateLike.MatchString(user))
	}
	c.primary = p
	return nil
}

// baseStage holds the last FROM of the Dockerfile, as the CLI takes it, to
// the form of what it writes unquoted into the Compose file of its build.
func (l *composeLoader) baseStage(c *Compose, p primaryService, data []byte) {
	if why := p.baseStage(c.values, data); why != "" && l.unwritable == nil {
		l.unwritable = refuse(CodeUnsupportedDefinition, "The Dockerfile of the service "+visible(c.Service)+" is not accepted: "+why+
			"; the Dev Container CLI writes the stage name of its last FROM unquoted into a Compose file")
	}
}

// inputFiles is compose.inputSet.order (LC-332), without duplicates.
func (l *composeLoader) inputFiles(c *Compose, docs []*composeDoc) ([]string, *refusal) {
	var out []string
	seen := map[string]bool{}
	add := func(rel string) {
		rel = filepath.ToSlash(rel)
		if !seen[rel] {
			seen[rel] = true
			out = append(out, rel)
		}
	}
	for _, rel := range c.Files {
		add(rel)
	}
	for _, rel := range l.extends {
		add(rel)
	}
	// LC-332: the .env of the first file's directory, then that of the root.
	for _, dir := range []string{docs[0].dir, l.root} {
		env := filepath.Join(dir, ".env")
		if info, err := os.Stat(env); err == nil && info.Mode().IsRegular() {
			rel, inside := insideRoot(l.root, env)
			if !inside {
				return nil, invalidFile(".env", "the file is outside the project root")
			}
			add(rel)
		}
	}
	sortByService := func(list []serviceFiles) {
		sort.SliceStable(list, func(i, j int) bool { return list[i].service < list[j].service })
	}
	sortByService(l.envFiles)
	for _, entry := range l.envFiles {
		for _, rel := range entry.files {
			add(rel)
			c.EnvFiles = append(c.EnvFiles, filepath.ToSlash(rel))
		}
	}
	sortByService(l.buildFiles)
	for _, entry := range l.buildFiles {
		for _, rel := range entry.files {
			add(rel)
		}
	}
	return out, nil
}

// normalizeProjectName is the normalization of LC-336.
func normalizeProjectName(name string) string {
	return nameNormalizer.ReplaceAllString(strings.ToLower(name), "")
}

// readProjectNameFromEnv reads the first COMPOSE_PROJECT_NAME line of an .env
// file, if the file exists as a regular file.
func readProjectNameFromEnv(root, path string, in *inputs) (string, bool, *refusal) {
	info, err := os.Stat(path)
	if err != nil || !info.Mode().IsRegular() {
		return "", false, nil
	}
	if info.Size() > envFileBytesBound {
		return "", false, invalidFile(".env", "the file is beyond the bounds")
	}
	data, err := in.read(path, envFileBytesBound)
	if err != nil {
		return "", false, invalidFile(".env", "the file is not readable")
	}
	for _, line := range strings.Split(string(data), "\n") {
		match := projectNameLine.FindStringSubmatch(strings.TrimSuffix(line, "\r"))
		if match == nil {
			continue
		}
		value := strings.TrimSpace(match[1])
		if strings.Contains(value, "${") {
			rel, _ := insideRoot(root, path)
			return "", false, unsupported(filepath.ToSlash(rel), "", "COMPOSE_PROJECT_NAME", "the project name holds an interpolation")
		}
		return value, true, nil
	}
	return "", false, nil
}

// deriveProjectName is LC-336 (the pinned CLI 0.89.0: yp, Qg, cg). Step (1),
// that the child environment has no COMPOSE_PROJECT_NAME, is a property of the
// process runner, not of the files.
func deriveProjectName(root string, docs []*composeDoc, in *inputs) (string, *refusal) {
	first := docs[0]
	if value, found, refusal := readProjectNameFromEnv(root, filepath.Join(root, ".env"), in); refusal != nil {
		return "", refusal
	} else if found {
		if name := normalizeProjectName(value); name != "" {
			return name, nil
		}
	}
	if value, found, refusal := readProjectNameFromEnv(root, filepath.Join(first.dir, ".env"), in); refusal != nil {
		return "", refusal
	} else if found {
		if name := normalizeProjectName(value); name != "" {
			return name, nil
		}
	}
	for i := len(docs) - 1; i >= 0; i-- {
		if node := docs[i].root.get("name"); node != nil {
			if name := normalizeProjectName(node.text); name != "" {
				return name, nil
			}
		}
	}
	if name := normalizeProjectName(filepath.Base(first.dir)); name != "" && name != "devcontainer" {
		return name, nil
	}
	if first.dir == filepath.Join(root, ".devcontainer") {
		return normalizeProjectName(filepath.Base(root) + "_devcontainer"), nil
	}
	return normalizeProjectName(filepath.Base(first.dir)), nil
}

// MemberLabels reports whether the labels of a container are those of a
// member of this Compose environment (interfaces.json compose.memberLabels,
// LC-351): project, service of the input set, working directory, config files
// that begin with the declared files and continue only with the CLI override
// files outside the root, and no one-off flag.
func (c *Compose) MemberLabels(labels map[string]string) bool {
	if labels["com.docker.compose.project"] != c.ProjectName || labels["com.docker.compose.oneoff"] == "True" {
		return false
	}
	service := labels["com.docker.compose.service"]
	known := false
	for _, name := range c.Services {
		if name == service {
			known = true
		}
	}
	if !known || labels["com.docker.compose.project.working_dir"] != c.WorkingDir {
		return false
	}
	return c.ConfigFilesLabelOK(labels["com.docker.compose.project.config_files"])
}

// ConfigFilesLabelOK is the config_files rule of LC-351.
func (c *Compose) ConfigFilesLabelOK(label string) bool {
	entries := strings.Split(label, ",")
	if len(entries) < len(c.absFiles) {
		return false
	}
	for i, abs := range c.absFiles {
		if entries[i] != abs {
			return false
		}
	}
	for _, extra := range entries[len(c.absFiles):] {
		if _, inside := insideRoot(c.Root, extra); inside || !filepath.IsAbs(extra) || !extraConfigFile.MatchString(filepath.Base(extra)) {
			return false
		}
	}
	return true
}

// ProjectLabelIsPrimary reports whether the labels name the derived project
// and the primary service (LC-336, LC-349).
func (c *Compose) ProjectLabelIsPrimary(labels map[string]string) bool {
	return labels["com.docker.compose.project"] == c.ProjectName && labels["com.docker.compose.service"] == c.Service
}
