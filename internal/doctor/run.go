package doctor

import (
	"encoding/json"
	"errors"
	"fmt"
	"path"
	"regexp"
	"sort"
	"strings"
	"time"

	"github.com/tailscale/hujson"
)

// DefaultConfig is the definition that doctor reads.
const DefaultConfig = ".devcontainer/devcontainer.json"

const (
	devcontainerDir = ".devcontainer"
	perCodeMax      = 16
	maxFeatureRefs  = 64
	maxChecks       = 64
	maxCredentials  = 64
)

// CheckSelectionError is an invalid `checks` member (DR-026).
type CheckSelectionError struct{ Unknown []string }

func (e *CheckSelectionError) Error() string { return "invalid check selection" }

// ValidateChecks refuses a list that is too long, duplicated or names a code that does not run in the context.
func ValidateChecks(context string, checks []string) error {
	if len(checks) > maxChecks {
		return &CheckSelectionError{}
	}
	seen := map[string]bool{}
	var bad []string
	for _, c := range checks {
		if seen[c] || !InContext(c, context) {
			bad = append(bad, c)
		}
		seen[c] = true
	}
	if len(bad) > 0 {
		sort.Strings(bad)
		return &CheckSelectionError{Unknown: bad}
	}
	return nil
}

var ociRef = regexp.MustCompile(`^[a-z0-9.-]+(:[0-9]+)?(/[a-z0-9._-]+)+(:[A-Za-z0-9._-]+|@sha256:[0-9a-f]{64})?$`)

type run struct {
	req       Request
	project   Project
	facts     Facts
	at        string
	out       map[string][]Finding
	defn      map[string]any
	defnBytes []byte
	cfg       string
	probeFail map[string]bool
	explicit  bool
}

func (r *run) add(f Finding) { r.out[f.Code] = append(r.out[f.Code], f) }
func (r *run) mk(code, status, why, d, source, p string) Finding {
	return newFinding(r.at, code, status, why, d, source, p)
}
func (r *run) skip(code, why string)         { r.add(r.mk(code, Skipped, why, "", "", "")) }
func (r *run) passed(code, source, p string) { r.add(r.mk(code, Passed, "ok", "", source, p)) }
func (r *run) failed(code, why, d, source, p string) {
	r.add(r.mk(code, Failed, why, d, source, p))
}

func (r *run) readErr(code string, err error) {
	if errors.Is(err, ErrBudget) || errors.Is(err, ErrTooLarge) {
		r.probeFail[code] = true
	}
}

// Run performs the checks of one request. It reads through the ports only.
func Run(req Request, project Project, facts Facts) Result {
	r := &run{req: req, project: project, facts: facts, out: map[string][]Finding{}, probeFail: map[string]bool{}}
	r.at = facts.Now().UTC().Format("2006-01-02T15:04:05Z")
	r.cfg = req.Config
	if r.cfg == "" {
		r.cfg = DefaultConfig
	}
	r.explicit = len(req.Checks) > 0
	ctx := req.Context
	r.readDefinition()
	var names []string
	for _, c := range allCode {
		if InContext(c, ctx) {
			names = append(names, c)
		}
	}
	projectChecks := []struct {
		code string
		fn   func()
	}{
		{"project.build-inputs", r.checkBuildInputs}, {"project.legacy-v0", r.checkLegacy}, {"customization.schema", r.checkCustomization},
		{"feature.reference", r.checkReferences}, {"feature.manifest", r.checkManifests}, {"feature.options", r.checkOptions},
		{"feature.dependencies", r.checkDependencies}, {"feature.adaptation", r.checkAdaptation}, {"feature.lock", r.checkLock},
		{"assets.mount-sources", r.checkMounts}, {"audio.delegated", r.checkAudio},
	}
	if r.defn != nil {
		for _, c := range projectChecks {
			c.fn()
		}
		r.checkHarness()
	} else {
		for _, code := range names {
			dependent := strings.HasPrefix(code, "project.build") || strings.HasPrefix(code, "customization") || strings.HasPrefix(code, "feature.") ||
				strings.HasPrefix(code, "assets.") || strings.HasPrefix(code, "audio.") || strings.HasPrefix(code, "harness.")
			if !dependent || code == "feature.installed" || code == "feature.lock-current" {
				continue
			}
			if strings.HasPrefix(code, "harness.") && isProbeCode(code) {
				if ctx == ContextLocal && !facts.InContainer() {
					r.add(r.mk(code, Unavailable, "not_in_container", "", "", ""))
				} else if ctx == ContextLocal {
					r.skip(code, "prerequisite_failed")
				}
				continue
			}
			r.skip(code, "prerequisite_failed")
		}
		r.checkLegacy()
	}
	r.checkSettings()
	r.checkLockCurrent()
	switch ctx {
	case ContextOperator:
		r.checkOperator()
	case ContextLocal:
		r.checkContainer()
	}
	var findings []Finding
	for _, code := range names {
		if r.probeFail[code] {
			r.out[code] = []Finding{r.mk(code, Unavailable, "probe_failed", "", "", "")}
		}
		findings = append(findings, r.out[code]...)
	}
	if r.explicit {
		want := map[string]bool{}
		for _, c := range req.Checks {
			want[c] = true
		}
		kept := findings[:0:0]
		for _, f := range findings {
			if want[f.Code] {
				kept = append(kept, f)
			}
		}
		findings = kept
	}
	sort.SliceStable(findings, func(i, j int) bool {
		a, b := findings[i], findings[j]
		if index[a.Code] != index[b.Code] {
			return index[a.Code] < index[b.Code]
		}
		if a.Path != b.Path {
			return a.Path < b.Path
		}
		return a.Message < b.Message
	})
	findings = r.capPerCode(findings)
	complete := true
	for _, f := range findings {
		if f.Status == Unavailable || f.Status == NotAuthorized {
			complete = false
		}
	}
	if findings == nil {
		findings = []Finding{}
	}
	return Result{Data: Data{Findings: findings, Complete: complete}, Exit: ExitClass(findings, complete, r.explicit)}
}

