package migrate

import (
	_ "embed"
	"fmt"
	"regexp"
	"sort"
	"strings"
	"sync"
)

//go:embed data/v0-mapping.json
var mappingJSON []byte

//go:embed data/v0-derived.json
var derivedJSON []byte

//go:embed data/interfaces.json
var interfacesJSON []byte

//go:embed data/customization.schema.json
var customizationJSON []byte

//go:embed data/template-Dockerfile
var templateDockerfile string

//go:embed data/template-install-tools.sh
var templateInstallTools string

//go:embed data/template-gitignore
var templateGitignore string

//go:embed data/asound.conf
var asoundConf string

// Constants of the contract v0-migration@v1.
const (
	// Contract names the specification that this package implements.
	Contract = "v0-migration@v1"
	// V0Commit is the recorded commit of the v0 source that the catalogue was derived from.
	V0Commit = "7d5b9310d4448785498742d53f30759afda61573"
	// ObservedAt is the instant that the reference model gives the findings of the envelope; a real run uses its clock.
	ObservedAt  = "2026-12-20T12:00:00Z"
	registry    = "ghcr.io/projectious-work/aibox-features"
	supportedV0 = "0.35"
)

// Limits of MG-016 and interfaces.json `limits`.
const (
	limitSourceFileBytes = 1 << 20
	limitEnvironments    = 64
	limitFindings        = 1000
	limitOutputs         = 256
	limitManagedEntries  = 64
	limitEnvironmentFile = 4096
)

var uxFeatures = []string{"workspace/runtime", "workspace/terminal", "workspace/theme", "workspace/preview"}

// Steps of the apply (interfaces.json `steps`).
var Steps = []string{"lock", "revalidate", "record", "backup", "stage", "validate", "activate", "verify", "commit"}

var dispositions = []string{"converted", "kept", "manual", "dropped"}

// harnessIDs is the order of the v0 harness enumeration (AiHarness), the order that an ordered selection falls back to.
var harnessIDs = []string{"claude", "aider", "gemini", "cursor", "continue", "copilot", "codex", "openai", "opencode", "hermes", "tau", "mistral"}

// Row is one row of catalog/v0-mapping.json.
type Row struct {
	ID, Kind, Class, Path string
	Aliases               []string
	Disposition           string
	Raw                   *Obj
	// tool rows
	FeatureRef     string
	FixedOptions   *Obj
	VersionEnum    []string
	VersionDefault string
	HasVersionEnum bool
	Compat         string
	// theme rows
	To any
}

// Tool is one tool of a v0 addon recipe.
type Tool struct {
	Name           string
	DefaultEnabled bool
	DefaultVersion string
}

// Addon is one v0 addon recipe.
type Addon struct {
	Name     string
	Tools    []Tool
	Requires []string
	Groups   map[string]string
}

type tnode map[string]tnode

type catalogData struct {
	rows      []*Row
	byID      map[string]*Row
	themes    map[string]*Obj
	addons    map[string]*Addon
	trie      tnode
	findings  map[string]findingSpec
	classes   map[string][2]string
	custom    *schemaNode
	patName   *regexp.Regexp
	patValue  *regexp.Regexp
	cfgRows   []*Row
	lockPaths []string
}

type findingSpec struct{ class, remediation string }

var (
	catOnce sync.Once
	cat     *catalogData
	catErr  error
)

func catalog() *catalogData {
	catOnce.Do(func() { cat, catErr = loadCatalog() })
	if catErr != nil {
		panic("migrate: embedded catalogue is unusable: " + catErr.Error())
	}
	return cat
}

func asObj(v any) *Obj { o, _ := v.(*Obj); return o }

func strList(v any) []string {
	var out []string
	if l, ok := v.([]any); ok {
		for _, x := range l {
			if s, ok := x.(string); ok {
				out = append(out, s)
			}
		}
	}
	return out
}

