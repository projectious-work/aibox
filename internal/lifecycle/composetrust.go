package lifecycle

import (
	"path/filepath"
	"regexp"
	"strings"

	"github.com/projectious-work/aibox/internal/credentialdelivery"
)

// unescapedDollar is variables.escape: a `$` that is not part of a `$$` pair,
// read from left to right, in any value of a node.
func unescapedDollar(n *cnode) bool {
	if n == nil {
		return false
	}
	if strings.Contains(strings.ReplaceAll(n.text, "$$", ""), "$") {
		return true
	}
	for _, v := range n.vals {
		if unescapedDollar(v) {
			return true
		}
	}
	for _, v := range n.items {
		if unescapedDollar(v) {
			return true
		}
	}
	return false
}

func unescape(text string) string { return strings.ReplaceAll(text, "$$", "$") }

// composeVariableKeys are variables.composeKeys of a service and of build.
var (
	composeVariableKeys = set("volumes", "devices", "env_file", "network_mode", "pid", "ipc", "uts", "userns_mode", "cap_add",
		"security_opt", "privileged", "extends", "post_start", "pre_stop")
	composeVariableBuildKeys = set("context", "dockerfile", "additional_contexts", "cache_from", "network", "secrets", "ssh",
		"privileged", "entitlements")
)

// topLevelVariables applies variables.composeKeys.topLevel to one file.
func topLevelVariables(doc *composeDoc) *refusal {
	bad := func(key string) *refusal { return unsupported(doc.rel, "", key, "the value holds a variable") }
	for key, section := range map[string]*cnode{"volumes": doc.volumes, "secrets": doc.secrets, "configs": doc.configs} {
		if section == nil {
			continue
		}
		for _, definition := range section.vals {
			if unescapedDollar(definition.get("file")) || unescapedDollar(definition.get("driver_opts")) {
				return bad(key)
			}
		}
	}
	if doc.networks != nil {
		for _, definition := range doc.networks.vals {
			if unescapedDollar(definition.get("name")) || unescapedDollar(definition.get("external")) ||
				unescapedDollar(definition.get("external.name")) {
				return bad("networks")
			}
		}
	}
	return nil
}

// composeBoolean reads privileged as Compose does (compose.buildKeys.privileged).
func composeBoolean(n *cnode) (value, ok bool) {
	if n == nil || n.kind != cScalar || n.null {
		return false, false
	}
	switch strings.ToLower(n.text) {
	case "true", "y", "yes", "on":
		return true, true
	case "false", "n", "no", "off":
		return false, true
	}
	return false, false
}

// hooks classifies post_start and pre_stop.
func (l *composeLoader) hooks(doc *composeDoc, service, key string, value *cnode) *refusal {
	if value.null {
		return nil
	}
	if value.kind != cSeq {
		return unsupported(doc.rel, service, key, "the value is not a list")
	}
	for _, item := range value.items {
		if item.kind != cMap {
			return unsupported(doc.rel, service, key, "an element is not a mapping")
		}
		if privileged := item.get("privileged"); privileged != nil {
			if on, ok := composeBoolean(privileged); !ok || on {
				l.add(service, "privileged", classSensitive, formNone, key, notApplicable, key)
			}
		}
	}
	return nil
}

// deploy notes a device reservation of a service.
func (l *composeLoader) deploy(service string, value *cnode) {
	devices := value.get("resources").get("reservations").get("devices")
	if devices != nil && !devices.null && (devices.kind != cSeq || len(devices.items) > 0) {
		l.deviceServices[service] = true
	}
}

// useNetworks records the networks that a service names.
func (l *composeLoader) useNetworks(service string, value *cnode) {
	if l.networksOf[service] == nil {
		l.networksOf[service] = map[string]bool{}
	}
	for _, key := range value.keys {
		l.networksOf[service][key] = true
	}
	for _, item := range value.items {
		if item.kind == cScalar {
			l.networksOf[service][item.text] = true
		}
	}
}

var (
	hexName = regexp.MustCompile(`^[0-9a-fA-F]+$`)
	fullID  = regexp.MustCompile(`^[0-9a-fA-F]{64}$`)
)

