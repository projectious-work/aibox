package migrate

import (
	"fmt"
	"path"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"unicode/utf8"
)

// pyStr is Python str() for the value kinds of a TOML document.
func pyStr(v any) string {
	switch x := v.(type) {
	case nil:
		return "None"
	case bool:
		if x {
			return "True"
		}
		return "False"
	case string:
		return x
	case int:
		return strconv.Itoa(x)
	case float64:
		var sb strings.Builder
		writeFloat(&sb, x)
		return sb.String()
	}
	return Canon(v)
}

func toValidUTF8(b []byte) string {
	if utf8.Valid(b) {
		return string(b)
	}
	var sb strings.Builder
	for len(b) > 0 {
		r, n := utf8.DecodeRune(b)
		if r == utf8.RuneError && n == 1 {
			sb.WriteString("\uFFFD")
		} else {
			sb.WriteRune(r)
		}
		b = b[n:]
	}
	return sb.String()
}

func utf8Valid(b []byte) bool { return utf8.Valid(b) }

func contains(l []string, s string) bool {
	for _, x := range l {
		if x == s {
			return true
		}
	}
	return false
}

func removeStr(l []string, s string) []string {
	out := l[:0:0]
	for _, x := range l {
		if x != s {
			out = append(out, x)
		}
	}
	return out
}

func asList(v any) []any { l, _ := v.([]any); return l }

// objOr returns the object or an empty one (Python `x or {}` for a table).
func objOr(v any) *Obj {
	if o, ok := v.(*Obj); ok && o != nil {
		return o
	}
	return NewObj()
}

// ---------------------------------------------------------------- the effective v0 configuration

// harnessDetail is the detailed entry of a harness: the keys that were set (v0 accepts a list of tables and a table of tables).
type harnessDetail = *Obj

// effective is the configuration after the v0 loader: aliases resolved, defaults applied, legacy sections folded in.
type effective struct {
	name          string
	user          string
	hostname      string
	env           *Obj
	volumes       []any
	keepalive     bool
	postCreate    any
	paths         map[string]string
	thresholds    *Obj
	customization *Obj
	harnesses     []string
	harnessDetail map[string]harnessDetail
	harnessOrder  []string
	audio         *Obj
	mcpServers    []any
	imageVersion  string
	// composeElsewhere: the Compose file of v0 is not in .devcontainer, the base of relative mount sources.
	composeElsewhere bool
	addons           *Obj
	latex            *Obj
	cfg              *Obj
}

// aliasValue follows v0: a value equal to its default counts as not set, and two spellings that are set to different
// values are a conflict (chapter 19).
func aliasValue(cfg *Obj, paths []string, def any, fs *[]Finding, label string) any {
	type pv struct {
		p string
		v any
	}
	var vals []pv
	for _, p := range paths {
		v, ok := getPath(cfg, p)
		if ok && v != nil && !jsonEqual(v, def) {
			vals = append(vals, pv{p, v})
		}
	}
	seen := map[string]bool{}
	for _, x := range vals {
		seen[Canon(x.v)] = true
	}
	if len(seen) > 1 {
		parts := []string{}
		for _, x := range vals[1:] {
			parts = append(parts, x.p)
		}
		*fs = append(*fs, newFinding("conflicting_alias", label, vals[0].p+" | "+strings.Join(parts, " | "), "plan", ""))
	}
	if len(vals) > 0 {
		return vals[0].v
	}
	return def
}

func mapHarness(h string) string {
	if h == "openai" {
		return "codex"
	}
	return h
}