func loadCatalog() (*catalogData, error) {
	c := &catalogData{byID: map[string]*Row{}, themes: map[string]*Obj{}, addons: map[string]*Addon{}, findings: map[string]findingSpec{}, classes: map[string][2]string{}}
	mv, err := parseJSON(mappingJSON)
	if err != nil {
		return nil, err
	}
	rows, _ := asObj(mv).M["rows"].([]any)
	for _, rv := range rows {
		o := asObj(rv)
		r := &Row{Raw: o}
		r.ID, _ = str(o.M["id"])
		r.Kind, _ = str(o.M["kind"])
		r.Class, _ = str(o.M["class"])
		r.Path, _ = str(o.M["path"])
		r.Disposition, _ = str(o.M["disposition"])
		r.Aliases = strList(o.M["aliases"])
		r.FeatureRef, _ = str(o.M["featureRef"])
		r.FixedOptions = asObj(o.M["fixedOptions"])
		if ve, ok := o.M["versionEnum"]; ok {
			r.VersionEnum = strList(ve)
			r.HasVersionEnum = len(r.VersionEnum) > 0
		}
		r.VersionDefault, _ = str(o.M["versionDefault"])
		r.Compat, _ = str(o.M["compat"])
		r.To = o.M["to"]
		c.rows = append(c.rows, r)
		c.byID[r.ID] = r
		if r.Kind == "theme" {
			c.themes[r.Path] = asObj(r.To)
		}
		if r.Kind == "cfg" {
			c.cfgRows = append(c.cfgRows, r)
		}
	}
	dv, err := parseJSON(derivedJSON)
	if err != nil {
		return nil, err
	}
	addons := asObj(asObj(dv).M["addons"])
	for _, name := range addons.Keys {
		ao := asObj(addons.M[name])
		a := &Addon{Name: name, Requires: strList(ao.M["requires"]), Groups: map[string]string{}}
		if g := asObj(ao.M["groups"]); g != nil {
			for _, k := range g.Keys {
				a.Groups[k], _ = str(g.M[k])
			}
		}
		tl, _ := ao.M["tools"].([]any)
		for _, t := range tl {
			ts := t.([]any)
			tool := Tool{}
			tool.Name, _ = str(ts[0])
			tool.DefaultEnabled, _ = ts[1].(bool)
			tool.DefaultVersion, _ = str(ts[2])
			a.Tools = append(a.Tools, tool)
		}
		c.addons[name] = a
	}
	iv, err := parseJSON(interfacesJSON)
	if err != nil {
		return nil, err
	}
	reg := asObj(asObj(iv).M["registry"])
	fs := asObj(reg.M["findings"])
	for _, k := range fs.Keys {
		fo := asObj(fs.M[k])
		cl, _ := str(fo.M["class"])
		rem, _ := str(fo.M["remediation"])
		c.findings[k] = findingSpec{cl, rem}
	}
	cs := asObj(reg.M["classes"])
	for _, k := range cs.Keys {
		co := asObj(cs.M[k])
		sev, _ := str(co.M["severity"])
		st, _ := str(co.M["status"])
		c.classes[k] = [2]string{sev, st}
	}
	sp := asObj(asObj(iv).M["secretPatterns"])
	ns, _ := str(sp.M["name"])
	vs, _ := str(sp.M["value"])
	if c.patName, err = regexp.Compile(ns); err != nil {
		return nil, fmt.Errorf("secretPatterns.name: %w", err)
	}
	if c.patValue, err = regexp.Compile(vs); err != nil {
		return nil, fmt.Errorf("secretPatterns.value: %w", err)
	}
	c.trie = buildTrie(c)
	cv, err := parseJSON(customizationJSON)
	if err != nil {
		return nil, err
	}
	c.custom = compileSchema(cv)
	return c, nil
}

func (t tnode) child(k string) tnode {
	if n, ok := t[k]; ok {
		return n
	}
	n := tnode{}
	t[k] = n
	return n
}

func buildTrie(c *catalogData) tnode {
	root := tnode{}
	for _, r := range c.cfgRows {
		node := root
		for _, tok := range strings.Split(strings.ReplaceAll(r.Path, "{group...}", "{group}"), ".") {
			tok = strings.ReplaceAll(tok, "[]", "")
			key := tok
			if strings.HasPrefix(tok, "{") {
				key = "*"
			}
			node = node.child(key)
		}
		for _, a := range r.Aliases {
			parent := root
			toks := strings.Split(r.Path, ".")
			for _, tok := range toks[:len(toks)-1] {
				tok = strings.ReplaceAll(tok, "[]", "")
				if strings.HasPrefix(tok, "{") {
					tok = "*"
				}
				parent = parent.child(tok)
			}
			parent.child(a)
		}
	}
	if h, ok := root["ai"]["harnesses"]; ok {
		if en, ok := h["enabled"]; ok {
			if _, has := h["enable"]; !has {
				h["enable"] = en // v0 `#[serde(alias = "enable")]`
			}
		}
	}
	if st, ok := root["customization"]["tmux"]["status"]; ok {
		if mp, ok := st["model_providers"]; ok {
			if _, has := st["model-providers"]; !has {
				st["model-providers"] = mp // the key that v0 itself writes
			}
		}
	}
	if _, ok := root["appearance"]; !ok {
		root["appearance"] = root["customization"]
	}
	if _, ok := root["process"]; !ok {
		root["process"] = tnode{"packages": tnode{}}
	}
	root.child("aibox").child("name")
	return root
}