// networkClass is the kind that a network key gives: host_namespace,
// unrecognized or "" (compose.classification, top-level networks).
func (l *composeLoader) networkClass(key string, docs []*composeDoc) string {
	external := false
	var names []string
	for _, doc := range docs {
		if doc.networks == nil {
			continue
		}
		definition := doc.networks.get(key)
		if definition == nil {
			continue
		}
		if name := definition.get("name"); name != nil {
			names = append(names, unescape(name.text))
		}
		if ext := definition.get("external"); ext != nil {
			if on, ok := composeBoolean(ext); ok && on || ext.kind == cMap {
				external = true
			}
			if name := ext.get("name"); name != nil {
				names = append(names, unescape(name.text))
			}
		}
		if name := definition.get("external.name"); name != nil {
			names = append(names, unescape(name.text))
		}
	}
	if external {
		names = append(names, key)
	}
	for _, name := range names {
		if name == "host" || strings.HasPrefix(name, "container:") {
			return "host_namespace"
		}
	}
	for _, name := range names {
		if external && hexName.MatchString(name) || fullID.MatchString(name) {
			return "unrecognized"
		}
	}
	return ""
}

// classifyNetworks adds one entry for each service that uses a network that
// joins the host or another container.
func (l *composeLoader) classifyNetworks() {
	docs := make([]*composeDoc, 0, len(l.docs))
	for _, path := range sortedKeys(l.docs) {
		docs = append(docs, l.docs[path])
	}
	for _, service := range sortedKeys(l.allNames) {
		used := l.networksOf[service]
		if len(used) == 0 && !l.hasNetworkMode[service] {
			used = map[string]bool{"default": true}
		}
		kind := ""
		for _, key := range sortedKeys(used) {
			if class := l.networkClass(key, docs); class == "host_namespace" || kind == "" {
				kind = class
			}
		}
		if kind != "" {
			l.add(service, kind, classSensitive, formNone, "networks", notApplicable, "networks")
		}
	}
}

// composeBind is one bind source of a service.
type composeBind struct {
	service  string
	abs      string
	readOnly bool
	entry    int // index of its classification entry
}

// siblingBinds marks a bind source below the root that another service can
// write through a mount of an ancestor (LC-367).
func (l *composeLoader) siblingBinds() {
	for _, bind := range l.binds {
		if rel, inside := insideRoot(l.root, bind.abs); !inside || rel == "." {
			continue
		}
		for _, other := range l.binds {
			if other.service != bind.service && !other.readOnly && other.abs != bind.abs && within(other.abs, bind.abs) {
				l.entries[bind.entry].Class = classSensitive
			}
		}
	}
}

// buildSecretSources records the sources of build.secrets and build.ssh
// (buildSources).
func (l *composeLoader) buildSecretSources(doc *composeDoc, service, key string, value *cnode) {
	add := func(base, path string) {
		if path != "" {
			l.sources.list = append(l.sources.list, hostSource{path: unescape(path), base: base, build: true})
		}
	}
	if key == "ssh" {
		one := func(text string) {
			if _, paths, found := strings.Cut(text, "="); found {
				for _, path := range strings.Split(paths, ",") {
					add(doc.dir, path)
				}
			}
		}
		for _, item := range value.items {
			one(item.text)
		}
		for i, id := range value.keys {
			if !value.vals[i].null {
				one(id + "=" + value.vals[i].text)
			}
		}
		return
	}
	for _, item := range value.items {
		name := item.text
		if item.kind == cMap && item.get("source") != nil {
			name = item.get("source").text
		}
		for _, d := range l.definitionDocs(doc) {
			if d.secrets != nil {
				if file := d.secrets.get(name).get("file"); file != nil {
					add(d.dir, file.text)
				}
			}
		}
	}
}

// definitionDocs are the files whose top-level definitions apply to a service
// of doc.
func (l *composeLoader) definitionDocs(doc *composeDoc) []*composeDoc {
	docs := append([]*composeDoc{}, l.mainDocs...)
	for _, d := range docs {
		if d == doc {
			return docs
		}
	}
	return append(docs, doc)
}

// cacheFrom applies the image reference rule to build.cache_from.
func (l *composeLoader) cacheFrom(service string, value *cnode) {
	items := []*cnode{value}
	if value.kind == cSeq {
		items = value.items
	}
	for _, item := range items {
		if value.null || item.kind == cScalar && !item.null && credentialdelivery.ImageReference(unescape(item.text)) {
			continue
		}
		l.add(service, "privileged", classSensitive, formNone, "cacheFrom", notApplicable, "build/cache_from")
	}
}

// pathSource records a path that only the link rule applies to.
func (l *composeLoader) pathSource(abs string) {
	l.sources.list = append(l.sources.list, hostSource{path: filepath.Clean(abs), linksOnly: true})
}