func isProbeCode(code string) bool {
	switch code {
	case "harness.binary_missing", "harness.binary_not_executable", "harness.binary_version_mismatch", "harness.home_copy_present", "harness.runtime_endpoint_visible":
		return true
	}
	return false
}

func (r *run) capPerCode(findings []Finding) []Finding {
	var out []Finding
	seen := map[string]int{}
	for _, f := range findings {
		if f.Status == Failed {
			seen[f.Code]++
			if seen[f.Code] > perCodeMax {
				continue
			}
		}
		out = append(out, f)
	}
	var codes []string
	for code, n := range seen {
		if n > perCodeMax {
			codes = append(codes, code)
		}
	}
	for _, code := range codes {
		last := -1
		for i, f := range out {
			if f.Code == code {
				last = i
			}
		}
		extra := r.mk(code, Unavailable, "truncated", "", "probe:fs", "")
		out = append(out[:last+1], append([]Finding{extra}, out[last+1:]...)...)
	}
	return out
}

// ExitClass derives the exit code of the command from the findings (exit).
func ExitClass(findings []Finding, complete, explicit bool) int {
	classes := map[int]bool{}
	action := false
	for _, f := range findings {
		if f.Status != Failed {
			continue
		}
		switch f.Severity {
		case "error":
			class := byCode[f.Code].exit
			if f.Code == "settings.resolve" && f.Reason() == "unauthorized_source" {
				class = 3
			}
			classes[class] = true
		case "warning":
			action = true
		}
	}
	for _, k := range []int{3, 2, 4, 5, 6} {
		if classes[k] {
			return k
		}
	}
	if action || explicit && !complete {
		return 6
	}
	return 0
}

// ------------------------------------------------------------------ definition

func parseJSONC(data []byte) (any, error) {
	standard, err := hujson.Standardize(data)
	if err != nil {
		return nil, err
	}
	var v any
	if err := json.Unmarshal(standard, &v); err != nil {
		return nil, err
	}
	return v, nil
}

func (r *run) readDefinition() {
	data, err := r.project.Read(r.cfg)
	switch {
	case errors.Is(err, ErrNotExist):
		r.failed("project.definition", "missing", r.cfg, "probe:fs", r.cfg)
		return
	case errors.Is(err, ErrTooLarge) || errors.Is(err, ErrBudget):
		// DR-053: a file bound that the check hit is unavailable probe_failed, not a fault of the project.
		r.readErr("project.definition", err)
		return
	case err != nil:
		r.failed("project.definition", "unreadable", r.cfg, "probe:fs", r.cfg)
		return
	}
	v, err := parseJSONC(data)
	if err != nil {
		r.failed("project.definition", "malformed", r.cfg, "layer:project", r.cfg)
		return
	}
	obj, ok := v.(map[string]any)
	if !ok {
		r.failed("project.definition", "not_object", r.cfg, "layer:project", r.cfg)
		return
	}
	r.defn, r.defnBytes = obj, data
	r.passed("project.definition", "layer:project", r.cfg)
}

func (r *run) base() string { return path.Dir(r.cfg) }

func (r *run) rel(parts ...string) string { return path.Join(append([]string{r.base()}, parts...)...) }

func strOf(v any) (string, bool) { s, ok := v.(string); return s, ok }

func (r *run) checkBuildInputs() {
	type bad struct{ reason, d, ptr string }
	var found []bad
	if b, ok := r.defn["build"].(map[string]any); ok {
		if s, ok := strOf(b["dockerfile"]); ok {
			if k, err := r.project.Stat(r.rel(s)); err != nil || k != KindFile {
				found = append(found, bad{"missing_dockerfile", s, "build.dockerfile"})
			}
		}
		if s, ok := strOf(b["context"]); ok {
			if k, err := r.project.Stat(r.rel(s)); err != nil || k != KindDir {
				found = append(found, bad{"missing_context", s, "build.context"})
			}
		}
	}
	var files []string
	switch dc := r.defn["dockerComposeFile"].(type) {
	case string:
		files = []string{dc}
	case []any:
		for _, x := range dc {
			if s, ok := strOf(x); ok {
				files = append(files, s)
			}
		}
	}
	for _, f := range files {
		if k, err := r.project.Stat(r.rel(f)); err != nil || k != KindFile {
			found = append(found, bad{"missing_compose", f, "dockerComposeFile"})
		}
	}
	if len(found) == 0 {
		r.passed("project.build-inputs", "layer:project", r.cfg)
	}
	sort.SliceStable(found, func(i, j int) bool {
		if found[i].ptr != found[j].ptr {
			return found[i].ptr < found[j].ptr
		}
		return found[i].d < found[j].d
	})
	for _, b := range found {
		r.failed("project.build-inputs", b.reason, b.d, "layer:project", r.cfg+"#"+b.ptr)
	}
}

