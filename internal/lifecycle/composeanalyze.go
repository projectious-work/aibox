package lifecycle

import (
	"os"
	"path/filepath"
	"sort"
	"strings"
	"unicode"
	"unicode/utf8"

	"github.com/projectious-work/aibox/internal/credentialdelivery"
)

const (
	classSensitive = "sensitive"
	classOrdinary  = "ordinary"
	notApplicable  = "not_applicable"
	formNone       = "none"
	formReference  = "variable_reference"
	formLiteral    = "literal"
)

// add records one entry of a service.
func (l *composeLoader) add(service, kind, class, form, target, access, key string) {
	l.entries = append(l.entries, Entry{Service: service})
	e := &l.entries[len(l.entries)-1]
	e.Kind, e.Class, e.SourceForm, e.Target, e.Access = kind, class, form, target, access
	e.Input = "/services/" + safeName(service) + "/" + key
}

func (l *composeLoader) addMount(service, mount, key string) {
	entry := credentialdelivery.MountEntry(mount)
	entry.Input = "/services/" + safeName(service) + "/" + key
	l.entries = append(l.entries, Entry{Service: service, CredentialEntry: entry})
}

// analyze inspects one service of one file under the entry name `as` (the
// service that declares it; for an extended base, the extending service).
func (l *composeLoader) analyze(doc *composeDoc, name string, svc *cnode, as string, chain []string) *refusal {
	id := doc.abs + "#" + name
	for _, seen := range chain {
		if seen == id {
			return unsupported(doc.rel, as, "extends", "the extends chain forms a cycle")
		}
	}
	chain = append(chain, id)
	for i, key := range svc.keys {
		value := svc.vals[i]
		known := inspectedServiceKeys[key] || ordinaryServiceKeys[key]
		if !known && !strings.HasPrefix(key, "x-") {
			return unsupported(doc.rel, as, key, "the key is in neither the inspected nor the ordinary list")
		}
		if composeVariableKeys[key] && unescapedDollar(value) {
			return unsupported(doc.rel, as, key, "the value holds a variable")
		}
		var refusal *refusal
		switch key {
		case "volumes":
			refusal = l.volumes(doc, as, value)
		case "privileged":
			refusal = l.privileged(doc, as, value)
		case "cap_add", "security_opt", "devices":
			if value.kind != cSeq {
				refusal = unsupported(doc.rel, as, key, "the value is not a list")
				break
			}
			for range value.items {
				l.add(as, "privileged", classSensitive, formNone, key, notApplicable, key)
			}
		case "network_mode", "pid", "ipc", "uts", "userns_mode":
			refusal = l.namespace(doc, as, key, value)
		case "environment":
			refusal = l.environment(doc, as, "environment", "container_env", value)
		case "env_file":
			refusal = l.envFile(doc, as, value)
		case "secrets", "configs":
			refusal = l.secretsAndConfigs(doc, as, key, value)
		case "extends":
			refusal = l.extend(doc, as, value, chain)
		case "build":
			refusal = l.build(doc, as, value)
		case "post_start", "pre_stop":
			refusal = l.hooks(doc, as, key, value)
		case "networks":
			l.useNetworks(as, value)
		case "deploy":
			l.deploy(as, value)
		case "profiles":
			if as == l.primary && value.kind == cSeq && len(value.items) > 0 {
				refusal = unsupported(doc.rel, as, key, "the primary service is inactive without a profile")
			}
		}
		if refusal != nil {
			return refusal
		}
	}
	// after the loop, so that what is extended is declared first
	if as == l.primary {
		l.image.declare(svc, doc.dir, l.sources.home)
	}
	return nil
}

// writtenBuild checks build.args of the primary service,
// which the CLI writes into the Compose file of its build.
func (l *composeLoader) writtenBuild(build *cnode) {
	if args := build.get("args"); args != nil {
		for i, name := range args.keys {
			l.written("build.args", formText.MatchString(name) && formText.MatchString(args.vals[i].text))
		}
		for _, entry := range args.items {
			l.written("build.args", formText.MatchString(entry.text))
		}
	}
}