func harnessState(cfg *Obj, fs *[]Finding) ([]string, map[string]harnessDetail, []string) {
	ai := objOr(cfg.M["ai"])
	legacy := asList(ai.M["providers"])
	raw, hasRaw := ai.M["harnesses"]
	if hasRaw && len(legacy) > 0 && !jsonEqual(raw, legacy) {
		*fs = append(*fs, newFinding("conflicting_alias", "harness list", "ai.harnesses | ai.providers", "plan", ""))
	}
	var list []any
	switch {
	case !hasRaw && !cfg.Has("ai"):
		list = []any{"claude"}
	case !hasRaw:
		list = legacy
	default:
		list, _ = raw.([]any)
	}
	var harnesses []string
	detail := map[string]harnessDetail{}
	for _, e := range list {
		switch x := e.(type) {
		case string:
			h := mapHarness(x)
			if !contains(harnesses, h) {
				harnesses = append(harnesses, h)
			}
		case *Obj:
			hv, _ := x.M["harness"].(string)
			h := mapHarness(hv)
			en, ok := x.M["enabled"]
			if !ok {
				en = x.M["enable"]
			}
			if !truthy(en) {
				en = false
			}
			ver := x.M["version"]
			if !truthy(ver) {
				ver = nil
			}
			detail[h] = O("enabled", en, "install", truthy(x.M["install"]), "version", ver)
			if truthy(en) && !contains(harnesses, h) {
				harnesses = append(harnesses, h)
			}
		}
	}
	tbl := objOr(ai.M["harness"])
	for _, k := range tbl.Keys {
		v := objOr(tbl.M[k])
		h := mapHarness(k)
		d, ok := detail[h]
		if !ok {
			d = NewObj()
			detail[h] = d
		}
		for _, f := range []string{"enabled", "install", "version"} {
			if v.Has(f) {
				d.Set(f, v.M[f])
			}
		}
		d.SetDefault("install", false)
		en, hasEn := v.M["enabled"]
		switch {
		case hasEn && en == true && !contains(harnesses, h):
			harnesses = append(harnesses, h)
		case hasEn && en == false && contains(harnesses, h):
			harnesses = removeStr(harnesses, h)
		case !hasEn && !contains(harnesses, h) && (v.Has("install") || truthy(v.M["version"])):
			harnesses = append(harnesses, h)
		}
	}
	var order []string
	for _, x := range asList(ai.M["harness_order"]) {
		if s, ok := x.(string); ok {
			order = append(order, mapHarness(s))
		}
	}
	if len(harnesses) > 1 && len(order) > 0 {
		var ordered []string
		for _, h := range order {
			if contains(harnesses, h) {
				ordered = append(ordered, h)
			}
		}
		for _, h := range harnessIDs {
			if contains(harnesses, h) && !contains(ordered, h) {
				ordered = append(ordered, h)
			}
		}
		harnesses = ordered
	}
	return harnesses, detail, order
}

func strOr(v any, def string) string {
	if s, ok := v.(string); ok {
		return s
	}
	return def
}