func (r *run) checkLegacy() {
	var found []string
	for _, n := range []string{"aibox.toml", ".aibox-home", ".root", ".aibox"} {
		if r.project.Lexists(n) {
			found = append(found, n)
		}
	}
	if len(found) == 0 {
		r.passed("project.legacy-v0", "", "")
	}
	for _, n := range found {
		r.failed("project.legacy-v0", "present", n, "probe:fs", n)
	}
}

func (r *run) checkCustomization() {
	c, ok := r.customization()
	if !ok {
		r.skip("customization.schema", "not_applicable")
		return
	}
	ptr := firstCustomizationError(c)
	if ptr == "" {
		r.passed("customization.schema", "layer:project", r.cfg)
		return
	}
	r.failed("customization.schema", "invalid", ptr, "layer:project", r.cfg+"#"+ptr)
}

func (r *run) customization() (any, bool) {
	cs, ok := r.defn["customizations"].(map[string]any)
	if !ok {
		return nil, false
	}
	c, present := cs["aibox"]
	return c, present && c != nil
}

type featureRef struct {
	ref  string
	opts any
}

func (r *run) refs() []featureRef {
	f, _ := r.defn["features"].(map[string]any)
	out := make([]featureRef, 0, len(f))
	for k, v := range f {
		out = append(out, featureRef{k, v})
	}
	sort.Slice(out, func(i, j int) bool { return out[i].ref < out[j].ref })
	if len(out) > maxFeatureRefs {
		r.probeFail["feature.reference"] = true
		out = out[:maxFeatureRefs]
	}
	return out
}

func isLocalRef(ref string) bool {
	return strings.HasPrefix(ref, "./") || strings.HasPrefix(ref, "../")
}

// localDir resolves a project-local Feature below the definition directory:
// the rel path, whether it is a directory, and escape where it leaves .devcontainer.
func (r *run) localDir(ref string) (rel string, dir bool, escape bool) {
	rel = r.rel(ref)
	if rel != r.base() && !strings.HasPrefix(rel, r.base()+"/") {
		return "", false, true
	}
	k, err := r.project.Stat(rel)
	if errors.Is(err, ErrEscape) {
		return "", false, true
	}
	return rel, err == nil && k == KindDir, false
}

func (r *run) checkReferences() {
	type bad struct{ reason, ref string }
	var found []bad
	for _, f := range r.refs() {
		switch {
		case isLocalRef(f.ref):
			_, dir, esc := r.localDir(f.ref)
			if esc {
				found = append(found, bad{"local_escape", f.ref})
			} else if !dir {
				found = append(found, bad{"local_missing", f.ref})
			}
		case !ociRef.MatchString(f.ref):
			found = append(found, bad{"invalid_reference", f.ref})
		}
	}
	if len(found) == 0 {
		r.passed("feature.reference", "layer:project", r.cfg)
	}
	sort.SliceStable(found, func(i, j int) bool { return found[i].ref < found[j].ref })
	for _, b := range found {
		r.failed("feature.reference", b.reason, b.ref, "layer:project", r.cfg+"#features")
	}
}

type localFeature struct {
	ref  string
	rel  string
	opts any
}

func (r *run) localFeatures() []localFeature {
	var out []localFeature
	for _, f := range r.refs() {
		if strings.HasPrefix(f.ref, "./") {
			if rel, dir, esc := r.localDir(f.ref); !esc && dir {
				out = append(out, localFeature{f.ref, rel, f.opts})
			}
		}
	}
	return out
}

type manifest struct {
	id      string
	options map[string]any
	deps    map[string]any
}

func (r *run) manifestOf(rel string) (*manifest, string) {
	data, err := r.project.Read(path.Join(rel, "devcontainer-feature.json"))
	if err != nil {
		if errors.Is(err, ErrNotExist) {
			return nil, "manifest_missing"
		}
		r.readErr("feature.manifest", err)
		return nil, "manifest_invalid"
	}
	var d map[string]any
	if json.Unmarshal(data, &d) != nil || d == nil {
		return nil, "manifest_invalid"
	}
	id, ok1 := d["id"].(string)
	_, ok2 := d["version"].(string)
	m := &manifest{id: id, options: map[string]any{}}
	if o, present := d["options"]; present {
		om, ok := o.(map[string]any)
		if !ok {
			return nil, "manifest_invalid"
		}
		m.options = om
	}
	if !ok1 || !ok2 {
		return nil, "manifest_invalid"
	}
	if deps, ok := d["dependsOn"].(map[string]any); ok {
		m.deps = deps
	}
	return m, ""
}