func truthy(n *cnode) (value, ok bool) {
	if n == nil || n.null {
		return false, true
	}
	if n.kind != cScalar {
		return false, false
	}
	switch strings.ToLower(n.text) {
	case "true", "yes", "on", "y", "1":
		return true, true
	case "false", "no", "off", "n", "0", "":
		return false, true
	}
	return false, false
}

func (l *composeLoader) privileged(doc *composeDoc, service string, value *cnode) *refusal {
	on, ok := composeBoolean(value)
	if !ok {
		return unsupported(doc.rel, service, "privileged", "the value is not a boolean")
	}
	if on {
		l.add(service, "privileged", classSensitive, formNone, "privileged", notApplicable, "privileged")
	}
	return nil
}

func (l *composeLoader) namespace(doc *composeDoc, service, key string, value *cnode) *refusal {
	if value.kind != cScalar {
		return unsupported(doc.rel, service, key, "the value is not a string")
	}
	text := unescape(value.text)
	if key == "network_mode" && !value.null {
		l.hasNetworkMode[service] = true
	}
	switch {
	case text == "host" || strings.HasPrefix(text, "container:"):
	case strings.HasPrefix(text, "service:"):
		// service:<member> shares the namespace of a service of this environment.
		if l.allNames[strings.TrimPrefix(text, "service:")] {
			return nil
		}
	default:
		return nil
	}
	l.add(service, "host_namespace", classSensitive, formNone, key, notApplicable, key)
	return nil
}

// environment classifies a mapping or a list of environment entries.
func (l *composeLoader) environment(doc *composeDoc, service, key, kind string, value *cnode) *refusal {
	one := func(name string, v *cnode) {
		sensitive := v == nil || v.null // a host pass-through
		form := formLiteral
		if sensitive {
			form = formReference
		} else if strings.Contains(v.text, "${") {
			sensitive, form = true, formReference
		} else if credentialdelivery.ValueClass(name, v.text) == classSensitive {
			sensitive, form = true, credentialdelivery.ValueForm(v.text)
		}
		class := classOrdinary
		if sensitive {
			class = classSensitive
		}
		l.add(service, kind, class, form, name, notApplicable, key)
	}
	switch value.kind {
	case cMap:
		for i, name := range value.keys {
			if value.vals[i].kind != cScalar {
				return unsupported(doc.rel, service, key, "an entry is not a scalar")
			}
			one(name, value.vals[i])
		}
	case cSeq:
		for _, item := range value.items {
			if item.kind != cScalar || item.null {
				return unsupported(doc.rel, service, key, "an entry is not a string")
			}
			if name, text, found := strings.Cut(item.text, "="); found {
				one(name, &cnode{kind: cScalar, text: text, tag: "!!str"})
			} else {
				one(name, nil)
			}
		}
	default:
		if !value.null {
			return unsupported(doc.rel, service, key, "the value is not a mapping or a list")
		}
	}
	return nil
}

// resolve is the path of a Compose file as Compose resolves it: `~` is HOME.
func (l *composeLoader) resolve(dir, path string) string {
	if path == "~" || strings.HasPrefix(path, "~/") {
		return filepath.Join("/", l.sources.home, path[1:])
	}
	return resolveAgainst(dir, path)
}

// fileInput resolves a file named in a service against the declaring file
// and requires it inside the root.
func (l *composeLoader) fileInput(doc *composeDoc, service, key, path string, required bool) (string, *refusal) {
	abs := l.resolve(doc.dir, path)
	rel, inside := insideRoot(l.root, abs)
	if !inside || rel == "." {
		return "", invalidFile(filepath.Base(abs), "a file of "+key+" is outside the project root")
	}
	if _, err := os.Stat(abs); err != nil {
		if !required && os.IsNotExist(err) {
			return "", nil
		}
		return "", invalidFile(rel, "a file of "+key+" is absent or not readable")
	}
	return filepath.ToSlash(rel), nil
}

