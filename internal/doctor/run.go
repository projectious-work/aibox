package doctor

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"path"
	"regexp"
	"sort"
	"strings"
	"time"

	"github.com/projectious-work/aibox/internal/jsonc"
)

// DefaultConfig is the definition that doctor reads.
const DefaultConfig = ".devcontainer/devcontainer.json"

const (
	devcontainerDir = ".devcontainer"
	perCodeMax      = 16
	maxFeatureRefs  = 64
	maxChecks       = 64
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
	// overRefs is true where the definition names more references than are examined (DR-053).
	overRefs bool
}

// boundProject ends the reads of a run that was answered or cancelled: the
// loops over mounts, references and dependencies then finish at once (DR-044).
type boundProject struct {
	ctx context.Context
	Project
}

func (p boundProject) Read(rel string) ([]byte, error) {
	if err := p.ctx.Err(); err != nil {
		return nil, err
	}
	return p.Project.Read(rel)
}

func (p boundProject) Stat(rel string) (Kind, error) {
	if err := p.ctx.Err(); err != nil {
		return KindNone, err
	}
	return p.Project.Stat(rel)
}

// absent reports an answer about a path: it does not exist, is a link to
// nothing or leaves the project. Every other error is a path that was not seen.
func absent(err error) bool {
	return errors.Is(err, ErrNotExist) || errors.Is(err, ErrDangling) || errors.Is(err, ErrEscape)
}

// cancelled reports that the request was answered or cancelled: no further work is done for it.
func (r *run) cancelled() bool { return r.req.Ctx != nil && r.req.Ctx.Err() != nil }

func (r *run) add(f Finding) { r.out[f.Code] = append(r.out[f.Code], f) }
func (r *run) mk(code, status, why, d, source, p string) Finding {
	return newFinding(r.at, code, status, why, d, source, p)
}
func (r *run) skip(code, why string)         { r.add(r.mk(code, Skipped, why, "", "", "")) }
func (r *run) passed(code, source, p string) { r.add(r.mk(code, Passed, "ok", "", source, p)) }
func (r *run) failed(code, why, d, source, p string) {
	r.add(r.mk(code, Failed, why, d, source, p))
}

// readErr records that a check could not read a file that it needs: a file
// over the bound, the file budget, an unreadable or irregular file. Only a
// file that does not exist is an answer; everything else is a probe that
// failed (DR-053), and the check is reported unavailable, never passed.
func (r *run) readErr(code string, err error) {
	if err != nil && !errors.Is(err, ErrNotExist) {
		r.probeFail[code] = true
	}
}