func (r *run) checkManifests() {
	lf := r.localFeatures()
	if len(lf) == 0 {
		r.skip("feature.manifest", "not_applicable")
		return
	}
	type bad struct{ reason, ref string }
	var found []bad
	for _, f := range lf {
		m, why := r.manifestOf(f.rel)
		if why != "" {
			found = append(found, bad{why, f.ref})
			continue
		}
		if m.id != path.Base(f.rel) {
			found = append(found, bad{"id_mismatch", f.ref})
			continue
		}
		names := make([]string, 0, len(m.options))
		for n := range m.options {
			names = append(names, n)
		}
		sort.Strings(names)
		for _, n := range names {
			o, ok := m.options[n].(map[string]any)
			if !ok {
				continue
			}
			enum, hasEnum := o["enum"].([]any)
			def, hasDef := o["default"]
			if hasEnum && hasDef && !containsJSON(enum, def) {
				found = append(found, bad{"default_outside_enum", f.ref})
				break
			}
		}
	}
	if len(found) == 0 {
		r.passed("feature.manifest", "layer:project", r.cfg)
	}
	sort.SliceStable(found, func(i, j int) bool { return found[i].ref < found[j].ref })
	for _, b := range found {
		r.failed("feature.manifest", b.reason, b.ref, "layer:project", r.cfg+"#features")
	}
}

func containsJSON(list []any, v any) bool {
	for _, e := range list {
		if equalJSON(e, v) {
			return true
		}
	}
	return false
}

func (r *run) declaredOptions(ref, rel string, local bool) map[string]any {
	if local {
		m, why := r.manifestOf(rel)
		if why != "" {
			return nil
		}
		return m.options
	}
	base := ref
	if i := strings.Index(base, "@"); i >= 0 {
		base = base[:i]
	}
	if i := strings.LastIndex(base, ":"); i >= 0 && !strings.Contains(base[i:], "/") {
		base = base[:i]
	}
	if id, ok := strings.CutPrefix(base, catalog.Registry+"/"); ok {
		if o, ok := catalog.Features[id]; ok {
			return o
		}
	}
	return nil
}

func (r *run) checkOptions() {
	type bad struct{ reason, ref string }
	var found []bad
	checked := 0
	for _, f := range r.refs() {
		local := strings.HasPrefix(f.ref, "./")
		rel := ""
		if isLocalRef(f.ref) && !local {
			continue
		}
		if local {
			var dir, esc bool
			rel, dir, esc = r.localDir(f.ref)
			if esc || !dir {
				continue
			}
		}
		decl := r.declaredOptions(f.ref, rel, local)
		opts, isMap := f.opts.(map[string]any)
		if decl == nil || !isMap {
			continue
		}
		checked++
		keys := make([]string, 0, len(opts))
		for k := range opts {
			keys = append(keys, k)
		}
		sort.Strings(keys)
		for _, k := range keys {
			v := opts[k]
			o, declared := decl[k].(map[string]any)
			if !declared {
				found = append(found, bad{"unknown_option", f.ref})
				break
			}
			t, _ := o["type"].(string)
			_, isStr := v.(string)
			_, isBool := v.(bool)
			if t == "string" && !isStr || t == "boolean" && !isBool {
				found = append(found, bad{"wrong_type", f.ref})
				break
			}
			if enum, ok := o["enum"].([]any); ok && !containsJSON(enum, v) {
				found = append(found, bad{"value_outside_enum", f.ref})
				break
			}
		}
	}
	if checked == 0 {
		r.skip("feature.options", "not_applicable")
		return
	}
	if len(found) == 0 {
		r.passed("feature.options", "layer:project", r.cfg)
	}
	for _, b := range found {
		r.failed("feature.options", b.reason, b.ref, "layer:project", r.cfg+"#features")
	}
}

func (r *run) checkDependencies() {
	lf := r.localFeatures()
	if len(lf) == 0 {
		r.skip("feature.dependencies", "not_applicable")
		return
	}
	type bad struct{ reason, ref string }
	set := map[bad]bool{}
	graph := map[string][]string{}
	for _, f := range lf {
		m, why := r.manifestOf(f.rel)
		if why != "" {
			continue
		}
		graph[f.ref] = nil
		deps := make([]string, 0, len(m.deps))
		for d := range m.deps {
			deps = append(deps, d)
		}
		sort.Strings(deps)
		for _, d := range deps {
			switch {
			case strings.HasPrefix(d, "./"):
				if _, dir, esc := r.localDir(d); esc || !dir {
					set[bad{"local_missing", f.ref}] = true
				} else {
					graph[f.ref] = append(graph[f.ref], d)
				}
			case !ociRef.MatchString(d):
				set[bad{"invalid_reference", f.ref}] = true
			}
		}
	}
	var cyclic func(n string, seen map[string]bool) bool
	cyclic = func(n string, seen map[string]bool) bool {
		if seen[n] {
			return true
		}
		seen[n] = true
		defer delete(seen, n)
		for _, m := range graph[n] {
			if cyclic(m, seen) {
				return true
			}
		}
		return false
	}
	for n := range graph {
		if cyclic(n, map[string]bool{}) {
			set[bad{"cycle", n}] = true
		}
	}
	found := make([]bad, 0, len(set))
	for b := range set {
		found = append(found, b)
	}
	sort.Slice(found, func(i, j int) bool {
		if found[i].ref != found[j].ref {
			return found[i].ref < found[j].ref
		}
		return found[i].reason < found[j].reason
	})
	if len(found) == 0 {
		r.passed("feature.dependencies", "layer:project", r.cfg)
	}
	for _, b := range found {
		r.failed("feature.dependencies", b.reason, b.ref, "layer:project", r.cfg+"#features")
	}
}