func (l *composeLoader) envFile(doc *composeDoc, service string, value *cnode) *refusal {
	var files []string
	collect := func(path string, required bool) *refusal {
		l.add(service, "container_env", classSensitive, credentialdelivery.PathForm(path), "env_file", notApplicable, "env_file")
		rel, refusal := l.fileInput(doc, service, "env_file", unescape(path), required)
		if refusal != nil {
			return refusal
		}
		if rel != "" {
			files = append(files, rel)
		}
		return nil
	}
	items := []*cnode{value}
	if value.kind == cSeq {
		items = value.items
	}
	for _, item := range items {
		var refusal *refusal
		switch {
		case item.isScalar():
			refusal = collect(item.text, true)
		case item.kind == cMap && item.get("path").isScalar():
			required := true
			if flag := item.get("required"); flag != nil {
				on, ok := truthy(flag)
				if !ok {
					return unsupported(doc.rel, service, "env_file", "required is not a boolean")
				}
				required = on
			}
			refusal = collect(item.get("path").text, required)
		default:
			return unsupported(doc.rel, service, "env_file", "an entry is not a path")
		}
		if refusal != nil {
			return refusal
		}
	}
	l.envFiles = append(l.envFiles, serviceFiles{service: service, files: files})
	return nil
}

func (l *composeLoader) secretsAndConfigs(doc *composeDoc, service, key string, value *cnode) *refusal {
	if value.kind != cSeq {
		return unsupported(doc.rel, service, key, "the value is not a list")
	}
	for _, item := range value.items {
		source := ""
		switch {
		case item.isScalar():
			source = item.text
		case item.kind == cMap && item.get("source").isScalar():
			source = item.get("source").text
		default:
			return unsupported(doc.rel, service, key, "an entry is not a name")
		}
		defs := l.topLevel(doc, key, source)
		if len(defs) == 0 {
			return unsupported(doc.rel, service, key, "the reference names no top-level definition in the Compose files")
		}
		// Compose merges the files; where several declare the name, the
		// stricter reading applies (LC-334: never ordinary by default).
		file, env := false, false
		for _, definition := range defs {
			file = file || definition.get("file") != nil
			env = env || definition.get("environment") != nil
		}
		for _, d := range l.definitionDocs(doc) {
			section := d.secrets
			if key == "configs" {
				section = d.configs
			}
			if section == nil {
				continue
			}
			if named := section.get(source).get("file"); named != nil {
				l.sources.bind(unescape(named.text), "", d.dir)
			}
		}
		switch {
		case file:
			l.add(service, "bind_mount", classSensitive, "relative_path", key, "read_only", key)
		case env:
			l.add(service, "container_env", classSensitive, formReference, key, notApplicable, key)
		default:
			l.add(service, "not_inspected", classSensitive, formNone, key, notApplicable, key)
		}
	}
	return nil
}