// resolve builds the effective configuration (the v0 loader's view).
func resolve(cfg *Obj, fs *[]Finding) *effective {
	e := &effective{cfg: cfg}
	name := aliasValue(cfg, []string{"aibox.project_name", "aibox.name", "metadata.name", "metadata.project_name"}, "", fs, "project name")
	if truthy(name) {
		e.name = pyStr(name)
	} else {
		e.name = pyStr(getOr(cfg, "container.name", "aibox"))
	}
	e.user = pyStr(getOr(cfg, "container.user", "aibox"))
	e.hostname = pyStr(getOr(cfg, "container.hostname", "aibox"))
	e.env = clone(objOr(getOr(cfg, "container.environment", nil))).(*Obj)
	e.volumes = asList(clone(getOr(cfg, "container.extra_volumes", []any{})))
	e.keepalive = truthy(aliasValue(cfg, []string{"container.lifecycle.keepalive", "container.keepalive"}, false, fs, "keepalive"))
	e.postCreate = aliasValue(cfg, []string{"container.lifecycle.post_create_command", "container.post_create_command"}, nil, fs, "post create command")
	e.paths = map[string]string{
		"devcontainer_json":       pyStr(getOr(cfg, "container.paths.devcontainer_json", ".devcontainer/devcontainer.json")),
		"dockerfile":              pyStr(getOr(cfg, "container.paths.dockerfile", ".devcontainer/Dockerfile")),
		"docker_compose_override": pyStr(getOr(cfg, "container.paths.docker_compose_override", ".devcontainer/docker-compose.override.yml")),
		"dockerfile_local":        pyStr(getOr(cfg, "container.paths.dockerfile_local", ".devcontainer/Dockerfile.local")),
		"local_env":               pyStr(getOr(cfg, "container.paths.local_env", ".aibox-local.env")),
	}
	e.composeElsewhere = path.Dir(path.Clean(pyStr(getOr(cfg, "container.paths.docker_compose", ".devcontainer/docker-compose.yml")))) != ".devcontainer"
	e.thresholds = clone(objOr(getOr(cfg, "container.resource_thresholds", nil))).(*Obj)
	var custKeys []string
	for _, p := range []string{"customization", "appearance"} {
		if cfg.Has(p) {
			custKeys = append(custKeys, p)
		}
	}
	if len(custKeys) == 2 && !jsonEqual(cfg.M["customization"], cfg.M["appearance"]) {
		*fs = append(*fs, newFinding("conflicting_alias", "customization", "customization | appearance", "plan", ""))
	}
	e.customization = NewObj()
	if len(custKeys) > 0 {
		if o, ok := clone(cfg.M[custKeys[0]]).(*Obj); ok {
			e.customization = o
		}
	}
	e.harnesses, e.harnessDetail, e.harnessOrder = harnessState(cfg, fs)
	a1, a2 := objOr(getOr(cfg, "audio", nil)), objOr(getOr(cfg, "container.audio", nil))
	def := O("enabled", false, "backend", "pulseaudio", "install", true, "pulse_server", "tcp:host.docker.internal:4714")
	merge := func(a *Obj) *Obj {
		m := clone(def).(*Obj)
		for _, k := range a.Keys {
			m.Set(k, a.M[k])
		}
		return m
	}
	s1, s2 := merge(a1), merge(a2)
	if !jsonEqual(s1, def) && !jsonEqual(s2, def) && !jsonEqual(s1, s2) {
		*fs = append(*fs, newFinding("conflicting_alias", "audio", "audio | container.audio", "plan", ""))
	}
	if !jsonEqual(s1, def) {
		e.audio = s1
	} else {
		e.audio = s2
	}
	type set struct {
		p string
		v []any
	}
	var sets []set
	for _, p := range []string{"mcp.servers", "ai.mcp.servers"} {
		if v := asList(getOr(cfg, p, nil)); len(v) > 0 {
			sets = append(sets, set{p, v})
		}
	}
	if len(sets) == 2 && !jsonEqual(sets[0].v, sets[1].v) {
		*fs = append(*fs, newFinding("conflicting_alias", "mcp servers", "mcp.servers | ai.mcp.servers", "plan", ""))
	}
	if len(sets) > 0 {
		e.mcpServers = sets[0].v
	}
	var base []any
	for _, p := range []string{"aibox.version", "image.version", "container.image.version"} {
		if v, ok := getPath(cfg, p); ok && v != nil && !jsonEqual(v, "latest") {
			base = append(base, v)
		}
	}
	distinct := map[string]bool{}
	for _, b := range base {
		distinct[Canon(b)] = true
	}
	if len(distinct) > 1 {
		*fs = append(*fs, newFinding("conflicting_alias", "image version", "aibox.version | image.version | container.image.version", "plan", ""))
	}
	e.imageVersion = "latest"
	if len(base) > 0 {
		e.imageVersion = pyStr(base[0])
	}
	e.addons = clone(objOr(cfg.M["addons"])).(*Obj)
	e.latex = clone(objOr(cfg.M["latex"])).(*Obj)
	return e
}

// ---------------------------------------------------------------- tools

func versionKey(s string) []int {
	var k []int
	for _, t := range strings.Split(s, ".") {
		if n, err := strconv.Atoi(t); err == nil && isDigits(t) {
			k = append(k, n)
		} else {
			k = append(k, 0)
		}
	}
	return k
}