// Run performs the checks of one request. It reads through the ports only.
func Run(req Request, project Project, facts Facts) Result {
	if req.Ctx != nil {
		project = boundProject{req.Ctx, project}
	}
	r := &run{req: req, project: project, facts: facts, out: map[string][]Finding{}, probeFail: map[string]bool{}}
	r.at = facts.Now().UTC().Format("2006-01-02T15:04:05Z")
	r.cfg = req.Config
	if r.cfg == "" {
		r.cfg = DefaultConfig
	}
	r.explicit = len(req.Checks) > 0
	want := map[string]bool{}
	for _, c := range req.Checks {
		want[c] = true
	}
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
			if r.cancelled() {
				return Result{}
			}
			c.fn()
		}
		r.checkHarness()
		if r.cancelled() {
			return Result{}
		}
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
	// DR-026: the probes of a check that was not selected are not made.
	if !r.explicit || want["feature.lock-current"] {
		r.checkLockCurrent()
	}
	switch ctx {
	case ContextOperator:
		if !r.explicit || anyOperatorProbe(req.Checks) {
			r.checkOperator()
		}
	case ContextLocal:
		r.checkContainer()
	}
	r.markOverRefs()
	var findings []Finding
	for _, code := range names {
		if r.probeFail[code] {
			r.out[code] = []Finding{r.mk(code, Unavailable, "probe_failed", "", "", "")}
		}
		findings = append(findings, r.out[code]...)
	}
	if r.explicit {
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

// anyOperatorProbe reports whether one of the codes needs the probes of the operator context.
func anyOperatorProbe(codes []string) bool {
	for _, c := range codes {
		if strings.HasPrefix(c, "runtime.") || strings.HasPrefix(c, "environment.") || c == "operation.records" || c == "credential.source" {
			return true
		}
	}
	return false
}

// markOverRefs reports every check that hit the bound of the references as
// unavailable (DR-053): the references after the bound were not looked at.
func (r *run) markOverRefs() {
	if !r.overRefs {
		return
	}
	for _, code := range []string{"feature.reference", "feature.manifest", "feature.options", "feature.dependencies", "feature.adaptation",
		"feature.ownership", "feature.lock", "audio.delegated"} {
		r.probeFail[code] = true
	}
	for _, code := range []string{"feature.lock-current", "feature.installed", "workspace.markers"} {
		for _, f := range r.out[code] {
			if f.Status == Passed || code == "workspace.markers" && f.Status == Skipped {
				r.probeFail[code] = true
			}
		}
	}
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

// parseJSONC parses JSON with comments through the one shared entry that
// checks the nesting depth first (limits.nestingDepth).
func parseJSONC(data []byte) (any, error) {
	var v any
	if err := jsonc.Unmarshal(data, &v); err != nil {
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
	unseen := false
	build, _ := r.defn["build"].(map[string]any)
	// DR-070: the members of build and the legacy members of the top level are examined alike.
	for _, m := range []struct {
		obj map[string]any
		key string
		ptr string
	}{{build, "dockerfile", "build.dockerfile"}, {r.defn, "dockerFile", "dockerFile"}} {
		if s, ok := strOf(m.obj[m.key]); ok {
			switch k, err := r.project.Stat(r.rel(s)); {
			case err != nil && (!absent(err) || errors.Is(err, ErrEscape)):
				unseen = true // outside the project or not readable: not a file that does not exist
			case err != nil || k != KindFile:
				found = append(found, bad{"missing_dockerfile", s, m.ptr})
			}
		}
	}
	// A context that does not exist or whose resolved path leaves the project is missing_context.
	for _, m := range []struct {
		obj map[string]any
		ptr string
	}{{build, "build.context"}, {r.defn, "context"}} {
		if s, ok := strOf(m.obj["context"]); ok {
			switch k, err := r.project.Stat(r.rel(s)); {
			case err != nil && !absent(err):
				unseen = true
			case err != nil || k != KindDir:
				found = append(found, bad{"missing_context", s, m.ptr})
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
		switch k, err := r.project.Stat(r.rel(f)); {
		case err != nil && (!absent(err) || errors.Is(err, ErrEscape)):
			unseen = true
		case err != nil || k != KindFile:
			found = append(found, bad{"missing_compose", f, "dockerComposeFile"})
		}
	}
	switch {
	case len(found) == 0 && unseen:
		r.add(r.mk("project.build-inputs", Unavailable, "probe_failed", "", "layer:project", r.cfg))
	case len(found) == 0:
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
		r.overRefs = true
		out = out[:maxFeatureRefs]
	}
	return out
}

// dotted reports a reference with a "." or ".." path segment (DR-072): it is not valid.
func dotted(ref string) bool {
	name := ref
	if i := strings.Index(name, "@"); i >= 0 {
		name = name[:i]
	}
	if i := strings.Index(name, ":"); i >= 0 {
		name = name[:i]
	}
	for _, seg := range strings.Split(name, "/") {
		if seg == "." || seg == ".." {
			return true
		}
	}
	return false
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
	if err != nil && !absent(err) {
		// a directory that cannot be examined is neither there nor missing
		for _, code := range []string{"feature.reference", "feature.manifest", "feature.options", "feature.dependencies", "feature.adaptation", "feature.ownership"} {
			r.readErr(code, err)
		}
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
		case !ociRef.MatchString(f.ref) || dotted(f.ref):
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

// manifestOf reads the manifest of a project-local Feature as JSON with
// comments, as the Dev Container CLI reads it. A file that cannot be read
// marks the check that needs it (code) as a probe that failed.
func (r *run) manifestOf(code, rel string) (*manifest, string) {
	data, err := r.project.Read(path.Join(rel, "devcontainer-feature.json"))
	if err != nil {
		if errors.Is(err, ErrNotExist) {
			return nil, "manifest_missing"
		}
		r.readErr(code, err)
		return nil, "manifest_invalid"
	}
	var d map[string]any
	if jsonc.Unmarshal(data, &d) != nil || d == nil {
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
		m, why := r.manifestOf("feature.manifest", f.rel)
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
	b, _ := json.Marshal(v)
	want := string(b) // once: the work is linear in the list and the value
	for _, e := range list {
		if got, _ := json.Marshal(e); string(got) == want {
			return true
		}
	}
	return false
}

// declaredOptions returns the options a Feature declares and whether the
// declaration was examined: a registry Feature outside the catalog is not read
// offline (DR-072) and a local manifest that is missing or invalid is not examined.
func (r *run) declaredOptions(ref, rel string, local bool) (decl map[string]any, examined bool) {
	if local {
		m, why := r.manifestOf("feature.options", rel)
		if why != "" {
			return nil, false
		}
		return m.options, true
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
			return o, true
		}
	}
	return nil, false
}

func (r *run) checkOptions() {
	type bad struct{ reason, ref string }
	var found []bad
	checked, unexamined := 0, 0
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
		opts, isMap := f.opts.(map[string]any)
		if text, short := f.opts.(string); short {
			opts, isMap = map[string]any{"version": text}, true // the short form names the option version
		}
		if !isMap {
			continue
		}
		decl, examined := r.declaredOptions(f.ref, rel, local)
		if !examined {
			if local {
				unexamined++ // a manifest that is missing or invalid: feature.manifest names it
			}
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
	switch {
	case checked == 0:
		r.skip("feature.options", "not_applicable")
		return
	case len(found) == 0 && unexamined > 0:
		r.skip("feature.options", "prerequisite_failed")
		return
	case len(found) == 0:
		r.passed("feature.options", "layer:project", r.cfg)
	}
	for _, b := range found {
		r.failed("feature.options", b.reason, b.ref, "layer:project", r.cfg+"#features")
	}
}

// checkDependencies follows DR-044: the dependency graph of the local Features
// is searched once, depth first with three colours, so that the work grows
// with the number of Features and dependencies and never with the number of paths.
func (r *run) checkDependencies() {
	lf := r.localFeatures()
	if len(lf) == 0 {
		r.skip("feature.dependencies", "not_applicable")
		return
	}
	type bad struct{ reason, ref string }
	set := map[bad]bool{}
	// The graph is keyed by the directory, so that two spellings are one Feature. A local Feature that is only
	// named by dependsOn is installed too: its manifest is examined like that of a selected one.
	graph := map[string][]string{}
	name := map[string]string{}
	var queue []string
	visit := func(rel, ref string) {
		if _, known := name[rel]; !known {
			name[rel] = ref
			queue = append(queue, rel)
		}
	}
	for _, f := range lf {
		visit(f.rel, f.ref)
	}
	unexamined := 0
	for i := 0; i < len(queue); i++ {
		if r.cancelled() {
			return
		}
		rel := queue[i]
		m, why := r.manifestOf("feature.dependencies", rel)
		if why != "" {
			unexamined++
			continue
		}
		graph[rel] = nil
		deps := make([]string, 0, len(m.deps))
		for d := range m.deps {
			deps = append(deps, d)
		}
		sort.Strings(deps)
		for _, d := range deps {
			switch {
			case strings.HasPrefix(d, "./"):
				if to, dir, esc := r.localDir(d); esc || !dir {
					set[bad{"local_missing", name[rel]}] = true
				} else {
					graph[rel] = append(graph[rel], to)
					visit(to, d)
				}
			case !ociRef.MatchString(d) || dotted(d):
				set[bad{"invalid_reference", name[rel]}] = true
			}
		}
	}
	for _, n := range cyclic(graph) {
		set[bad{"cycle", name[n]}] = true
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
	if len(found) == 0 && unexamined > 0 {
		r.skip("feature.dependencies", "prerequisite_failed")
		return
	}
	if len(found) == 0 {
		r.passed("feature.dependencies", "layer:project", r.cfg)
	}
	for _, b := range found {
		r.failed("feature.dependencies", b.reason, b.ref, "layer:project", r.cfg+"#features")
	}
}

// cyclic returns the nodes from which a cycle is reachable, in byte order. It
// is a three-colour depth-first search without recursion: each node and edge
// is visited once, so a graph of n nodes costs O(n + edges) and a deep chain
// costs no stack.
func cyclic(graph map[string][]string) []string {
	const (
		unseen = iota
		open
		done
	)
	state := map[string]int{}
	reaches := map[string]bool{}
	type frame struct {
		node string
		next int
	}
	nodes := make([]string, 0, len(graph))
	for n := range graph {
		nodes = append(nodes, n)
	}
	sort.Strings(nodes)
	for _, root := range nodes {
		if state[root] != unseen {
			continue
		}
		state[root] = open
		stack := []frame{{node: root}}
		for len(stack) > 0 {
			top := &stack[len(stack)-1]
			edges := graph[top.node]
			if top.next < len(edges) {
				m := edges[top.next]
				top.next++
				switch state[m] {
				case open:
					reaches[top.node] = true
				case unseen:
					state[m] = open
					stack = append(stack, frame{node: m})
				case done:
					if reaches[m] {
						reaches[top.node] = true
					}
				}
				continue
			}
			state[top.node] = done
			finished := top.node
			stack = stack[:len(stack)-1]
			if len(stack) > 0 && reaches[finished] {
				reaches[stack[len(stack)-1].node] = true
			}
		}
	}
	var out []string
	for _, n := range nodes {
		if reaches[n] {
			out = append(out, n)
		}
	}
	return out
}

var (
	catalogVar = regexp.MustCompile(`(?m)^(AIBOX_FEATURE_[A-Z_]+)='([^']*)'$`)
	pinnedRow  = regexp.MustCompile(`(?m)^\s*([0-9][0-9A-Za-z.+-]*)/(amd64|arm64)\) sha256=(\S+?)\s*;;`)
	hex64      = regexp.MustCompile(`^[0-9a-f]{64}$`)
)

func (r *run) checkAdaptation() {
	type unit struct {
		f    localFeature
		text string
	}
	var lf []unit
	for _, f := range r.localFeatures() {
		text, err := r.project.Read(path.Join(f.rel, "lib/catalog.sh"))
		switch {
		case err == nil:
			lf = append(lf, unit{f, string(text)})
		case !errors.Is(err, ErrNotExist):
			// a catalog that is there and cannot be read is a probe that failed, not a Feature without one
			r.readErr("feature.adaptation", err)
			r.readErr("feature.ownership", err)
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
	unexamined := 0
	for _, u := range lf {
		f, text := u.f, u.text
		m, why := r.manifestOf("feature.adaptation", f.rel)
		if why != "" {
			unexamined++
			continue
		}
		vars := map[string]string{}
		for _, g := range catalogVar.FindAllStringSubmatch(text, -1) {
			vars[g[1]] = g[2]
		}
		versions := strings.Fields(vars["AIBOX_FEATURE_VERSIONS"])
		// DR-073: the option version must exist and its enum equal the versions of lib/catalog.sh.
		vo, _ := m.options["version"].(map[string]any)
		enum, hasEnum := vo["enum"].([]any)
		if !hasEnum {
			found = append(found, bad{"catalog_enum_mismatch", f.ref})
			continue
		}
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
		def := vars["AIBOX_FEATURE_DEFAULT_VERSION"]
		listed := false
		for _, v := range versions {
			if v == def {
				listed = true
			}
		}
		if declared, has := vo["default"]; has && fmt.Sprint(declared) != def {
			listed = false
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
		install, ierr := r.project.Read(path.Join(f.rel, "install.sh"))
		if ierr != nil && !errors.Is(ierr, ErrNotExist) {
			r.readErr("feature.adaptation", ierr)
		}
		pinned := map[[2]string]string{}
		for _, g := range pinnedRow.FindAllStringSubmatch(string(install), -1) {
			pinned[[2]string{g[1], g[2]}] = g[3]
		}
		// install.sh pins amd64 and arm64 only (pinnedRow): any other architecture has no digest, whatever the version,
		// so the work is linear in the versions and never versions times targets.
		problem := ""
		if len(archSet) == 0 {
			problem = "digest_missing" // a catalog without a target pins nothing
		}
		var archs []string
		for a := range archSet {
			if a == "amd64" || a == "arm64" {
				archs = append(archs, a)
			} else {
				problem = "digest_missing"
			}
		}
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
	switch {
	case len(found) == 0 && unexamined > 0:
		r.skip("feature.adaptation", "prerequisite_failed")
	case len(found) == 0:
		r.passed("feature.adaptation", "layer:project", r.cfg)
	}
	sort.SliceStable(found, func(i, j int) bool { return found[i].ref < found[j].ref })
	for _, b := range found {
		r.failed("feature.adaptation", b.reason, b.ref, "layer:project", r.cfg+"#features")
	}
	switch {
	case len(own) == 0 && unexamined > 0:
		r.skip("feature.ownership", "prerequisite_failed")
	case len(own) == 0:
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

// lockEntries reads the lock file: the entries, a state of "", "missing" or
// "malformed". An entry without a `resolved` member of the form
// <reference>@sha256:<64 hexadecimal digits> makes the file malformed (DR-074).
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
	if jsonc.Unmarshal(data, &doc) != nil {
		return nil, "malformed"
	}
	entries, ok := doc["features"].(map[string]any)
	if !ok {
		return nil, "malformed"
	}
	for key, e := range entries {
		m, ok := e.(map[string]any)
		resolved, _ := m["resolved"].(string)
		if !ok || !resolvedForm.MatchString(resolved) {
			return nil, "malformed"
		}
		// the part before the digest is the reference of the entry: a lock that names another repository is not its lock
		if ociRef.MatchString(key) && untagged(resolved) != untagged(key) {
			return nil, "malformed"
		}
	}
	return entries, ""
}

// untagged is a reference without its tag and digest.
func untagged(ref string) string {
	if i := strings.Index(ref, "@"); i >= 0 {
		ref = ref[:i]
	}
	if i := strings.LastIndex(ref, ":"); i >= 0 && !strings.Contains(ref[i:], "/") {
		ref = ref[:i]
	}
	return ref
}

var resolvedForm = regexp.MustCompile(`@sha256:[0-9a-f]{64}$`)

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

// registryStates maps the states of the registry client to the status and the
// reason of the finding (doctor@v3 readOnly.probes.online.reasons).
var registryStates = map[string]struct{ status, why string }{
	"changed": {Failed, "digest_changed"}, "token_changed": {Failed, "digest_changed"},
	"unreachable": {Unavailable, "registry_unreachable"}, "token_huge": {Unavailable, "registry_unreachable"},
	"token_endless": {Unavailable, "registry_unreachable"}, "garbage": {Unavailable, "registry_unreachable"},
	"redirect_userinfo": {Unavailable, "registry_unreachable"},
	"auth_required":     {Unavailable, "registry_auth_required"}, "foreign_realm": {Unavailable, "registry_auth_required"},
	"http_realm": {Unavailable, "registry_auth_required"}, "second_401": {Unavailable, "registry_auth_required"},
}

// tagOrDigest reports a reference that names a tag or a digest.
var tagOrDigest = regexp.MustCompile(`(:[A-Za-z0-9._-]+|@sha256:[0-9a-f]{64})$`)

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
	// DR-074: a reference is compared only where the lock file has a usable
	// entry for it and it names a tag or a digest; where nothing was compared
	// the finding is skipped, never passed.
	var entries map[string]any
	if r.defn != nil {
		if e, state := r.lockEntries(); state == "" {
			entries = e
		}
	}
	lock := map[string]string{}
	for ref, e := range entries {
		if m, ok := e.(map[string]any); ok {
			lock[ref] = fmt.Sprint(m["resolved"])
		}
	}
	lp := r.lockPath()
	type result struct {
		ref, status, why string
	}
	var out []result
	var ask []string
	skipped := map[string]string{}
	if r.defn != nil {
		for _, ref := range r.registryRefs() {
			last := ref[strings.LastIndex(ref, "/")+1:]
			switch _, usable := lock[ref]; {
			case dotted(ref):
			case !tagOrDigest.MatchString(last):
				skipped[ref] = "not_applicable"
			case !usable:
				skipped[ref] = "prerequisite_failed"
			default:
				ask = append(ask, ref)
			}
		}
	}
	states := r.facts.RegistryStates(ask, lock)
	compared := 0
	for ref, why := range skipped {
		out = append(out, result{ref, Skipped, why})
	}
	for ref, st := range states {
		if _, no := skipped[ref]; no {
			continue
		}
		if st == "same" || st == "token_same" {
			compared++
			continue
		}
		known, ok := registryStates[st]
		if !ok {
			known = struct{ status, why string }{Unavailable, "registry_unreachable"}
		}
		out = append(out, result{ref, known.status, known.why})
	}
	sort.Slice(out, func(i, j int) bool { return out[i].ref < out[j].ref })
	switch {
	case len(out) == 0 && compared > 0:
		r.passed(code, "probe:registry", "")
	case len(out) == 0:
		// nothing was asked of a registry: not a pass
		r.skip(code, "not_applicable")
	}
	for _, o := range out {
		r.add(r.mk(code, o.status, o.why, o.ref, "probe:registry", lp))
	}
}

func (r *run) checkMounts() {
	const prefix = "${localWorkspaceFolder}/"
	var bad []string
	unseen := false
	mounts, _ := r.defn["mounts"].([]any)
	for _, m := range mounts {
		src := ""
		switch x := m.(type) {
		case string:
			// the member source and its alias src; source wins where both are there
			var source, alias string
			for _, kv := range strings.Split(x, ",") {
				if k, v, ok := strings.Cut(kv, "="); ok && k == "source" {
					source = v
				} else if ok && k == "src" {
					alias = v
				}
			}
			if src = source; src == "" {
				src = alias
			}
		case map[string]any:
			if s, ok := x["source"].(string); ok {
				src = s
			} else if s, ok := x["src"].(string); ok {
				src = s
			}
		default:
			continue
		}
		if rel, ok := strings.CutPrefix(src, prefix); ok {
			// a link whose target does not exist is a missing source, as a missing path is
			if _, err := r.project.Stat(path.Clean(rel)); errors.Is(err, ErrNotExist) || errors.Is(err, ErrDangling) {
				bad = append(bad, rel)
			} else if err != nil {
				unseen = true // outside the project or not readable: doctor did not look at it
			}
		}
	}
	switch {
	case len(bad) == 0 && unseen:
		r.add(r.mk("assets.mount-sources", Unavailable, "probe_failed", "", "layer:project", r.cfg+"#mounts"))
	case len(bad) == 0:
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
		// DR-077: only a Feature whose install record is defined, and only in the container of this project.
		var ids []string
		unexamined := 0
		if r.facts.OwnContainer(r.defnBytes) {
			ids, unexamined = r.selectedFeatureIDs()
		}
		var miss []string
		for _, id := range ids {
			if !r.facts.InstalledFeature(id) {
				miss = append(miss, id)
			}
		}
		switch {
		case len(miss) == 0 && unexamined > 0:
			r.skip(c, "prerequisite_failed") // the identifier of a Feature is in a manifest that is missing or invalid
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

// selectedFeatureIDs are the identifiers of the Features of the catalog and the project-local Features,
// and the number of the local Features whose manifest gives no usable identifier.
func (r *run) selectedFeatureIDs() (ids []string, unexamined int) {
	if r.defn == nil {
		return nil, 0
	}
	for _, f := range r.refs() {
		switch {
		case strings.HasPrefix(f.ref, "./"):
			// the record of a project-local Feature is defined only for a Feature that holds lib/aibox-feature.sh
			if rel, dir, esc := r.localDir(f.ref); !esc && dir {
				if k, err := r.project.Stat(path.Join(rel, "lib/aibox-feature.sh")); err == nil && k == KindFile {
					if m, why := r.manifestOf("feature.installed", rel); why == "" && m.id != "" && !strings.Contains(m.id, "/") {
						ids = append(ids, "local/"+m.id)
					} else {
						unexamined++
					}
				}
			}
		default:
			if id, ok := catalogID(f.ref); ok {
				ids = append(ids, id)
			}
		}
	}
	sort.Strings(ids)
	return ids, unexamined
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
	if len(thresholds) == 0 {
		r.skip(code, "not_configured")
		return
	}
	cg, ok := r.facts.Cgroup()
	reading := map[string]int64{"memory_mib_warn": cg.MemoryMiB, "oom_kill_warn": cg.OOMKills, "process_count_warn": cg.Processes}
	unread := !ok
	for k := range thresholds {
		if reading[k] == Unread {
			unread = true // a metric that cannot be read is unavailable, never 0
		}
	}
	if unread {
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
	case "crashed":
		// DR-078: a launcher that exits with an error or hangs says nothing about its version
		r.add(r.mk("runtime.devcontainer-cli", Unavailable, "probe_failed", "", "probe:engine", ""))
	default:
		r.passed("runtime.devcontainer-cli", "probe:engine", "")
	}
	down := op.Engine == "down"
	hung := op.Engine == "unresponsive" // a probe that reached its bound says nothing about the engine
	changed := op.Endpoint == "changed"
	unreadable := op.Endpoint == "unreadable"
	if down || hung {
		if hung {
			r.add(r.mk("runtime.engine", Unavailable, "probe_failed", "", "probe:engine", ""))
		} else {
			r.failed("runtime.engine", "engine_unreachable", "", "probe:engine", "")
		}
		r.skip("runtime.endpoint", "prerequisite_failed")
	} else {
		r.passed("runtime.engine", "probe:engine", "")
		switch {
		case changed:
			r.failed("runtime.endpoint", "fingerprint_changed", "", "probe:engine", "")
		case unreadable:
			// the engine answered but its endpoint could not be read: not a change of the endpoint
			r.add(r.mk("runtime.endpoint", Unavailable, "probe_failed", "", "probe:engine", ""))
		default:
			r.passed("runtime.endpoint", "probe:engine", "")
		}
	}
	switch {
	case down || hung || changed || unreadable || r.defn == nil:
		// DR-025: no environment can be found without an engine, a trusted endpoint and a loadable definition
		r.skip("environment.state", "prerequisite_failed")
		r.skip("environment.drift", "prerequisite_failed")
	case op.EnvironmentsUnreadable:
		r.add(r.mk("environment.state", Unavailable, "probe_failed", "", "probe:engine", ""))
		r.skip("environment.drift", "prerequisite_failed")
	case op.Environments > 1:
		r.failed("environment.state", "ambiguous", "", "probe:engine", "")
		r.skip("environment.drift", "prerequisite_failed")
	default:
		r.passed("environment.state", "probe:engine", "")
		switch {
		case op.Drift:
			r.failed("environment.drift", "input_changed", "", "probe:engine", "")
		case op.Environments == 1 && (op.NoCreationRecord || op.RecordsUnreadable):
			// without a readable record of the creation the inputs of the container are unknown
			r.add(r.mk("environment.drift", Unavailable, "probe_failed", "", "probe:engine", ""))
		default:
			r.passed("environment.drift", "probe:engine", "")
		}
	}
	recs := append([]string(nil), op.Interrupted...)
	sort.Strings(recs)
	switch {
	case op.RecordsUnreadable:
		r.add(r.mk("operation.records", Unavailable, "probe_failed", "", "probe:records", ""))
	default:
		if len(recs) == 0 {
			r.passed("operation.records", "probe:records", "")
		}
		for _, rec := range recs {
			r.failed("operation.records", "interrupted", rec, "probe:records", "")
		}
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