// volumes classifies the short and the long syntax of the volumes of a service.
func (l *composeLoader) volumes(doc *composeDoc, service string, value *cnode) *refusal {
	if value.kind != cSeq {
		return unsupported(doc.rel, service, "volumes", "the value is not a list")
	}
	for _, item := range value.items {
		switch {
		case item.isScalar():
			short := unescape(item.text)
			parts := strings.Split(short, ":")
			if !composeSplitsAt(short, parts) {
				return unsupported(doc.rel, service, "volumes", "Compose does not split this short syntax at each colon")
			}
			if len(parts) == 1 {
				l.addMount(service, "type=volume,target="+parts[0], "volumes")
				continue
			}
			options := ""
			if len(parts) > 2 {
				options = parts[2]
			}
			readOnly := false
			for _, option := range strings.Split(options, ",") {
				// the last of the two counts
				readOnly = option == "ro" || readOnly && option != "rw"
			}
			if refusal := l.mount(doc, service, "", parts[0], parts[1], readOnly); refusal != nil {
				return refusal
			}
		case item.kind == cMap:
			kind, source, target, readOnly := "", "", "", false
			for i, key := range item.keys {
				v := item.vals[i]
				switch key {
				case "type", "source", "target":
					if !v.isScalar() {
						l.addMount(service, "", "volumes")
						return nil
					}
					switch key {
					case "type":
						kind = unescape(v.text)
					case "source":
						source = unescape(v.text)
					default:
						target = unescape(v.text)
					}
				case "read_only":
					on, ok := truthy(v)
					if !ok {
						return unsupported(doc.rel, service, "volumes", "read_only is not a boolean")
					}
					readOnly = on
				case "bind", "volume", "tmpfs", "consistency", "image":
				default:
					return unsupported(doc.rel, service, "volumes", "a long-syntax member is not known")
				}
			}
			switch kind {
			case "bind", "volume":
				if refusal := l.mount(doc, service, kind, source, target, readOnly); refusal != nil {
					return refusal
				}
			case "tmpfs":
			default:
				l.add(service, "not_inspected", classSensitive, formNone, "volumes", notApplicable, "volumes")
			}
		default:
			return unsupported(doc.rel, service, "volumes", "an entry is not a string or a mapping")
		}
	}
	return nil
}

// composeResolvesDevice reports whether Compose resolves a relative device of
// the merged definitions: driver local, written out, with o exactly bind.
func composeResolvesDevice(definitions []*cnode) bool {
	driver, options := "", ""
	for _, definition := range definitions {
		if node := definition.get("driver"); node != nil {
			driver = unescape(node.text)
		}
		if node := definition.get("driver_opts").get("o"); node != nil {
			options = unescape(node.text)
		}
	}
	return driver == "local" && options == "bind"
}

// namesNoHostPath is the exception of relativeBind: the export of an nfs
// server, or tmpfs, mounted without bind.
func namesNoHostPath(definitions []*cnode, device string) bool {
	kind, options := "", ""
	for _, definition := range definitions {
		if node := definition.get("driver_opts").get("type"); node != nil {
			kind = unescape(node.text)
		}
		if node := definition.get("driver_opts").get("o"); node != nil {
			options = unescape(node.text)
		}
	}
	for _, option := range strings.Split(options, ",") {
		if option == "bind" || option == "rbind" {
			return false
		}
	}
	return (kind == "nfs" || kind == "nfs4") && strings.HasPrefix(device, ":/") || kind == "tmpfs" && device == "tmpfs"
}

// composeSplitsAt is compose.shortVolume (LC-380): false where Compose reads
// the value otherwise than as at most three fields between colons. A single
// letter before a colon is a Windows drive for it.
func composeSplitsAt(value string, fields []string) bool {
	if len(fields) > 3 {
		return false
	}
	// Compose splits at no colon while a ${ is open
	open := 0
	for i := 0; i < len(value); i++ {
		switch {
		case strings.HasPrefix(value[i:], "${"):
			open++
		case value[i] == '}' && open > 0:
			open--
		case value[i] == ':' && open > 0:
			return false
		}
	}
	if open > 0 {
		return false
	}
	for i, field := range fields {
		letter, size := utf8.DecodeRuneInString(field)
		if field == "" || i < len(fields)-1 && size == len(field) && unicode.IsLetter(letter) {
			return false
		}
	}
	return true
}