func isDigits(s string) bool {
	if s == "" {
		return false
	}
	for _, r := range s {
		if r < '0' || r > '9' {
			return false
		}
	}
	return true
}

func cmpVersion(a, b string) int {
	ka, kb := versionKey(a), versionKey(b)
	for i := 0; i < len(ka) && i < len(kb); i++ {
		if ka[i] != kb[i] {
			if ka[i] < kb[i] {
				return -1
			}
			return 1
		}
	}
	switch {
	case len(ka) < len(kb):
		return -1
	case len(ka) > len(kb):
		return 1
	}
	return 0
}

func maxVersion(l []string) string {
	best := l[0]
	for _, x := range l[1:] {
		if cmpVersion(x, best) > 0 {
			best = x
		}
	}
	return best
}

// pickVersion: a v0 version names a release line ("3.13"); it selects the highest Feature version that equals it or starts with it.
func pickVersion(v string, enum []string) (string, bool) {
	var hit []string
	for _, x := range enum {
		if x == v || strings.HasPrefix(x, v+".") {
			hit = append(hit, x)
		}
	}
	if len(hit) == 0 {
		return "", false
	}
	return maxVersion(hit), true
}

// pickLine is the v1 value for a v0 version (MG-046): the exact line, else the highest of the same major, else the
// v1 default; `latest` is the default. The second value is the old value to report, or "" with false.
func pickLine(v any, enum []string, def string) (string, string, bool) {
	s := strings.TrimSpace(pyStr(v))
	if s == "latest" || s == "" {
		return def, "latest", true
	}
	stripped := s
	if len(s) > 1 && (s[0] == 'v' || s[0] == 'V') && s[1] >= '0' && s[1] <= '9' {
		stripped = s[1:]
	}
	if hit, ok := pickVersion(stripped, enum); ok {
		if stripped == s {
			return hit, "", false
		}
		return hit, s, true
	}
	if strings.Count(stripped, ".") >= 2 {
		parts := strings.Split(stripped, ".")
		if line, ok := pickVersion(strings.Join(parts[:2], "."), enum); ok {
			return line, s, true
		}
	}
	major := strings.Split(stripped, ".")[0]
	var same []string
	for _, x := range enum {
		if strings.Split(x, ".")[0] == major {
			same = append(same, x)
		}
	}
	if len(same) > 0 {
		return maxVersion(same), s, true
	}
	return def, s, true
}

// selected is the ordered set of addon sections the configuration selects.
type selected struct {
	keys []string
	m    map[string]*Obj
}

func (s *selected) set(k string, v *Obj) {
	if _, ok := s.m[k]; !ok {
		s.keys = append(s.keys, k)
	}
	s.m[k] = v
}

func (s *selected) setDefault(k string) *Obj {
	if v, ok := s.m[k]; ok {
		return v
	}
	v := NewObj()
	s.set(k, v)
	return v
}

func (s *selected) has(k string) bool { _, ok := s.m[k]; return ok }

var atomicCompat = map[string]bool{"COMPAT-ATOMIC": true, "COMPAT-GO-GROUP": true, "COMPAT-SUPPLY-CHAIN": true}