// unknownKeys lists the dotted paths of keys that the catalogue does not know.
func unknownKeys(table *Obj, node tnode, prefix string) []string {
	var out []string
	if node == nil {
		node = catalog().trie
	}
	for _, k := range table.Keys {
		v := table.M[k]
		nxt, ok := node[k]
		if !ok {
			nxt, ok = node["*"]
		}
		p := k
		if prefix != "" {
			p = prefix + "." + k
		}
		if !ok {
			out = append(out, p)
			continue
		}
		switch x := v.(type) {
		case *Obj:
			if len(nxt) > 0 {
				out = append(out, unknownKeys(x, nxt, p)...)
			}
		case []any:
			if len(nxt) > 0 {
				for _, item := range x {
					if io, ok := item.(*Obj); ok {
						out = append(out, unknownKeys(io, nxt, p)...)
					}
				}
			}
		}
	}
	return out
}

// presentIDs are the ids of the configuration rows whose path is set in the files.
func presentIDs(cfg, local *Obj) []string {
	c := catalog()
	flat := map[string][]string{}
	var collect func(node any, toks []string)
	collect = func(node any, toks []string) {
		switch x := node.(type) {
		case *Obj:
			flat[strings.Join(toks, "\x00")] = append([]string(nil), toks...)
			for _, k := range x.Keys {
				collect(x.M[k], append(append([]string(nil), toks...), k))
			}
		case []any:
			hasObj := false
			for _, e := range x {
				if _, ok := e.(*Obj); ok {
					hasObj = true
				}
			}
			flat[strings.Join(toks, "\x00")] = append([]string(nil), toks...)
			if hasObj {
				for _, e := range x {
					if eo, ok := e.(*Obj); ok {
						collect(eo, append(append([]string(nil), toks...), "[]"))
					}
				}
			}
		default:
			flat[strings.Join(toks, "\x00")] = append([]string(nil), toks...)
		}
	}
	collect(cfg, nil)
	collect(O("local", local), nil)
	type pat struct {
		id string
		pt []string
	}
	var pats []pat
	for _, r := range c.cfgRows {
		var toks []string
		for _, t := range strings.Split(strings.ReplaceAll(r.Path, "{group...}", "{group}"), ".") {
			if strings.HasSuffix(t, "[]") {
				toks = append(toks, t[:len(t)-2], "[]")
			} else {
				toks = append(toks, t)
			}
		}
		pats = append(pats, pat{r.ID, toks})
		for _, a := range r.Aliases {
			pt := append(append([]string(nil), toks[:len(toks)-1]...), a)
			pats = append(pats, pat{r.ID, pt})
		}
	}
	ids := map[string]bool{}
	for _, fl := range flat {
		if len(fl) > 0 && fl[0] == "appearance" {
			fl = append([]string{"customization"}, fl[1:]...)
		}
		for _, p := range pats {
			if len(p.pt) > len(fl) {
				continue
			}
			ok := true
			for i, pp := range p.pt {
				if pp != fl[i] && !strings.HasPrefix(pp, "{") {
					ok = false
					break
				}
			}
			if !ok {
				continue
			}
			last := p.pt[len(p.pt)-1]
			if len(p.pt) == len(fl) || (strings.HasSuffix(p.id, "{enabled|version}") && strings.HasPrefix(last, "{")) {
				ids[p.id] = true
			} else if len(p.pt) < len(fl) && strings.HasPrefix(last, "{") && strings.Contains(p.id, "customization") {
				ids[p.id] = true
			}
		}
	}
	out := make([]string, 0, len(ids))
	for id := range ids {
		out = append(out, id)
	}
	sort.Strings(out)
	return out
}