// mount synthesizes the mount string of one volume and classifies it with
// mountRules of credential-transfer@v3 (compose.classification.map and
// relativeBind). kind is empty for the short syntax.
func (l *composeLoader) mount(doc *composeDoc, service, kind, source, target string, readOnly bool) *refusal {
	if kind == "" {
		kind = "volume"
		if strings.HasPrefix(source, "/") || strings.HasPrefix(source, ".") || strings.HasPrefix(source, "~") {
			kind = "bind"
		}
	}
	suffix := ""
	if readOnly {
		suffix = ",readonly"
	}
	if kind == "volume" {
		extra := ""
		if foreignHomeVolume(source, l.canonical) {
			extra = ",volume-opt=disguised"
		}
		defs := l.topLevel(doc, "volumes", source)
		resolved := composeResolvesDevice(defs)
		if source != "" && len(defs) == 0 {
			return unsupported(doc.rel, service, "volumes", "a named volume has no top-level definition in the Compose files")
		}
		named := namedVolume{key: source}
		for _, definition := range defs {
			if options := definition.get("driver_opts"); options != nil {
				if device := options.get("device"); device != nil {
					if path := unescape(device.text); path != "" {
						if !filepath.IsAbs(path) && !namesNoHostPath(defs, path) {
							if !resolved {
								return unsupported(doc.rel, service, "volumes", "a volume binds a relative device, which Compose resolves only for driver local with o bind")
							}
							path = l.resolve(l.mainDocs[0].dir, path)
						}
						l.sources.devices = append(l.sources.devices, path)
						named.device = path
					}
				}
			}
			if name := definition.get("name"); name != nil {
				named.name = unescape(name.text)
			}
			if external := definition.get("external"); external != nil {
				on, _ := composeBoolean(external)
				named.external = on || external.kind == cMap
				if name := external.get("name"); name != nil {
					named.name = unescape(name.text)
				}
			}
			if disguisedVolume(definition) {
				extra = ",volume-opt=disguised"
			}
		}
		spec := "type=volume,"
		if source != "" {
			spec += "source=" + source + ","
		}
		l.addMount(service, spec+"target="+target+suffix+extra, "volumes")
		if source != "" {
			l.named = append(l.named, named)
		}
		return nil
	}
	written := source
	l.sources.bind(written, target, doc.dir)
	abs := ""
	if !strings.HasPrefix(source, "~") {
		abs = resolveAgainst(doc.dir, source)
		if rel, inside := insideRoot(l.root, abs); inside {
			// LC-335, LC-072: a symbolic link that resolves outside the root is
			// rejected before the lexical rule is applied.
			if real, err := filepath.EvalSymlinks(abs); err == nil {
				if _, resolvedInside := insideRoot(l.canonical, real); !resolvedInside {
					return refuse(CodeInvalidInput, "a bind source resolves outside the project root")
				}
			}
			source = "${localWorkspaceFolder}"
			if rel != "." {
				source += "/" + filepath.ToSlash(rel)
			}
		} else {
			source = abs
		}
	}
	l.addMount(service, "type=bind,source="+source+",target="+target+suffix, "volumes")
	if abs != "" {
		l.binds = append(l.binds, composeBind{service: service, abs: abs, readOnly: readOnly, entry: len(l.entries) - 1})
	}
	return nil
}

// topLevel returns every definition of a top-level volume, secret or config
// (key volumes, secrets or configs) in the Compose files of the definition and
// in the file that holds the service (an extended base), in override order.
func (l *composeLoader) topLevel(doc *composeDoc, key, name string) []*cnode {
	docs := append([]*composeDoc{}, l.mainDocs...)
	inMain := false
	for _, d := range docs {
		inMain = inMain || d == doc
	}
	if !inMain {
		docs = append(docs, doc)
	}
	var out []*cnode
	for _, d := range docs {
		section := d.volumes
		switch key {
		case "secrets":
			section = d.secrets
		case "configs":
			section = d.configs
		}
		if section == nil || section.kind != cMap {
			continue
		}
		for i, k := range section.keys {
			if k == name {
				out = append(out, section.vals[i])
			}
		}
	}
	return out
}

// disguisedVolume is a top-level volume with a driver other than local or
// with driver options, which can bind a host path under a volume name.
func disguisedVolume(definition *cnode) bool {
	if definition == nil || definition.kind != cMap {
		return false
	}
	if definition.get("driver_opts") != nil {
		return true
	}
	// a volume with a name: names any volume of the engine too (reading B3 of
	// environment-lifecycle@v2)
	if definition.get("name") != nil {
		return true
	}
	// an external volume names any volume of the engine, for example the home
	// volume of another environment; the contract is silent on it, so it is
	// classified like a disguised volume
	if external := definition.get("external"); external != nil {
		if on, ok := truthy(external); on || !ok {
			return true
		}
	}
	driver := definition.get("driver")
	return driver != nil && driver.text != "" && driver.text != "local"
}