var (
	catalogVar = regexp.MustCompile(`(?m)^(AIBOX_FEATURE_[A-Z_]+)='([^']*)'$`)
	pinnedRow  = regexp.MustCompile(`(?m)^\s*([0-9][0-9A-Za-z.+-]*)/(amd64|arm64)\) sha256=(\S+?)\s*;;`)
	hex64      = regexp.MustCompile(`^[0-9a-f]{64}$`)
)

func (r *run) checkAdaptation() {
	var lf []localFeature
	catalogs := map[string]string{}
	for _, f := range r.localFeatures() {
		if text, err := r.project.Read(path.Join(f.rel, "lib/catalog.sh")); err == nil {
			lf = append(lf, f)
			catalogs[f.ref] = string(text)
		} else {
			r.readErr("feature.adaptation", err)
		}
	}
	if len(lf) == 0 {
		r.skip("feature.adaptation", "not_applicable")
		r.skip("feature.ownership", "not_applicable")
		return
	}
	type bad struct{ reason, ref string }
	var found []bad
	var own []string
	for _, f := range lf {
		m, why := r.manifestOf(f.rel)
		text := catalogs[f.ref]
		vars := map[string]string{}
		for _, g := range catalogVar.FindAllStringSubmatch(text, -1) {
			vars[g[1]] = g[2]
		}
		if why != "" {
			continue
		}
		versions := strings.Fields(vars["AIBOX_FEATURE_VERSIONS"])
		if vo, ok := m.options["version"].(map[string]any); ok {
			if enum, ok := vo["enum"].([]any); ok {
				var names []string
				for _, e := range enum {
					names = append(names, fmt.Sprint(e))
				}
				a, b := append([]string(nil), names...), append([]string(nil), versions...)
				sort.Strings(a)
				sort.Strings(b)
				if strings.Join(a, "\x00") != strings.Join(b, "\x00") || len(a) != len(b) {
					found = append(found, bad{"catalog_enum_mismatch", f.ref})
					continue
				}
			}
		}
		listed := false
		for _, v := range versions {
			if v == vars["AIBOX_FEATURE_DEFAULT_VERSION"] {
				listed = true
			}
		}
		if !listed {
			found = append(found, bad{"default_not_listed", f.ref})
			continue
		}
		archSet := map[string]bool{}
		for _, t := range strings.Fields(vars["AIBOX_FEATURE_TARGETS"]) {
			if parts := strings.Split(t, ":"); len(parts) >= 5 {
				archSet[parts[3]] = true
			}
		}
		install, _ := r.project.Read(path.Join(f.rel, "install.sh"))
		pinned := map[[2]string]string{}
		for _, g := range pinnedRow.FindAllStringSubmatch(string(install), -1) {
			pinned[[2]string{g[1], g[2]}] = g[3]
		}
		archs := make([]string, 0, len(archSet))
		for a := range archSet {
			archs = append(archs, a)
		}
		sort.Strings(archs)
		problem := ""
		for _, v := range versions {
			for _, a := range archs {
				d, ok := pinned[[2]string{v, a}]
				switch {
				case !ok:
					if problem == "" {
						problem = "digest_missing"
					}
				case !hex64.MatchString(d) || strings.Trim(d, "0") == "":
					problem = "digest_malformed"
				}
			}
		}
		if problem != "" {
			found = append(found, bad{problem, f.ref})
		}
		first, _, _ := strings.Cut(text, "\n")
		if strings.HasPrefix(text, "# Generated by") && strings.Contains(first, "do not edit") {
			own = append(own, f.ref)
		}
	}
	if len(found) == 0 {
		r.passed("feature.adaptation", "layer:project", r.cfg)
	}
	sort.SliceStable(found, func(i, j int) bool { return found[i].ref < found[j].ref })
	for _, b := range found {
		r.failed("feature.adaptation", b.reason, b.ref, "layer:project", r.cfg+"#features")
	}
	if len(own) == 0 {
		r.passed("feature.ownership", "layer:project", r.cfg)
	}
	sort.Strings(own)
	for _, ref := range own {
		r.failed("feature.ownership", "generated_header", ref, "layer:project", r.cfg+"#features")
	}
}

func (r *run) registryRefs() []string {
	var out []string
	for _, f := range r.refs() {
		if !strings.HasPrefix(f.ref, ".") && ociRef.MatchString(f.ref) {
			out = append(out, f.ref)
		}
	}
	return out
}

func (r *run) lockPath() string { return r.rel("devcontainer-lock.json") }