// toolEffective selects the Features of the tool rows: ref -> options, the selected recipes and the touched rows.
func toolEffective(e *effective, lock *Obj, fs *[]Finding, owned *[]string) (*Obj, *selected) {
	c := catalog()
	sel := &selected{m: map[string]*Obj{}}
	for _, name := range e.addons.Keys {
		n := name
		if n == "ai-openai" {
			n = "ai-codex"
		}
		sel.set(n, objOr(e.addons.M[name]))
	}
	for _, h := range e.harnesses {
		if h == "cursor" || h == "mistral" {
			continue
		}
		d, has := e.harnessDetail[h]
		if has && !truthy(d.M["install"]) {
			*fs = append(*fs, newFinding("harness_install_false", "v0 installs nothing for this harness", safeName("ai.harnesses."+h+".install"), "v0:aibox.toml", ""))
			continue
		}
		a := sel.setDefault("ai-" + h)
		if has && truthy(d.M["version"]) {
			tools, _ := a.SetDefault("tools", NewObj()).(*Obj)
			tn := h
			if h == "continue" {
				tn = "cn"
			}
			tools.SetDefault(tn, O("version", d.M["version"]))
		}
	}
	if truthy(e.audio.M["enabled"]) && truthy(e.audio.M["install"]) {
		sel.setDefault("audio-voice")
	}
	queue := append([]string(nil), sel.keys...)
	for len(queue) > 0 {
		n := queue[0]
		queue = queue[1:]
		if a := c.addons[n]; a != nil {
			for _, r := range a.Requires {
				if !sel.has(r) {
					sel.set(r, NewObj())
					queue = append(queue, r)
				}
			}
		}
	}
	for _, n := range append([]string(nil), sel.keys...) { // nested group tables [addons.<lang>.<group>]
		sect := sel.m[n]
		for _, g := range append([]string(nil), sect.Keys...) {
			gs, ok := sect.M[g].(*Obj)
			if g == "tools" || !ok {
				continue
			}
			var tgt string
			if a := c.addons[n]; a != nil {
				tgt = a.Groups[g]
			}
			if tgt == "" {
				continue
			}
			t := sel.setDefault(tgt)
			tools, _ := t.SetDefault("tools", NewObj()).(*Obj)
			if gt := objOr(gs.M["tools"]); gt != nil {
				for _, tn := range gt.Keys {
					tools.SetDefault(tn, gt.M[tn])
				}
			}
		}
	}
	features := NewObj()
	names := append([]string(nil), sel.keys...)
	sort.Strings(names)
	var lockTools *Obj
	if lock != nil {
		lockTools = objOr(getOr(lock, "addons.tools", nil))
	}
	for _, n := range names {
		a := c.addons[n]
		if a == nil {
			*fs = append(*fs, newFinding("unknown_key", "unknown addon", safeName("addons."+n), "v0:aibox.toml", ""))
			continue
		}
		tools := objOr(sel.m[n].M["tools"])
		known := map[string]bool{}
		for _, t := range a.Tools {
			known[t.Name] = true
		}
		for _, tn := range tools.Keys {
			if !known[tn] {
				*fs = append(*fs, newFinding("unknown_key", "unknown tool", safeName("addons."+n+".tools."+tn), "v0:aibox.toml", ""))
			}
		}
		for _, t := range a.Tools {
			ent := objOr(tools.M[t.Name])
			en, hasEn := ent.M["enabled"]
			_, listed := tools.M[t.Name]
			if (hasEn && en == false) || (!t.DefaultEnabled && !(hasEn && en == true) && !listed) {
				continue
			}
			row := c.byID["ADDON:"+n+"/"+t.Name]
			if row == nil {
				continue
			}
			if owned != nil {
				*owned = append(*owned, row.ID)
			}
			if row.Disposition == "dropped" {
				*fs = append(*fs, newFinding("tool_removed", "owner decision", row.ID, "v1:tool-catalog@v1", ""))
				continue
			}
			var opts *Obj
			if cur, ok := features.M[row.FeatureRef].(*Obj); ok {
				opts = cur
			} else {
				opts = clone(row.FixedOptions).(*Obj)
				if row.FixedOptions == nil {
					opts = NewObj()
				}
				features.Set(row.FeatureRef, opts)
			}
			if atomicCompat[row.Compat] {
				any := false
				for _, tk := range tools.Keys {
					if to, ok := tools.M[tk].(*Obj); ok {
						if v, ok := to.M["enabled"]; ok && v == false {
							any = true
						}
					}
				}
				if any {
					*fs = append(*fs, newFinding("tool_group_atomic", row.Compat, row.ID, "v1:tool-catalog@v1", ""))
				}
			}
			explicit := ent.M["version"]
			var lockv any
			if lockTools != nil {
				lockv = lockTools.M[t.Name]
			}
			if row.HasVersionEnum {
				want := explicit
				if !truthy(want) {
					want = lockv
				}
				if truthy(want) {
					nv, old, mapped := pickLine(want, row.VersionEnum, row.VersionDefault)
					opts.Set("version", nv)
					if mapped {
						*fs = append(*fs, newFinding("tool_version_mapped", "not offered by v1", row.ID, "v1:tool-catalog@v1", cleanText(old)+" -> "+cleanText(nv)))
					}
				}
			} else if truthy(explicit) {
				var fixed any
				if row.FixedOptions != nil {
					fixed = row.FixedOptions.M["version"]
				}
				if !jsonEqual(explicit, fixed) {
					*fs = append(*fs, newFinding("tool_version_mapped", "no version option", row.ID, "v1:tool-catalog@v1", cleanText(pyStr(explicit))+" -> fixed by the Feature"))
				}
			}
		}
	}
	sorted := NewObj()
	keys := append([]string(nil), features.Keys...)
	sort.Strings(keys)
	for _, k := range keys {
		sorted.Set(k, features.M[k])
	}
	return sorted, sel
}