func (l *composeLoader) extend(doc *composeDoc, service string, value *cnode, chain []string) *refusal {
	if value.kind != cMap || !value.get("service").isScalar() {
		return unsupported(doc.rel, service, "extends", "the value is not a mapping with a service")
	}
	for _, key := range value.keys {
		if key != "service" && key != "file" {
			return unsupported(doc.rel, service, "extends", "an extends member is not known")
		}
	}
	base := doc
	if file := value.get("file"); file != nil {
		if !file.isScalar() {
			return unsupported(doc.rel, service, "extends", "file is not a string")
		}
		loaded, refusal := l.loadDoc(l.resolve(doc.dir, file.text), true)
		if refusal != nil {
			return unsupported(doc.rel, service, "extends", "the file is outside the root, absent, not readable, beyond the bounds or not inspectable")
		}
		// the content of an extended file is resolved against its own folder,
		// also where dockerComposeFile names the file too (LC-379)
		own := *loaded
		own.dir = filepath.Dir(own.abs)
		base = &own
		l.extends = append(l.extends, base.rel)
	}
	node, found := base.services[value.get("service").text]
	if !found {
		return unsupported(doc.rel, service, "extends", "the extended service is absent")
	}
	return l.analyze(base, value.get("service").text, node, service, chain)
}

// contextPath checks that a build context or additional context is a path
// inside the root and returns its absolute path.
func (l *composeLoader) contextPath(doc *composeDoc, service, key, value string) (string, *refusal) {
	if strings.Contains(value, "${") || strings.Contains(value, "://") || strings.HasPrefix(value, "git@") ||
		strings.HasPrefix(value, "github.com/") || strings.Contains(value, ":") && !filepath.IsAbs(value) && !strings.HasPrefix(value, ".") {
		return "", unsupported(doc.rel, service, key, "the value is not a path inside the root")
	}
	abs := l.resolve(doc.dir, value)
	if _, inside := insideRoot(l.root, abs); !inside {
		return "", unsupported(doc.rel, service, key, "the value is not a path inside the root")
	}
	return abs, nil
}