// lockEntries reads the lock file: the entries, a state of "", "missing" or "malformed".
func (r *run) lockEntries() (map[string]any, string) {
	data, err := r.project.Read(r.lockPath())
	if err != nil {
		if errors.Is(err, ErrNotExist) {
			return nil, "missing"
		}
		r.readErr("feature.lock", err)
		return nil, "malformed"
	}
	var doc map[string]any
	if json.Unmarshal(data, &doc) != nil {
		return nil, "malformed"
	}
	entries, ok := doc["features"].(map[string]any)
	if !ok {
		return nil, "malformed"
	}
	return entries, ""
}

func (r *run) checkLock() {
	refs := r.registryRefs()
	if len(refs) == 0 {
		r.skip("feature.lock", "not_applicable")
		return
	}
	lp := r.lockPath()
	entries, state := r.lockEntries()
	switch state {
	case "missing":
		r.failed("feature.lock", "lock_missing", "", "probe:lock", lp)
		return
	case "malformed":
		r.failed("feature.lock", "lock_malformed", lp, "probe:lock", lp)
		return
	}
	type bad struct{ reason, ref string }
	var found []bad
	inRefs := map[string]bool{}
	for _, ref := range refs {
		inRefs[ref] = true
		e, ok := entries[ref]
		if !ok {
			found = append(found, bad{"entry_missing", ref})
		} else if i := strings.Index(ref, "@sha256:"); i >= 0 {
			resolved := ""
			if m, ok := e.(map[string]any); ok {
				resolved = fmt.Sprint(m["resolved"])
			}
			if !strings.HasSuffix(resolved, ref[i+1:]) {
				found = append(found, bad{"digest_mismatch", ref})
			}
		}
	}
	for k := range entries {
		if !inRefs[k] {
			found = append(found, bad{"entry_stale", k})
		}
	}
	if len(found) == 0 {
		r.passed("feature.lock", "probe:lock", lp)
	}
	sort.SliceStable(found, func(i, j int) bool {
		if found[i].ref != found[j].ref {
			return found[i].ref < found[j].ref
		}
		return found[i].reason < found[j].reason
	})
	for _, b := range found {
		r.failed("feature.lock", b.reason, b.ref, "probe:lock", lp)
	}
}

func (r *run) checkLockCurrent() {
	const code = "feature.lock-current"
	if r.req.Offline {
		r.skip(code, "offline")
		return
	}
	if r.req.Context == ContextLocal {
		r.add(r.mk(code, NotAuthorized, "network_not_allowed", "", "", ""))
		return
	}
	if r.defn == nil {
		r.skip(code, "prerequisite_failed")
		return
	}
	entries, state := r.lockEntries()
	lock := map[string]string{}
	if state == "" {
		for ref, e := range entries {
			if m, ok := e.(map[string]any); ok {
				lock[ref] = fmt.Sprint(m["resolved"])
			}
		}
	}
	var refs []string
	for _, ref := range r.registryRefs() {
		if _, ok := lock[ref]; ok && (strings.Contains(ref, "@") || hasTag(ref)) {
			refs = append(refs, ref)
		}
	}
	states := r.facts.RegistryStates(refs, lock)
	type bad struct{ ref, state string }
	var found []bad
	for ref, st := range states {
		if st != "same" {
			found = append(found, bad{ref, st})
		}
	}
	sort.Slice(found, func(i, j int) bool { return found[i].ref < found[j].ref })
	lp := r.lockPath()
	if len(found) == 0 {
		r.passed(code, "probe:registry", "")
	}
	for _, b := range found {
		status, why := Failed, "digest_changed"
		switch b.state {
		case "unreachable":
			status, why = Unavailable, "registry_unreachable"
		case "auth_required":
			status, why = Unavailable, "registry_auth_required"
		}
		r.add(r.mk(code, status, why, b.ref, "probe:registry", lp))
	}
}

func hasTag(ref string) bool {
	i := strings.LastIndex(ref, ":")
	return i >= 0 && !strings.Contains(ref[i:], "/")
}

func (r *run) checkMounts() {
	const prefix = "${localWorkspaceFolder}/"
	var bad []string
	mounts, _ := r.defn["mounts"].([]any)
	for _, m := range mounts {
		var spec string
		switch x := m.(type) {
		case string:
			spec = x
		case map[string]any:
			spec = fmt.Sprintf("type=%v,source=%v,target=%v", x["type"], x["source"], x["target"])
		default:
			continue
		}
		src := ""
		for _, kv := range strings.Split(spec, ",") {
			if k, v, ok := strings.Cut(kv, "="); ok && k == "source" {
				src = v
			}
		}
		if rel, ok := strings.CutPrefix(src, prefix); ok {
			if k, err := r.project.Stat(path.Clean(rel)); err != nil && errors.Is(err, ErrNotExist) || err == nil && k == KindNone {
				bad = append(bad, rel)
			}
		}
	}
	if len(bad) == 0 {
		r.passed("assets.mount-sources", "layer:project", r.cfg)
	}
	sort.Strings(bad)
	for _, rel := range bad {
		r.failed("assets.mount-sources", "source_missing", rel, "layer:project", r.cfg+"#mounts")
	}
}