// ---------------------------------------------------------------- the workspace section

func workspaceSection(e *effective) *Obj {
	c := clone(e.customization).(*Obj)
	ws := NewObj()
	derived := map[string]bool{}
	if th, ok := c.M["theme"]; ok && th != nil {
		var concrete *Obj
		if s, isStr := th.(string); isStr {
			concrete = catalog().themes[s]
		}
		if concrete != nil {
			ws.Set("theme", concrete.M["theme"])
			if truthy(concrete.M["mode"]) {
				ws.Set("mode", concrete.M["mode"])
				derived["mode"] = true
			}
			if truthy(concrete.M["variant"]) {
				ws.Set("variant", concrete.M["variant"])
				derived["variant"] = true
			}
		} else if th == "vscode" {
			ws.Set("theme", "vs-code")
		} else {
			ws.Set("theme", th)
		}
	}
	for _, k := range []string{"mode", "variant", "emphasis", "emphasis_overrides", "layout", "prompt", "tmux"} {
		if c.Has(k) && !derived[k] {
			ws.Set(k, clone(c.M[k]))
		}
	}
	if ws.M["prompt"] == "pastel-powerline" {
		ws.Set("prompt", "powerline-pastel")
	}
	tm := objOr(ws.M["tmux"])
	if status, ok := tm.M["status"].(*Obj); ok {
		switch status.M["mode"] {
		case "powerline", "enabled", "shell", "sidecar", "native":
			status.Set("mode", "extended")
		case "hidden":
			status.Set("mode", "disabled")
		}
	}
	if stt, ok := tm.M["status"].(*Obj); ok && stt.Has("model-providers") {
		v := stt.Pop("model-providers")
		stt.SetDefault("model_providers", v)
	}
	if v, ok := tm.M["session_name"]; ok && !truthy(v) {
		tm.Delete("session_name")
	}
	return ws
}

// schemaFindings validates a customizations.aibox value and reports each violation (at most 8, as the model does).
func schemaViolations(doc any) [][]string {
	v := catalog().custom.validate(doc)
	if len(v) > 8 {
		v = v[:8]
	}
	return v
}

func validateWorkspace(ws *Obj, fs *[]Finding, label string) {
	for _, p := range schemaViolations(O("schemaVersion", "1", "workspace", ws)) {
		rest := p
		if len(rest) > 0 {
			rest = rest[1:]
		}
		*fs = append(*fs, newFinding("invalid_value", "schema", safeName(label+"customization."+strings.Join(rest, ".")), "v0:aibox.toml", ""))
	}
}

// ---------------------------------------------------------------- secrets and interpolation

var envRefRE = regexp.MustCompile(`^\$\{?[A-Za-z_][A-Za-z0-9_]*\}?$`)