func (l *composeLoader) build(doc *composeDoc, service string, value *cnode) *refusal {
	if value.isScalar() {
		value = &cnode{kind: cMap, keys: []string{"context"}, vals: []*cnode{value}}
	}
	if value.kind != cMap {
		return unsupported(doc.rel, service, "build", "the value is not a path or a mapping")
	}
	for i, key := range value.keys {
		if composeVariableBuildKeys[key] && unescapedDollar(value.vals[i]) {
			return unsupported(doc.rel, service, "build."+key, "the value holds a variable")
		}
	}
	if service == l.primary {
		l.writtenBuild(value)
	}
	context, dockerfile, inline := ".", "Dockerfile", false
	for i, key := range value.keys {
		v := value.vals[i]
		if !inspectedBuildKeys[key] && !ordinaryBuildKeys[key] {
			return unsupported(doc.rel, service, "build."+key, "the key is not allowed (build.cache_to and unknown keys are refused)")
		}
		switch key {
		case "context":
			if !v.isScalar() {
				return unsupported(doc.rel, service, "build.context", "the value is not a path")
			}
			context = unescape(v.text)
		case "dockerfile":
			if !v.isScalar() {
				return unsupported(doc.rel, service, "build.dockerfile", "the value is not a path")
			}
			dockerfile = unescape(v.text)
		case "dockerfile_inline":
			inline = true
		case "args":
			if refusal := l.environment(doc, service, "build.args", "build_arg", v); refusal != nil {
				return refusal
			}
		case "cache_from":
			l.cacheFrom(service, v)
		case "secrets", "ssh":
			if !v.null && v.kind == cScalar {
				return unsupported(doc.rel, service, "build."+key, "the value is not a list or a mapping")
			}
			l.buildSecretSources(doc, service, key, v)
			count := len(v.items) + len(v.keys)
			for n := 0; n < count; n++ {
				l.add(service, "build_secret", classSensitive, formNone, "build."+key, notApplicable, "build/"+key)
			}
		case "additional_contexts":
			var values []string
			switch v.kind {
			case cMap:
				for _, entry := range v.vals {
					values = append(values, entry.text)
				}
			case cSeq:
				for _, entry := range v.items {
					_, text, _ := strings.Cut(entry.text, "=")
					values = append(values, text)
				}
			}
			for _, text := range values {
				abs, refusal := l.contextPath(doc, service, "build.additional_contexts", unescape(text))
				if refusal != nil {
					return refusal
				}
				l.pathSource(abs)
			}
		case "network":
			if v.isScalar() && (v.text == "host" || strings.Contains(v.text, "${")) {
				l.add(service, "host_namespace", classSensitive, formNone, "build.network", notApplicable, "build/network")
			}
		case "privileged":
			if on, ok := composeBoolean(v); !ok {
				return unsupported(doc.rel, service, "build.privileged", "the value is not a boolean")
			} else if on {
				l.add(service, "privileged", classSensitive, formNone, "build.privileged", notApplicable, "build/privileged")
			}
		case "entitlements":
			for range v.items {
				l.add(service, "privileged", classSensitive, formNone, "build.entitlements", notApplicable, "build/entitlements")
			}
		}
	}
	contextDir, refusal := l.contextPath(doc, service, "build.context", context)
	if refusal != nil {
		return refusal
	}
	l.pathSource(contextDir)
	var files []string
	if !inline {
		abs := resolveAgainst(contextDir, dockerfile)
		rel, inside := insideRoot(l.root, abs)
		if !inside {
			return unsupported(doc.rel, service, "build.dockerfile", "the value is not a path inside the root")
		}
		l.pathSource(abs)
		if info, err := os.Stat(abs); err != nil || !info.Mode().IsRegular() {
			return invalidFile(rel, "the Dockerfile is absent or not a regular file")
		}
		files = append(files, filepath.ToSlash(rel))
	}
	listed, refusal := contextFiles(l.root, contextDir)
	if refusal != nil {
		return refusal
	}
	l.buildFiles = append(l.buildFiles, serviceFiles{service: service, files: append(files, listed...)})
	return nil
}

// contextFiles lists the files directly inside a build context directory
// (not recursive), relative to the root and sorted by name.
func contextFiles(root, dir string) ([]string, *refusal) {
	entries, err := os.ReadDir(dir)
	if err != nil {
		return nil, invalidFile(filepath.Base(dir), "the build context is absent or not readable")
	}
	var out []string
	for _, entry := range entries {
		info, err := os.Stat(filepath.Join(dir, entry.Name()))
		if err != nil || !info.Mode().IsRegular() {
			continue
		}
		rel, _ := insideRoot(root, filepath.Join(dir, entry.Name()))
		out = append(out, filepath.ToSlash(rel))
	}
	sort.Strings(out)
	return out, nil
}

// foreignHomeVolume is true for a volume source of the form of a home volume
// name (aibox-home- and 52 characters) that is not the home volume that this environment computes (reading B3 of
// environment-lifecycle@v2): it can be the home volume of another
// environment.
func foreignHomeVolume(source, canonicalRoot string) bool {
	// only a well-formed home volume name can be the volume of an environment;
	// the v1 fixtures use aibox-home-lc, which no environment computes
	if !homeVolumePattern.MatchString(source) {
		return false
	}
	config := filepath.Join(canonicalRoot, filepath.FromSlash(ConfigRelPath))
	return source != HomeVolumeName(canonicalRoot, config)
}