var audioRef = regexp.MustCompile(`/audio(/|:|@|$)`)

func (r *run) checkAudio() {
	var sel []string
	for _, f := range r.refs() {
		if audioRef.MatchString(f.ref) {
			sel = append(sel, f.ref)
		}
	}
	if len(sel) == 0 {
		r.skip("audio.delegated", "not_applicable")
	}
	for _, ref := range sel {
		r.add(r.mk("audio.delegated", Skipped, "delegated", ref, "layer:project", r.cfg+"#features"))
	}
}

func (r *run) checkHarness() {
	codes, have := r.facts.HarnessCodes(r.defnBytes)
	ctx := r.req.Context
	for _, code := range allCode {
		if !strings.HasPrefix(code, "harness.") || !InContext(code, ctx) {
			continue
		}
		short := strings.TrimPrefix(code, "harness.")
		switch {
		case isProbeCode(code) && !r.facts.InContainer():
			r.add(r.mk(code, Unavailable, "not_in_container", "", "", ""))
		case !have:
			r.skip(code, "not_applicable")
		case codes[short]:
			r.failed(code, "reported", "", "layer:project", r.cfg+"#customizations.aibox.harnesses")
		default:
			r.passed(code, "layer:project", r.cfg)
		}
	}
}

// ------------------------------------------------------------------ settings

func srcPath(layer, source string) string {
	if layer == "project" {
		return strings.TrimPrefix(source, "<PROJECT>/")
	}
	return source
}

func (r *run) checkSettings() {
	s := r.facts.Settings()
	if f := s.Failure; f != nil {
		// A defect without a key (an unknown environment name) is named by its source.
		subjectOf, path := f.Key, f.Source+"#"+f.Key
		if f.Key == "" {
			subjectOf, path = f.Source, f.Source
		}
		r.failed("settings.resolve", f.Reason, subjectOf, "layer:"+f.Layer, path)
		r.add(r.mk("settings.shadowed", Skipped, "prerequisite_failed", "", "", ""))
		return
	}
	r.passed("settings.resolve", "layer:built_in", "")
	var rows []Entry
	for _, e := range s.Entries {
		if len(e.Overridden) > 0 {
			rows = append(rows, e)
		}
	}
	if len(rows) == 0 {
		r.passed("settings.shadowed", "layer:built_in", "")
	}
	sort.Slice(rows, func(i, j int) bool { return rows[i].Key < rows[j].Key })
	for _, e := range rows {
		f := r.mk("settings.shadowed", Passed, "ok", e.Key, "layer:"+e.Layer, srcPath(e.Layer, e.Source)+"#"+e.Key)
		f.Message = bound(f.Message + " Key: " + subject(e.Key) + ". Winner: " + e.Layer + "; shadowed: " + strings.Join(e.Overridden, ", ") + ".")
		r.add(f)
	}
}

// ------------------------------------------------------------------ container

func (r *run) needsContainer(code string) bool {
	if !r.facts.InContainer() {
		r.add(r.mk(code, Unavailable, "not_in_container", "", "", ""))
		return false
	}
	return true
}

func (r *run) checkContainer() {
	if c := "workspace.markers"; r.needsContainer(c) {
		var want []string
		for _, n := range []string{"terminal", "theme", "preview"} {
			if r.defn == nil {
				break
			}
			for _, f := range r.refs() {
				if strings.HasSuffix(f.ref, "workspace/"+n) || strings.Contains(f.ref, "/workspace/"+n+":") || strings.Contains(f.ref, "/workspace/"+n+"@") {
					want = append(want, n)
					break
				}
			}
		}
		if len(want) == 0 {
			r.skip(c, "not_applicable")
		} else {
			bad := 0
			for _, n := range want {
				switch r.facts.Marker(n) {
				case MarkerAbsent:
					r.failed(c, "marker_missing", n, "probe:marker", "")
					bad++
				case MarkerIncompatible:
					r.failed(c, "marker_incompatible", n, "probe:marker", "")
					bad++
				}
			}
			if bad == 0 {
				r.passed(c, "probe:marker", "")
			}
		}
	}
	if c := "workspace.refresh-pending"; r.needsContainer(c) {
		switch {
		case r.facts.Marker("terminal") == MarkerAbsent:
			r.skip(c, "not_applicable")
		case r.facts.GenerationCurrent():
			r.passed(c, "probe:marker", "")
		default:
			r.failed(c, "not_rendered", "", "probe:marker", "")
		}
	}
	if c := "feature.installed"; r.needsContainer(c) {
		ids := r.selectedFeatureIDs()
		var miss []string
		for _, id := range ids {
			if !r.facts.InstalledFeature(id) {
				miss = append(miss, id)
			}
		}
		switch {
		case len(ids) == 0:
			r.skip(c, "not_applicable")
		case len(miss) == 0:
			r.passed(c, "probe:marker", "")
		}
		for _, id := range miss {
			r.failed(c, "not_installed", id, "probe:marker", "")
		}
	}
	if c := "diagnostics.resource-pressure"; r.needsContainer(c) {
		r.checkPressure(c)
	}
}