func secretValue(s string) bool { return catalog().patValue.MatchString(s) }

func isSecret(name string, value any) bool {
	if s, ok := value.(string); ok && envRefRE.MatchString(s) {
		return false // a reference to a variable of the host, not a value
	}
	if !truthy(value) {
		return false
	}
	if catalog().patName.MatchString(name) {
		return true
	}
	s, ok := value.(string)
	return ok && secretValue(s)
}

var (
	interpBraced = regexp.MustCompile(`^\$\{([A-Za-z_][A-Za-z0-9_]*)\}`)
	interpBare   = regexp.MustCompile(`^\$([A-Za-z_][A-Za-z0-9_]*)`)
)

// convInterp turns Compose interpolation into Dev Container variables: `${VAR}` and `$VAR` become `${localEnv:VAR}`,
// `$$` a literal `$`; any other form is not convertible (ok false).
func convInterp(s string) (string, bool) {
	if !strings.Contains(s, "$") {
		return s, true
	}
	var out strings.Builder
	for i := 0; i < len(s); {
		if s[i] != '$' {
			out.WriteByte(s[i])
			i++
			continue
		}
		rest := s[i:]
		if strings.HasPrefix(rest, "$$") {
			out.WriteByte('$')
			i += 2
		} else if m := interpBraced.FindStringSubmatch(rest); m != nil {
			out.WriteString("${localEnv:" + m[1] + "}")
			i += len(m[0])
		} else if m := interpBare.FindStringSubmatch(rest); m != nil {
			out.WriteString("${localEnv:" + m[1] + "}")
			i += len(m[0])
		} else {
			return "", false
		}
	}
	return out.String(), true
}

var composeRunRE = regexp.MustCompile(`[^a-z0-9]+`)

// composeProject is v0 sanitize_compose_project_name: lower-case alphanumerics, runs of anything else become one hyphen, trimmed; empty gives `aibox`.
func composeProject(name string) string {
	out := strings.Trim(composeRunRE.ReplaceAllString(strings.ToLower(name), "-"), "-")
	if out == "" {
		return "aibox"
	}
	return out
}

var volNameRE = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_.-]*$`)

// convertVolume converts a v0 extra volume to a mount string, or reports it and returns "" (bind, named volume
// `<project>_<name>`, `${VAR}` to `${localEnv:VAR}`).
func convertVolume(v any, project string, composeElsewhere bool, fs *[]Finding, label string) string {
	o, ok := v.(*Obj)
	var src, tgt string
	var okS, okT bool
	if ok {
		src, okS = o.M["source"].(string)
		tgt, okT = o.M["target"].(string)
	}
	if !ok || !okS || !okT {
		*fs = append(*fs, newFinding("volume_manual", "not a source/target pair", label, "v0:aibox.toml", ""))
		return ""
	}
	cs, ok1 := convInterp(src)
	ct, ok2 := convInterp(tgt)
	if !ok1 || !ok2 || strings.Contains(cs+ct, ",") || secretValue(src+tgt) {
		*fs = append(*fs, newFinding("volume_manual", "interpolation or characters without an equivalent", label, "v0:aibox.toml", ""))
		return ""
	}
	ro := ""
	if truthy(o.M["read_only"]) {
		ro = ",readonly"
	}
	switch {
	case strings.HasPrefix(cs, "~"):
		return fmt.Sprintf("source=${localEnv:HOME}%s,target=%s,type=bind%s", cs[1:], ct, ro)
	case strings.HasPrefix(cs, "/") || strings.HasPrefix(cs, "${localEnv:"):
		return fmt.Sprintf("source=%s,target=%s,type=bind%s", cs, ct, ro)
	case strings.HasPrefix(cs, "./") || strings.HasPrefix(cs, "../") || cs == "." || cs == "..":
		if composeElsewhere { // v0 resolved the source against the folder of the Compose file
			*fs = append(*fs, newFinding("volume_manual", "relative to a Compose file outside .devcontainer", label, "v0:aibox.toml", ""))
			return ""
		}
		rel := cs
		if strings.HasPrefix(cs, "./") {
			rel = cs[2:]
		}
		return fmt.Sprintf("source=${localWorkspaceFolder}/.devcontainer/%s,target=%s,type=bind%s", rel, ct, ro)
	case volNameRE.MatchString(cs):
		return fmt.Sprintf("source=%s_%s,target=%s,type=volume%s", project, cs, ct, ro)
	}
	*fs = append(*fs, newFinding("volume_manual", "source form unknown", label, "v0:aibox.toml", ""))
	return ""
}

var (
	envNameRE   = regexp.MustCompile(`^[A-Za-z0-9_-]{1,64}$`)
	mcpEnvRE    = regexp.MustCompile(`^[A-Z_][A-Z0-9_]{0,63}$`)
	mcpNameRE   = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$`)
	userNameRE  = regexp.MustCompile(`^[a-z_][a-z0-9_-]{0,31}$`)
	pulsePortRE = regexp.MustCompile(`^tcp:[^:]+:(\d+)$`)
)

// mcpEntries builds the managed entries: the names of the environment variables only; a literal value, or any
// argument that looks like a credential, is never written (MG-049).
func mcpEntries(servers []any, fs *[]Finding, label, prefix string) *Obj {
	var entries []*Obj
	for _, sv := range servers {
		s := objOr(sv)
		nm := pyStr(getOr(s, "name", ""))
		cmd := getOr(s, "command", "")
		ent := O("name", nm, "command", cmd)
		if truthy(s.M["args"]) {
			if l, ok := clone(s.M["args"]).([]any); ok {
				ent.Set("args", l)
			}
		}
		args := any([]any{})
		if a, ok := ent.M["args"]; ok {
			args = a
		}
		if secretValue(Canon([]any{ent.M["command"], args})) {
			*fs = append(*fs, newFinding("secret_not_written", "mcp command or arguments", safeName(prefix+"mcp.servers."+nm), "v0:aibox.toml", ""))
			continue
		}
		env := objOr(s.M["env"])
		names := append([]string(nil), env.Keys...)
		sort.Strings(names)
		if len(names) > 0 {
			ent.Set("envPassthrough", strs(names))
		}
		literal := false
		for _, k := range env.Keys {
			v := env.M[k]
			if v == nil || v == "" {
				continue
			}
			if sv := pyStr(v); sv != "$"+k && sv != "${"+k+"}" {
				literal = true
			}
		}
		if literal {
			*fs = append(*fs, newFinding("mcp_env_value_manual", "literal value", safeName(prefix+"mcp.servers."+nm+".env"), "v0:aibox.toml", ""))
		}
		badNames := false
		for _, n := range names {
			if !mcpEnvRE.MatchString(n) {
				badNames = true
			}
		}
		if len(names) > 32 || badNames {
			*fs = append(*fs, newFinding("managed_entries_invalid", "env names", label, "plan", ""))
		}
		c, _ := cmd.(string)
		argc := len(asList(ent.M["args"]))
		if !mcpNameRE.MatchString(nm) || !truthy(cmd) || len(c) > 512 || argc > 64 {
			*fs = append(*fs, newFinding("managed_entries_invalid", "entry", label, "plan", ""))
		}
		entries = append(entries, ent)
	}
	if len(entries) > limitManagedEntries {
		*fs = append(*fs, newFinding("managed_entries_invalid", "count", label, "plan", ""))
	}
	sort.SliceStable(entries, func(i, j int) bool { return pyStr(entries[i].M["name"]) < pyStr(entries[j].M["name"]) })
	list := make([]any, len(entries))
	for i, en := range entries {
		list[i] = en
	}
	return O("schemaVersion", "aibox.managed-entries/v1", "owner", "migration", "mcpServers", list)
}

func homePath(user string) string {
	if user == "root" {
		return "/root"
	}
	return "/home/" + user
}