// selectedFeatureIDs are the identifiers of the Features of the catalog and the project-local Features.
func (r *run) selectedFeatureIDs() []string {
	if r.defn == nil {
		return nil
	}
	var ids []string
	for _, f := range r.refs() {
		switch {
		case strings.HasPrefix(f.ref, "./"):
			if rel, dir, esc := r.localDir(f.ref); !esc && dir {
				if m, why := r.manifestOf(rel); why == "" {
					ids = append(ids, "local/"+m.id)
				}
			}
		default:
			if id, ok := catalogID(f.ref); ok {
				ids = append(ids, id)
			}
		}
	}
	sort.Strings(ids)
	return ids
}

func catalogID(ref string) (string, bool) {
	base := ref
	if i := strings.Index(base, "@"); i >= 0 {
		base = base[:i]
	}
	if i := strings.LastIndex(base, ":"); i >= 0 && !strings.Contains(base[i:], "/") {
		base = base[:i]
	}
	id, ok := strings.CutPrefix(base, catalog.Registry+"/")
	if !ok {
		return "", false
	}
	_, known := catalog.Features[id]
	return id, known
}

func (r *run) checkPressure(code string) {
	thresholds := map[string]float64{}
	if c, ok := r.customization(); ok {
		if cm, ok := c.(map[string]any); ok {
			if d, ok := cm["diagnostics"].(map[string]any); ok {
				for _, k := range []string{"memory_mib_warn", "oom_kill_warn", "process_count_warn"} {
					if v, ok := d[k].(float64); ok && v > 0 {
						thresholds[k] = v
					}
				}
			}
		}
	}
	cg, ok := r.facts.Cgroup()
	switch {
	case len(thresholds) == 0:
		r.skip(code, "not_configured")
		return
	case !ok:
		r.add(r.mk(code, Unavailable, "probe_failed", "", "", ""))
		return
	}
	use := map[string]float64{"memory_mib_warn": float64(cg.MemoryMiB), "oom_kill_warn": float64(cg.OOMKills), "process_count_warn": float64(cg.Processes)}
	var over []string
	for k, v := range thresholds {
		if use[k] >= v {
			over = append(over, k)
		}
	}
	sort.Strings(over)
	if len(over) == 0 {
		r.passed(code, "layer:project", r.cfg)
		return
	}
	r.failed(code, "threshold_exceeded", strings.Join(over, ","), "layer:project", r.cfg+"#customizations.aibox.diagnostics."+over[0])
}

// ------------------------------------------------------------------ operator

func (r *run) checkOperator() {
	var def []byte
	if r.defn != nil {
		def = r.defnBytes
	}
	op := r.facts.Operator(def)
	switch op.DevcontainerCLI {
	case "missing":
		r.failed("runtime.devcontainer-cli", "missing", "", "probe:engine", "")
	case "other":
		r.failed("runtime.devcontainer-cli", "version_mismatch", "", "probe:engine", "")
	default:
		r.passed("runtime.devcontainer-cli", "probe:engine", "")
	}
	down := op.Engine == "down"
	changed := op.Endpoint == "changed"
	if down {
		r.failed("runtime.engine", "engine_unreachable", "", "probe:engine", "")
		r.skip("runtime.endpoint", "prerequisite_failed")
	} else {
		r.passed("runtime.engine", "probe:engine", "")
		if changed {
			r.failed("runtime.endpoint", "fingerprint_changed", "", "probe:engine", "")
		} else {
			r.passed("runtime.endpoint", "probe:engine", "")
		}
	}
	switch {
	case down || changed:
		r.skip("environment.state", "prerequisite_failed")
		r.skip("environment.drift", "prerequisite_failed")
	case op.Environments > 1:
		r.failed("environment.state", "ambiguous", "", "probe:engine", "")
		r.skip("environment.drift", "prerequisite_failed")
	default:
		r.passed("environment.state", "probe:engine", "")
		if op.Drift {
			r.failed("environment.drift", "input_changed", "", "probe:engine", "")
		} else {
			r.passed("environment.drift", "probe:engine", "")
		}
	}
	recs := append([]string(nil), op.Interrupted...)
	sort.Strings(recs)
	if len(recs) == 0 {
		r.passed("operation.records", "probe:records", "")
	}
	for _, rec := range recs {
		r.failed("operation.records", "interrupted", rec, "probe:records", "")
	}
	if len(op.Credentials) == 0 {
		r.skip("credential.source", "not_applicable")
		return
	}
	creds := append([]Credential(nil), op.Credentials...)
	sort.SliceStable(creds, func(i, j int) bool { return creds[i].Path < creds[j].Path })
	ok := true
	for _, s := range creds {
		var status string
		switch s.State {
		case "present", "present_fifo":
			continue
		case "missing", "unreadable":
			status = Failed
		default:
			status, s.State = Unavailable, "unknown"
		}
		ok = false
		r.add(r.mk("credential.source", status, s.State, s.Path, "probe:fs", s.Path))
	}
	if ok {
		r.passed("credential.source", "probe:fs", "")
	}
}

// ObservedAt formats a clock reading as findings carry it.
func ObservedAt(t time.Time) string { return t.UTC().Format("2006-01-02T15:04:05Z") }
