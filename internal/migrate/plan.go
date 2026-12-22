package migrate

import (
	"encoding/json"
	"fmt"
	"regexp"
	"sort"
	"strings"
)

// PlanInput is everything the plan is a function of (MG-010): the project files, the decisions file and the facts of
// the test seams. The plan reads files only; it starts no process and writes nothing (MG-003).
type PlanInput struct {
	FS SourceFS
	// DisplayRoot is the canonical project root as the plan records it.
	DisplayRoot string
	// Decisions is the content of the decisions file, nil for the defaults.
	Decisions *string
	// DecisionsProblem is a reason that the adapter found before it could pass the content (outside the project, too large, unreadable).
	DecisionsProblem string
	// OtherOpen reports a journal of another plan of the same project root that is in progress, being rolled back or damaged (MG-088).
	OtherOpen func(planID string) bool
}

// PlanError is a failure that has no plan: the root is not a v0 project, or the pinned version is outside the line.
type PlanError struct {
	Code, Category, Message, NextAction string
}

// Plan is the reviewable plan: its document, its digest and the contents of the outputs that the digest names.
type Plan struct {
	Doc      *Obj
	PlanID   string
	Digest   string
	Findings []Finding
	// Texts holds the content of every output by project path; Private by path below the private folder of the migration.
	Texts   map[string]string
	Private map[string]string
}

// PlanOutput is one output of the plan, read from the document.
type PlanOutput struct {
	Path, Kind, Mode, SHA256, Action string
	Before                           *string
}

// Outputs lists the outputs of a plan document in plan order.
func Outputs(doc *Obj) []PlanOutput {
	var out []PlanOutput
	for _, x := range asList(doc.M["outputs"]) {
		o := asObj(x)
		po := PlanOutput{Path: strOr(o.M["path"], ""), Kind: strOr(o.M["kind"], ""), Mode: strOr(o.M["mode"], "0644"), SHA256: strOr(o.M["sha256"], ""), Action: strOr(o.M["action"], "")}
		if b, ok := o.M["before"].(string); ok {
			po.Before = &b
		}
		out = append(out, po)
	}
	return out
}

// PrivateOutput is one private output of a plan document.
type PrivateOutput struct{ Path, SHA256, Mode string }

// PrivateOutputs lists the private outputs of a plan document.
func PrivateOutputs(doc *Obj) []PrivateOutput {
	var out []PrivateOutput
	for _, x := range asList(doc.M["privateOutputs"]) {
		o := asObj(x)
		out = append(out, PrivateOutput{strOr(o.M["path"], ""), strOr(o.M["sha256"], ""), strOr(o.M["mode"], "0600")})
	}
	return out
}

func docString(doc *Obj, path string) string {
	v, _ := getPath(doc, path)
	s, _ := v.(string)
	return s
}

// ---------------------------------------------------------------- decisions

var processkitRefRE = regexp.MustCompile(`^[a-z0-9.-]+(:[0-9]+)?/[a-z0-9._/-]+([:@][A-Za-z0-9._:-]+)?$`)

func loadDecisions(raw *string, problem string, fs *[]Finding) Decisions {
	d := Decisions{HomeMode: "retain"}
	if problem != "" {
		*fs = append(*fs, newFinding("decisions_invalid", problem, "decisions", "plan", ""))
		return d
	}
	if raw == nil {
		return d
	}
	jv, err := parseJSON([]byte(*raw))
	if err != nil {
		*fs = append(*fs, newFinding("decisions_invalid", "json", "decisions", "plan", ""))
		return d
	}
	j, ok := jv.(*Obj)
	ok = ok && j.M["schemaVersion"] == "aibox.migration-decisions/v1"
	if ok {
		for _, k := range j.Keys {
			if k != "schemaVersion" && k != "home" && k != "processkitFeature" {
				ok = false
			}
		}
	}
	mode := "retain"
	pk := ""
	if ok {
		if hv, has := j.M["home"]; has {
			h, isObj := hv.(*Obj)
			ok = isObj
			if isObj {
				for _, k := range h.Keys {
					if k != "mode" {
						ok = false
					}
				}
				if m, has := h.M["mode"]; has {
					ms, isStr := m.(string)
					ok = ok && isStr && (ms == "retain" || ms == "new-home")
					mode = ms
				}
			}
		}
	}
	if ok {
		if p, has := j.M["processkitFeature"]; has && p != nil {
			ps, isStr := p.(string)
			ok = isStr && processkitRefRE.MatchString(ps)
			pk = ps
		}
	}
	if !ok {
		*fs = append(*fs, newFinding("decisions_invalid", "schema", "decisions", "plan", ""))
		return d
	}
	d.HomeMode = mode
	d.ProcessKitFeature = pk
	return d
}

// ---------------------------------------------------------------- reading helpers

func parseLock(s *src) *Obj {
	text, ok := s.read("aibox.lock", false)
	if !ok {
		return nil
	}
	lock, _, err := parseTOML(text)
	if err != nil {
		s.add(newFinding("source_unparsable", "toml", "aibox.lock", "v0:aibox.lock", ""))
		return nil
	}
	if !lock.Has("aibox") && lock.Has("source") && lock.Has("version") {
		lock = O("aibox", O("cli_version", ""), "processkit", clone(lock))
	}
	return lock
}

func snapshotConfig(s *src, name string) *Obj {
	rel := ".aibox-env/" + name + "/aibox.toml"
	text, ok := s.read(rel, false)
	if !ok {
		return nil
	}
	cfg, line, err := parseTOML(text)
	if err != nil {
		s.add(newFinding("source_unparsable", "toml", fmt.Sprintf("%s:%d", rel, line), "v0:"+rel, ""))
		return nil
	}
	return cfg
}

// snapshotLocalEnvs lists the env files that the snapshots name. It runs before the snapshots are converted, so it reports
// nothing: snapshotConfig does.
func snapshotLocalEnvs(s *src) (files []string) {
	if s.kind(".aibox-env") != KindDir {
		return nil
	}
	names, _ := s.fs.List(".aibox-env")
	for _, n := range names {
		if s.kind(".aibox-env/"+n) != KindDir {
			continue
		}
		cfg, _, err := parseTOML(string(s.bytesOf(".aibox-env/" + n + "/aibox.toml")))
		if err != nil {
			continue
		}
		if f, ok := getOr(cfg, "container.paths.local_env", nil).(string); ok && f != "" {
			files = append(files, f)
		}
	}
	return files
}

var shadowPaths = []string{".config/starship.toml", ".config/yazi", ".config/tmux/tmux.conf", ".config/lnav/config.json"}

var v0HomeEntries = []homeMount{{".ssh", true}, {".vim", false}, {".config", false}, {".cache", false}, {".inputrc", false}, {".local", false}, {".tmux", false}}

var harnessDirs = map[string]string{"claude": ".claude", "codex": ".codex", "gemini": ".gemini", "aider": ".aider", "continue": ".continue", "cursor": ".cursor", "copilot": ".copilot", "opencode": ".opencode", "hermes": ".hermes", "tau": ".tau"}

// harnessDirOrder is the order of the entries in the model's table (the order of the candidate list).
var harnessDirOrder = []string{"claude", "codex", "gemini", "aider", "continue", "cursor", "copilot", "opencode", "hermes", "tau"}

type homeInfo struct {
	present   bool
	entries   []string
	sensitive []string
	shadow    []string
	generated []*Obj
	genState  map[string]string
	cand      map[string]Kind
}

func emptyHome() *homeInfo {
	return &homeInfo{genState: map[string]string{}, cand: map[string]Kind{}}
}

// homeScan looks at the v0 home without walking it: the top-level names, the files that the lock lists as generated
// (one by one, links never followed) and the kind of every entry that v0 could mount.
func homeScan(s *src, homeDir string, lock *Obj) *homeInfo {
	info := emptyHome()
	if s.kind(homeDir) != KindDir {
		return info
	}
	info.present = true
	info.entries, _ = s.fs.List(homeDir)
	gen := objOr(getOr(objOr(getOr(lock, "runtime_home", nil)), "files", nil))
	keys := append([]string(nil), gen.Keys...)
	sort.Strings(keys)
	for _, rel := range keys {
		if s.kind(homeDir+"/"+rel) == KindFile {
			digest, _, err := s.fs.HashFile(homeDir + "/" + rel)
			state := "modified"
			if err == nil && "sha256:"+pyStr(gen.M[rel]) == digest {
				state = "unmodified"
			}
			info.generated = append(info.generated, O("path", rel, "state", state))
			info.genState[rel] = state
		}
	}
	for _, x := range []string{".ssh", ".claude.json", ".claude", ".codex", ".gemini"} {
		if contains(info.entries, x) {
			info.sensitive = append(info.sensitive, x)
		}
	}
	shadow := map[string]bool{}
	for rel := range info.genState {
		for _, sp := range shadowPaths {
			if rel == sp || strings.HasPrefix(rel, sp+"/") {
				shadow[rel] = true
			}
		}
	}
	for rel := range shadow {
		info.shadow = append(info.shadow, rel)
	}
	sort.Strings(info.shadow)
	var cands []string
	for _, m := range v0HomeEntries {
		cands = append(cands, m.entry)
	}
	for _, h := range harnessDirOrder {
		cands = append(cands, harnessDirs[h])
	}
	cands = append(cands, ".claude.json", ".asoundrc", ".cargo/registry", ".cargo/git")
	for _, c := range cands {
		info.cand[c] = s.kind(homeDir + "/" + c)
	}
	return info
}

// homeMounts lists the entries that v0 mounted for this configuration (runtime_home.rs): only entries that exist and are not links.
func homeMounts(e *effective, sel *selected, info *homeInfo, homeDir string, fs *[]Finding) []homeMount {
	want := append([]homeMount(nil), v0HomeEntries...)
	for _, h := range e.harnesses {
		if d, ok := harnessDirs[h]; ok {
			want = append(want, homeMount{d, false})
		}
	}
	if contains(e.harnesses, "claude") {
		want = append(want, homeMount{".claude.json", false})
	}
	if truthy(e.audio.M["enabled"]) {
		want = append(want, homeMount{".asoundrc", false})
	}
	if sel.has("rust") {
		want = append(want, homeMount{".cargo/registry", false}, homeMount{".cargo/git", false})
	}
	var out []homeMount
	seen := map[string]bool{}
	for _, m := range want {
		if seen[m.entry] {
			continue
		}
		seen[m.entry] = true
		switch k := info.cand[m.entry]; k {
		case KindFile, KindDir:
			out = append(out, m)
		case KindSymlink, KindSpecial, KindOutside:
			*fs = append(*fs, newFinding("input_not_read", "home entry is a link or special file; not mounted", homeDir+"/"+m.entry, "v0:"+homeDir, ""))
		}
	}
	return out
}

// boundedWalk lists the regular files below a directory without following links; links and special files become findings.
func boundedWalk(s *src, rel string, limit int) []string {
	var out []string
	stack := []string{rel}
	for len(stack) > 0 {
		cur := stack[len(stack)-1]
		stack = stack[:len(stack)-1]
		names, err := s.fs.List(cur)
		if err != nil {
			s.add(newFinding("input_not_read", "directory not listable", cur, "v0:"+cur, ""))
			continue
		}
		for _, n := range names {
			r := cur + "/" + n
			k := s.kind(r)
			if k == KindDir {
				stack = append(stack, r)
			} else if k == KindFile && s.ownerOK(r) {
				if len(out) == limit {
					s.add(newFinding("plan_too_large", "snapshot files", rel, "v0:"+rel, ""))
					sort.Strings(out)
					return out
				}
				out = append(out, r)
			} else {
				s.add(newFinding("input_not_read", "link, special file or foreign owner", r, "v0:"+rel, ""))
			}
		}
	}
	sort.Strings(out)
	return out
}

func fileModeString(m uint32) string {
	if m&0o111 != 0 {
		return "0755"
	}
	return "0644"
}

// gitignored reports whether a .gitignore of simple patterns (names, globs, anchored paths, directory suffix) ignores the
// file. A line that git does not honour for the file does not count: leading blanks are part of a name, a pattern with a
// final slash names a directory, and `*` of a path pattern stays inside one name (MG-061).
func gitignored(gi, rel string) bool {
	hit := false
	path := strings.Split(rel, "/")
	for _, line := range strings.Split(strings.TrimPrefix(gi, "\ufeff"), "\n") {
		t := strings.TrimRight(line, " \r")
		if t == "" || strings.HasPrefix(t, "#") {
			continue
		}
		neg := strings.HasPrefix(t, "!")
		t = strings.TrimPrefix(t, "!")
		directory := strings.HasSuffix(t, "/")
		t = strings.TrimSuffix(t, "/")
		if strings.HasSuffix(t, "/") {
			continue // git matches nothing with two slashes at the end
		}
		anchored := strings.Contains(t, "/")
		pat := literalEscapes.ReplaceAllString(strings.TrimLeft(t, "/"), "$1")
		last := len(path)
		if directory {
			last-- // only the directories above the file
		}
		ok := false
		if anchored {
			for n := 1; n <= last && !ok; n++ {
				ok = segmentsMatch(path[:n], strings.Split(pat, "/"))
			}
		} else {
			for _, part := range path[:last] {
				ok = ok || fnmatch(part, pat)
			}
		}
		if ok {
			hit = !neg
		}
	}
	return hit
}

// literalEscapes are the escapes of characters that are not wildcards: `\.` is a dot, `\#` a hash.
var literalEscapes = regexp.MustCompile(`\\([^*?\[\\])`)

// segmentsMatch matches a path against a path pattern name by name; `**` stands for any number of names.
func segmentsMatch(path, pat []string) bool {
	if len(pat) == 0 {
		return len(path) == 0
	}
	if pat[0] == "**" {
		if len(pat) == 1 {
			return len(path) > 0 // `x/**` is everything below x, not x
		}
		for n := 0; n <= len(path); n++ {
			if segmentsMatch(path[n:], pat[1:]) {
				return true
			}
		}
		return false
	}
	return len(path) > 0 && fnmatch(path[0], pat[0]) && segmentsMatch(path[1:], pat[1:])
}

// fnmatch is Python fnmatch.fnmatchcase: `*` matches any run (also `/`), `?` one character, `[seq]` and `[!seq]`.
func fnmatch(name, pat string) bool {
	var sb strings.Builder
	sb.WriteString("(?s)^")
	rs := []rune(pat)
	for i := 0; i < len(rs); i++ {
		switch c := rs[i]; c {
		case '*':
			sb.WriteString(".*")
		case '?':
			sb.WriteString(".")
		case '[':
			j := i + 1
			if j < len(rs) && rs[j] == '!' {
				j++
			}
			if j < len(rs) && rs[j] == ']' {
				j++
			}
			for j < len(rs) && rs[j] != ']' {
				j++
			}
			if j >= len(rs) {
				sb.WriteString(`\[`)
			} else {
				stuff := string(rs[i+1 : j])
				stuff = strings.ReplaceAll(stuff, `\`, `\\`)
				if strings.HasPrefix(stuff, "!") {
					stuff = "^" + stuff[1:]
				} else if strings.HasPrefix(stuff, "^") {
					stuff = `\` + stuff
				}
				sb.WriteString("[" + stuff + "]")
				i = j
			}
		default:
			sb.WriteString(regexp.QuoteMeta(string(c)))
		}
	}
	sb.WriteString("$")
	re, err := regexp.Compile(sb.String())
	return err == nil && re.MatchString(name)
}

var v0GitignoreLines = []string{".devcontainer/Dockerfile", ".devcontainer/devcontainer.json"}

func v0Generated(text string) bool {
	return strings.HasPrefix(text, "# Generated by aibox") || strings.HasPrefix(text, "// Generated by aibox")
}

var v0Keys = map[string]bool{"name": true, "dockerComposeFile": true, "service": true, "workspaceFolder": true, "overrideCommand": true, "remoteUser": true, "customizations": true, "postCreateCommand": true, "postStartCommand": true, "portsAttributes": true}

// editedDefinition reports a v0-generated definition with a top-level key that v0 never generates (MG-027).
func editedDefinition(text string) bool {
	var lines []string
	for _, l := range strings.Split(strings.ReplaceAll(text, "\r\n", "\n"), "\n") {
		if !strings.HasPrefix(strings.TrimLeft(l, " \t\v\f"), "//") {
			lines = append(lines, l)
		}
	}
	var top map[string]json.RawMessage
	if err := json.Unmarshal([]byte(strings.Join(lines, "\n")), &top); err != nil {
		return true
	}
	for k := range top {
		if !v0Keys[k] {
			return true
		}
	}
	return false
}

// ---------------------------------------------------------------- the outputs

type outFile struct {
	doc  *Obj // path, kind, text, rows, [mode], then sha256, mode, before, action
	text string
}

func newOutput(p, kind, text string, rows []string, mode string) *Obj {
	o := O("path", p, "kind", kind, "text", text, "rows", strs(rows))
	if mode != "" {
		o.Set("mode", mode)
	}
	return o
}

func strOf(o *Obj, k string) string { s, _ := o.M[k].(string); return s }

func templateMode(rel string) string {
	if rel == "install-tools.sh" {
		return "0755"
	}
	return "0644"
}

// ---------------------------------------------------------------- the plan

// ComputePlan is the plan of `aibox migrate preview`: in place only, a pure function of its input.
func ComputePlan(in PlanInput) (*Plan, *PlanError) {
	s := newSrc(in.FS)
	fsp := &s.findings
	decisions := loadDecisions(in.Decisions, in.DecisionsProblem, fsp)
	tomlText, haveToml := s.read("aibox.toml", false)
	if !haveToml {
		if _, seen := s.sources["aibox.toml"]; !seen {
			return nil, &PlanError{"not_a_v0_project", "invalid_input", "The project root has no aibox.toml.", "edit_configuration"}
		}
	}
	cfg := NewObj()
	if haveToml {
		parsed, line, err := parseTOML(tomlText)
		if err != nil {
			s.add(newFinding("source_unparsable", "toml", fmt.Sprintf("aibox.toml:%d", line), "v0:aibox.toml", ""))
		} else {
			cfg = parsed
		}
	}
	lock := parseLock(s)
	var pinned any
	if lock != nil {
		if v, ok := getPath(lock, "aibox.cli_version"); ok {
			pinned = v
		}
	}
	if legacy, ok := s.read(".aibox-version", false); ok && !truthy(pinned) {
		pinned = strings.TrimSpace(legacy)
	}
	local := NewObj()
	if lt, ok := s.read(".aibox-local.toml", true); ok {
		parsed, _, err := parseTOML(lt)
		if err != nil {
			s.add(newFinding("source_unparsable", "toml", ".aibox-local.toml", "v0:.aibox-local.toml", ""))
		} else {
			local = parsed
		}
	}
	if ps := pyStrOrEmpty(pinned); truthy(pinned) && !strings.HasPrefix(ps, supportedV0+".") {
		return nil, &PlanError{"unsupported_v0_version", "incompatible", "The project is not on the v0 line 0.35.", "read_guide"}
	}
	if !truthy(pinned) {
		s.add(newFinding("v0_version_unknown", "no lock", "aibox.lock", "v0:aibox.lock", ""))
	}
	for _, k := range unknownKeys(cfg, nil, "") {
		s.add(newFinding("unknown_key", "not in v0", safeName(k), "v0:aibox.toml", ""))
	}
	allowedLocal := map[string][]string{"container": {"environment", "extra_volumes"}, "mcp": {"servers", "gateway", "permissions"}}
	for _, k := range local.Keys {
		allowed, known := allowedLocal[k]
		if !known {
			s.add(newFinding("unknown_key", "not in v0", safeName(".aibox-local.toml:"+k), "v0:.aibox-local.toml", ""))
		} else if sub, ok := local.M[k].(*Obj); ok {
			for _, kk := range sub.Keys {
				if !contains(allowed, kk) {
					s.add(newFinding("unknown_key", "not in v0", safeName(".aibox-local.toml:"+k+"."+kk), "v0:.aibox-local.toml", ""))
				}
			}
		}
	}
	e := resolve(cfg, fsp)
	if !userNameRE.MatchString(e.user) {
		s.add(newFinding("invalid_value", "user name", "container.user", "v0:aibox.toml", ""))
	}
	ws := workspaceSection(e)
	validateWorkspace(ws, fsp, "")
	s.localEnvs = append(snapshotLocalEnvs(s), e.paths["local_env"])
	for _, p := range [][2]string{{"devcontainer_json", ".devcontainer/devcontainer.json"}, {"dockerfile", ".devcontainer/Dockerfile"}} {
		if e.paths[p[0]] != p[1] {
			s.add(newFinding("unsupported_output_path", p[0], "container.paths."+p[0], "v0:aibox.toml", ""))
			// a private file is named to the user even where nothing of it would be read
			s.reportPrivate(e.paths[p[0]], "container.paths."+p[0])
		}
	}
	// personal overlay: the private env file is referenced, never copied
	localEnv := ""
	lenv := objOr(objOr(local.M["container"]).M["environment"])
	if lenv.Len() > 0 {
		lrel := e.paths["local_env"]
		k := s.kind(lrel)
		gi, _ := s.read(".gitignore", false)
		switch {
		case k != KindFile:
			if k == KindMissing {
				s.add(newFinding("local_env_not_ignored", "missing", "container.paths.local_env", "v0:.aibox-local.toml", ""))
			} else {
				s.add(newFinding("input_not_read", string(k), "container.paths.local_env", "v0:.aibox-local.toml", ""))
			}
		case !gitignored(gi, lrel):
			s.add(newFinding("local_env_not_ignored", "not ignored", lrel, "v0:.aibox-local.toml", ""))
		default:
			localEnv = lrel
			keys := append([]string(nil), lenv.Keys...)
			sort.Strings(keys)
			s.sources[lrel] = O("path", lrel, "kind", "file", "sha256", nil, "digest", "structure:"+structureOfKeys(keys))
		}
	}
	var touched []string
	features, sel := toolEffective(e, lock, fsp, &touched)
	ai := objOr(cfg.M["ai"])
	var report []Finding
	rep := func(code, path string) {
		report = append(report, newFinding(code, "v0 value reported", path, "v0:aibox.toml", ""))
	}
	anySet := func(paths ...string) bool {
		for _, p := range paths {
			if v, ok := getPath(cfg, p); ok && v != nil {
				return true
			}
		}
		return false
	}
	authority := anySet("ai.execution", "mcp.permissions", "ai.mcp.permissions", "security.acknowledge_seccomp_unconfined")
	harnessTbl := objOr(ai.M["harness"])
	for _, k := range harnessTbl.Keys {
		if objOr(harnessTbl.M[k]).Has("execution") {
			authority = true
		}
	}
	if authority {
		rep("authority_request", "ai.execution / mcp.permissions / security")
	}
	if anySet("mcp.gateway", "ai.mcp.gateway") {
		rep("gateway_manual", "mcp.gateway")
	}
	pk := false
	for _, k := range []string{"processkit", "context", "skills", "agents", "process"} {
		if cfg.Has(k) {
			pk = true
		}
	}
	if ai.Has("agents") || (lock != nil && truthy(lock.M["processkit"])) {
		pk = true
	}
	if pk {
		rep("processkit_recommendation", "processkit")
	}
	for _, k := range objOr(e.latex.M["preview"]).Keys {
		if k != "document" {
			rep("latex_preview_manual", "latex.preview")
			break
		}
	}
	if anySet("integrations.github.credential_helper") {
		rep("credential_helper_manual", "integrations.github.credential_helper")
	}
	if getOr(cfg, "apply.purge_disabled_harness_state", nil) == true || getOr(cfg, "apply.preserve_disabled_harness_state", nil) == false {
		rep("purge_not_carried", "apply")
	}
	mistral := contains(e.harnesses, "mistral") || harnessTbl.Has("mistral")
	for _, x := range asList(ai.M["harnesses"]) {
		if xo, ok := x.(*Obj); ok && xo.M["harness"] == "mistral" {
			mistral = true
		}
	}
	if mistral {
		rep("harness_mistral_manual", "ai.harnesses")
	}
	if getOr(cfg, "aibox.profile", nil) == "headless-runner" {
		rep("profile_headless_runner", "aibox.profile")
	}
	if e.user == "root" {
		rep("root_user_manual", "container.user")
	}
	rep("v0_defaults_not_carried", "container")
	cpath := e.paths["docker_compose_override"]
	if kk := s.kind(cpath); kk == KindFile && s.reportPrivate(cpath, "container.paths.docker_compose_override") {
	} else if kk == KindFile {
		report = append(report, newFinding("compose_override_manual", "file present", "container.paths.docker_compose_override", "v0:"+cpath, ""))
	} else if kk != KindMissing {
		report = append(report, newFinding("input_not_read", string(kk), "container.paths.docker_compose_override", "v0:aibox.toml", ""))
	}
	localMounts := asList(objOr(local.M["container"]).M["extra_volumes"])
	if len(localMounts) > 0 {
		report = append(report, newFinding("local_mounts_manual", "personal mounts", ".aibox-local.toml", "v0:.aibox-local.toml", ""))
	}
	localServers := asList(objOr(local.M["mcp"]).M["servers"])
	if len(localServers) > 0 {
		report = append(report, newFinding("local_mcp_manual", "personal servers", ".aibox-local.toml", "v0:.aibox-local.toml", ""))
	}
	s.findings = append(s.findings, report...)
	// the home: retained in place, or a new empty one
	homeDir := ".aibox-home"
	if s.kind(".aibox-home") == KindMissing && s.kind(".root") != KindMissing {
		homeDir = ".root"
	}
	hk := s.kind(homeDir)
	var hscan *homeInfo
	switch hk {
	case KindSymlink, KindSpecial, KindFile, KindOutside:
		s.add(newFinding("home_unsafe", string(hk), homeDir, "v0:"+homeDir, ""))
		hscan = emptyHome()
	default:
		hscan = homeScan(s, homeDir, lock)
	}
	retain := decisions.HomeMode == "retain"
	if retain && hk == KindMissing {
		s.add(newFinding("home_not_found", "no home below the project", homeDir, "v0:"+homeDir, ""))
	}
	if retain && len(hscan.sensitive) > 0 {
		s.add(newFinding("home_credentials_retained", "personal state", homeDir, "v0:"+homeDir, ""))
	}
	if retain {
		for _, sp := range hscan.shadow {
			if hscan.genState[sp] == "unmodified" {
				s.add(newFinding("home_shadow", "v0 generated file on a v1 override path", homeDir+"/"+sp, "v0:"+homeDir, ""))
			}
		}
	}
	var mountsDefault []homeMount
	if retain {
		mountsDefault = homeMounts(e, sel, hscan, homeDir, fsp)
	}
	ctx := defCtx{homeDir: homeDir, homeMounts: mountsDefault, localEnv: localEnv, hostnameExplicit: getOr(cfg, "container.hostname", nil) != nil, localEnvNames: map[string]bool{}}
	for _, k := range lenv.Keys {
		ctx.localEnvNames[k] = true
	}
	// named environments
	var envs []any
	var outputs []*Obj
	type envDef struct {
		name, dest string
		files      []any
	}
	var envDefs []envDef
	safe := map[string][]string{}
	var names []string
	switch k := s.kind(".aibox-env"); k {
	case KindDir:
		entries, _ := s.fs.List(".aibox-env")
		for _, n := range entries {
			kk := s.kind(".aibox-env/" + n)
			if kk == KindDir {
				names = append(names, n)
			} else if kk == KindSymlink || kk == KindSpecial {
				s.add(newFinding("input_not_read", string(kk), safeName(".aibox-env/"+n), "v0:.aibox-env", ""))
			}
		}
	case KindSymlink, KindSpecial, KindFile:
		s.add(newFinding("input_not_read", string(k), ".aibox-env", "v0:.aibox-env", ""))
	}
	var cur any
	if st, ok := s.read(".aibox-env/state.toml", false); ok {
		if doc, _, err := parseTOML(st); err == nil {
			cur = doc.M["current"]
		} else {
			s.add(newFinding("source_unparsable", "toml", ".aibox-env/state.toml", "v0:.aibox-env/state.toml", ""))
		}
	}
	if len(names) > limitEnvironments {
		s.add(newFinding("plan_too_large", "environments", ".aibox-env", "v0:.aibox-env", ""))
		names = nil
	}
	for _, n := range names {
		if !envNameRE.MatchString(n) {
			s.add(newFinding("environment_name_invalid", "pattern", safeName(".aibox-env/"+n), "v0:.aibox-env", ""))
			continue
		}
		sn := strings.ReplaceAll(strings.ToLower(n), "_", "-")
		safe[sn] = append(safe[sn], n)
	}
	audioAny := truthy(e.audio.M["enabled"])
	snames := make([]string, 0, len(safe))
	for sn := range safe {
		snames = append(snames, sn)
	}
	sort.Strings(snames)
	for _, sn := range snames {
		ns := safe[sn]
		if len(ns) > 1 {
			s.add(newFinding("environment_name_collision", "same v1 name", ".aibox-env/"+ns[0]+" | .aibox-env/"+ns[1], "v0:.aibox-env", ""))
			continue
		}
		n := ns[0]
		// a snapshot without its settings is skipped; say so where it holds files that would have been exported. A folder
		// without them is no snapshot (the frozen case c07 has one, without a finding)
		has := func(name string) bool { return s.kind(".aibox-env/"+n+"/"+name) != KindMissing }
		if !has("aibox.toml") && (has("AGENTS.md") || has("CLAUDE.md") || has("context")) {
			s.add(newFinding("input_not_read", "no aibox.toml in the snapshot", safeName(".aibox-env/"+n), "v0:.aibox-env", ""))
		}
		ecfg := snapshotConfig(s, n)
		if ecfg == nil {
			continue
		}
		for _, k := range unknownKeys(ecfg, nil, "") {
			s.add(newFinding("unknown_key", "not in v0", safeName(".aibox-env/"+n+"/aibox.toml:"+k), "v0:.aibox-env/"+n+"/aibox.toml", ""))
		}
		ee := resolve(ecfg, fsp)
		if !userNameRE.MatchString(ee.user) {
			s.add(newFinding("invalid_value", "user name", safeName(".aibox-env/"+n+"/aibox.toml:container.user"), "v0:.aibox-env/"+n+"/aibox.toml", ""))
		}
		efeat, esel := toolEffective(ee, lock, fsp, &touched)
		ews := workspaceSection(ee)
		validateWorkspace(ews, fsp, "env."+n+".")
		if ee.user == "root" {
			s.add(newFinding("root_user_manual", "snapshot", safeName(".aibox-env/"+n), "v0:aibox.toml", ""))
		}
		ectx := ctx
		ectx.homeMounts = nil
		if retain {
			ectx.homeMounts = homeMounts(ee, esel, hscan, homeDir, fsp)
		}
		ectx.hostnameExplicit = getOr(ecfg, "container.hostname", nil) != nil
		d := buildDefinition(ee, efeat, ews, decisions, fsp, sn, ectx)
		audioAny = audioAny || truthy(ee.audio.M["enabled"])
		stale := false
		if cs, ok := cur.(string); ok && n == cs {
			text, _ := s.read(".aibox-env/"+n+"/aibox.toml", false)
			live, _ := s.sources["aibox.toml"].M["sha256"].(string)
			stale = ShaString(text) != live
			if stale {
				s.add(newFinding("environment_stale", "current snapshot differs from the live files", ".aibox-env/"+n, "v0:.aibox-env", ""))
			}
		}
		var priv []any
		addFile := func(r string) {
			digest, _, err := s.fs.HashFile(r)
			if err != nil || s.fs.Unreadable(r) {
				s.add(newFinding("source_unreadable", "open", safeName(r), "v0:"+r, ""))
				return
			}
			priv = append(priv, O("path", r, "sha256", digest, "mode", fileModeString(s.fs.Mode(r))))
		}
		for _, sub := range []string{"AGENTS.md", "CLAUDE.md"} {
			r := ".aibox-env/" + n + "/" + sub
			if k := s.kind(r); k == KindFile {
				addFile(r)
			} else if k != KindMissing {
				s.add(newFinding("input_not_read", string(k), safeName(r), "v0:.aibox-env", ""))
			}
		}
		cdir := ".aibox-env/" + n + "/context"
		if ck := s.kind(cdir); ck == KindDir {
			for _, r := range boundedWalk(s, cdir, limitEnvironmentFile) {
				addFile(r)
			}
		} else if ck != KindMissing {
			s.add(newFinding("input_not_read", string(ck), safeName(cdir), "v0:.aibox-env", ""))
		}
		def := ".devcontainer/environments/" + sn + "/devcontainer.json"
		curEnv := false
		if cs, ok := cur.(string); ok && n == cs {
			curEnv = true
		}
		envs = append(envs, O("name", n, "safeName", sn, "current", curEnv, "stale", stale, "definition", def, "snapshotFiles", len(priv)))
		outputs = append(outputs, newOutput(def, "definition", Pretty(d), []string{"ENV:.aibox-env/<name>/aibox.toml"}, ""))
		if len(ee.mcpServers) > 0 {
			outputs = append(outputs, newOutput(".devcontainer/aibox-migration/managed-entries."+sn+".json", "managed-entries", Pretty(mcpEntries(ee.mcpServers, fsp, "mcp.servers", "env."+n+".")), []string{"CFG:mcp.servers[].name"}, ""))
		}
		if priv == nil {
			priv = []any{}
		}
		envDefs = append(envDefs, envDef{n, def, priv})
		s.add(newFinding("environment_converted", "snapshot", safeName(".aibox-env/"+n), "v0:.aibox-env", ""))
	}
	d := buildDefinition(e, features, ws, decisions, fsp, "", ctx)
	outputs = append([]*Obj{newOutput(".devcontainer/devcontainer.json", "definition", Pretty(d), []string{"GEN:.devcontainer/devcontainer.json"}, "")}, outputs...)
	dockerfile := templateDockerfile
	if dl, ok := s.readOptional(e.paths["dockerfile_local"], "container.paths.dockerfile_local"); ok && strings.TrimSpace(dl) != "" {
		if secretValue(dl) {
			s.add(newFinding("secret_not_written", "Dockerfile.local", "container.paths.dockerfile_local", "v0:aibox.toml", ""))
		} else {
			dockerfile += "\n# Project-specific layers (from Dockerfile.local, run as root as in v0)\nUSER root\n" + strings.TrimRight(dl, "\n") + "\nUSER ${USERNAME}\n"
		}
	}
	outputs = append(outputs, newOutput(".devcontainer/Dockerfile", "dockerfile", dockerfile, []string{"GEN:.devcontainer/Dockerfile"}, ""))
	outputs = append(outputs, newOutput(".devcontainer/install-tools.sh", "starter", templateInstallTools, nil, templateMode("install-tools.sh")))
	outputs = append(outputs, newOutput(".devcontainer/.gitignore", "starter", templateGitignore, nil, templateMode(".gitignore")))
	if audioAny {
		outputs = append(outputs, newOutput(".devcontainer/audio/asound.conf", "recipe", asoundConf, []string{"CFG:audio.enabled"}, ""))
	}
	if len(e.mcpServers) > 0 {
		outputs = append(outputs, newOutput(".devcontainer/aibox-migration/managed-entries.json", "managed-entries", Pretty(mcpEntries(e.mcpServers, fsp, "mcp.servers", "")), []string{"CFG:mcp.servers[].name"}, ""))
	}
	if giText, ok := s.readOptional(".gitignore", ".gitignore"); ok {
		lines := strings.Split(giText, "\n")
		var kept []string
		for _, l := range lines {
			if !contains(v0GitignoreLines, strings.TrimSpace(l)) {
				kept = append(kept, l)
			}
		}
		if len(kept) != len(lines) {
			s.add(newFinding("gitignore_changed", "v0 generated-file lines", ".gitignore", "v0:.gitignore", ""))
			outputs = append(outputs, newOutput(".gitignore", "gitignore", strings.Join(kept, "\n"), nil, fileModeString(s.fs.Mode(".gitignore"))))
		}
	}
	type privFile struct {
		path, text string
		rows       []string
	}
	var private []privFile
	if len(localServers) > 0 {
		private = append(private, privFile{"private/managed-entries.local.json", Pretty(mcpEntries(localServers, fsp, ".aibox-local.toml", "local.")), []string{"CFG:local.mcp.servers[].name"}})
	}
	if len(localMounts) > 0 {
		proj := composeProject(pyStr(getOr(cfg, "container.name", "aibox")))
		var pm []any
		for i, v := range localMounts {
			if m := convertVolume(v, proj, e.composeElsewhere, fsp, fmt.Sprintf("local.container.extra_volumes[%d]", i)); m != "" {
				pm = append(pm, m)
			}
		}
		if pm == nil {
			pm = []any{}
		}
		private = append(private, privFile{"private/local-mounts.json", Pretty(O("schemaVersion", "aibox.migration-local-mounts/v1", "mounts", pm)), []string{"CFG:local.container.extra_volumes[].source"}})
	}
	for _, ed := range envDefs {
		private = append(private, privFile{"private/export/" + ed.name + ".json", Pretty(O("schemaVersion", "aibox.migration-export/v1", "environment", ed.name, "destination", ed.dest, "files", ed.files)), []string{"ENV:.aibox-env/<name>/context"}})
	}
	// the state of every output in the project
	for _, o := range outputs {
		rel := strOf(o, "path")
		k := s.kind(rel)
		o.Set("sha256", ShaString(strOf(o, "text")))
		o.SetDefault("mode", "0644")
		var before any
		var curText string
		if k == KindFile {
			digest, size, err := s.fs.HashFile(rel)
			if err == nil {
				before = digest
			}
			if b, err := s.fs.ReadFile(rel, limitSourceFileBytes); err == nil && size <= limitSourceFileBytes {
				curText = toValidUTF8(b)
			} else {
				curText = "\x00unreadable"
			}
		}
		o.Set("before", before)
		switch k {
		case KindSymlink, KindSpecial, KindDir, KindOutside:
			s.add(newFinding("destination_unsafe", string(k), rel, "dest:"+rel, ""))
			o.Set("action", "blocked")
		case KindMissing:
			o.Set("action", "create")
		default:
			switch {
			case before == o.M["sha256"]:
				o.Set("action", "unchanged")
			case strOf(o, "kind") == "gitignore" || (v0Generated(curText) && (rel == ".devcontainer/devcontainer.json" || rel == ".devcontainer/Dockerfile")):
				o.Set("action", "replace")
				o.Set("mode", fmt.Sprintf("0%03o", s.fs.Mode(rel)&0o777))
				if strOf(o, "kind") != "gitignore" {
					s.add(newFinding("generated_file_replaced", "v0 header", rel, "v0:"+rel, ""))
				}
				if strings.HasSuffix(rel, "devcontainer.json") && editedDefinition(curText) {
					s.add(newFinding("generated_file_edited", "unknown top-level key", rel, "v0:"+rel, ""))
				}
			default:
				o.Set("action", "blocked")
				s.add(newFinding("destination_exists", "not v0-generated", rel, "dest:"+rel, ""))
			}
		}
	}
	replaces := 0
	for _, o := range outputs {
		if o.M["action"] == "replace" {
			replaces++
		}
	}
	if replaces > 0 || len(private) > 0 {
		s.add(newFinding("backup_may_hold_private_data", "backups and private notes", "state", "plan", ""))
	}
	scan := func(p, text string) {
		if secretValue(text) {
			s.add(newFinding("secret_in_versioned_config", "last-resort scan of an output", safeName(p), "plan", ""))
		}
	}
	for _, o := range outputs {
		scan(strOf(o, "path"), strOf(o, "text"))
	}
	for _, p := range private {
		scan(p.path, p.text)
	}
	if len(outputs) > limitOutputs || len(s.findings) > limitFindings {
		s.findings = append(append([]Finding(nil), s.findings[:limitFindings-1]...), newFinding("plan_too_large", "limit", "", "plan", ""))
	}
	present := presentIDs(cfg, local)
	ts := map[string]bool{}
	for _, t := range touched {
		ts[t] = true
	}
	var touchedSorted []string
	for t := range ts {
		touchedSorted = append(touchedSorted, t)
	}
	sort.Strings(touchedSorted)
	present = append(present, touchedSorted...)
	c := catalog()
	var rowDocs []any
	byDisp := map[string]int{}
	for _, id := range present {
		if r := c.byID[id]; r != nil {
			rowDocs = append(rowDocs, O("id", id, "disposition", r.Disposition))
			byDisp[r.Disposition]++
		}
	}
	if rowDocs == nil {
		rowDocs = []any{}
	}
	homeUser := e.user
	if homeUser == "root" {
		homeUser = "aibox"
	}
	lockShape := "sectioned"
	switch {
	case lock == nil:
		lockShape = "absent"
	case !lock.Has("aibox"):
		lockShape = "flat"
	}
	// ordered outputs
	sorted := append([]*Obj(nil), outputs...)
	sort.SliceStable(sorted, func(i, j int) bool { return strOf(sorted[i], "path") < strOf(sorted[j], "path") })
	sort.SliceStable(private, func(i, j int) bool { return private[i].path < private[j].path })
	var outDocs []any
	var restores, moves []string
	counts := map[string]int{}
	for _, o := range sorted {
		cp := NewObj()
		for _, k := range o.Keys {
			if k != "text" {
				cp.Set(k, o.M[k])
			}
		}
		outDocs = append(outDocs, cp)
		counts[strOf(o, "action")]++
		switch strOf(o, "action") {
		case "replace":
			restores = append(restores, strOf(o, "path"))
		case "create":
			moves = append(moves, strOf(o, "path"))
		}
	}
	if outDocs == nil {
		outDocs = []any{}
	}
	privDocs := []any{}
	for _, p := range private {
		privDocs = append(privDocs, O("path", p.path, "sha256", ShaString(p.text), "mode", "0600", "rows", strs(p.rows)))
	}
	if envs == nil {
		envs = []any{}
	}
	srcFiles := make([]*Obj, 0, len(s.sources))
	for _, v := range s.sources {
		srcFiles = append(srcFiles, v)
	}
	sort.SliceStable(srcFiles, func(i, j int) bool { return strOf(srcFiles[i], "path") < strOf(srcFiles[j], "path") })
	srcDocs := make([]any, len(srcFiles))
	for i, f := range srcFiles {
		srcDocs[i] = f
	}
	generated := []any{}
	for _, g := range hscan.generated {
		generated = append(generated, g)
	}
	mountDocs := []any{}
	for _, m := range mountsDefault {
		mountDocs = append(mountDocs, O("entry", m.entry, "readOnly", m.readOnly))
	}
	if hscan.sensitive == nil {
		hscan.sensitive = []string{}
	}
	if hscan.shadow == nil {
		hscan.shadow = []string{}
	}
	if restores == nil {
		restores = []string{}
	}
	if moves == nil {
		moves = []string{}
	}
	var pinnedDoc any
	if pinned != nil {
		pinnedDoc = pinned
	}
	// the plan repeats a few values of the settings; one that looks like a credential is not written (MG-062)
	shown := func(v any, key string) any {
		if t, ok := v.(string); ok && secretValue(t) {
			s.add(newFinding("secret_not_written", "value of the settings", key, "v0:aibox.toml", ""))
			return "<not written>"
		}
		return v
	}
	v0Doc := O("configSchema", shown(getOr(cfg, "aibox.config_schema", "1.0.0"), "aibox.config_schema"), "apiVersion", shown(getOr(cfg, "apiVersion", "aibox.projectious.work/v1"), "apiVersion"),
		"kind", shown(getOr(cfg, "kind", "AiboxProject"), "kind"), "pinnedVersion", pinnedDoc, "imageVersion", shown(e.imageVersion, "image.version"), "lockShape", lockShape)
	build := func(fs []Finding) (*Obj, []Finding) {
		fs = dedupeFindings(fs)
		blockers := 0
		ackSet := map[string]bool{}
		fdocs := make([]any, len(fs))
		for i, f := range fs {
			fdocs[i] = f.Doc()
			switch f.Class() {
			case "blocker":
				blockers++
			case "acknowledge":
				ackSet[f.Code] = true
			}
		}
		ack := make([]string, 0, len(ackSet))
		for a := range ackSet {
			ack = append(ack, a)
		}
		sort.Strings(ack)
		body := NewObj()
		body.Set("schemaVersion", "aibox.migration-plan/v1").Set("contract", Contract).Set("v0Commit", V0Commit)
		body.Set("v0", v0Doc)
		body.Set("source", O("root", in.DisplayRoot, "files", srcDocs))
		dd := decisions.doc()
		dd.Set("digest", ShaString(Canon(decisions.doc())))
		body.Set("decisions", dd)
		body.Set("home", O("mode", decisions.HomeMode, "directory", homeDir, "target", homePath(homeUser), "user", e.user, "present", hscan.present,
			"sensitive", strs(hscan.sensitive), "generated", generated, "shadow", strs(hscan.shadow), "mounts", mountDocs))
		body.Set("outputs", outDocs).Set("privateOutputs", privDocs).Set("environments", envs)
		byD := NewObj()
		for _, dname := range dispositions {
			byD.Set(dname, byDisp[dname])
		}
		body.Set("coverage", O("catalogRows", len(c.rows), "presentRows", len(rowDocs), "byDisposition", byD, "rows", rowDocs))
		body.Set("findings", fdocs)
		body.Set("counts", O("blockers", blockers, "acknowledgements", len(ack), "create", counts["create"], "replace", counts["replace"], "unchanged", counts["unchanged"]))
		body.Set("rollback", O("pinnedV0", pinnedDoc, "restores", strs(restores), "movesAside", strs(moves)))
		body.Set("activation", O("steps", strs(Steps)))
		conf := O("acknowledges", strs(ack))
		body.Set("confirmation", conf)
		digest := ShaString(Canon(body)) // planId and confirmation.digest are not yet members: the only two that the digest leaves out
		conf.Set("digest", digest)
		body.Set("planId", "mg-"+digest[7:27])
		return body, fs
	}
	body, fs := build(s.findings)
	if in.OtherOpen != nil && in.OtherOpen(strOf(body, "planId")) {
		body, fs = build(append(append([]Finding(nil), s.findings...), newFinding("migration_in_progress", "open journal of another plan", "state", "runtime", "")))
	}
	pl := &Plan{Doc: body, PlanID: strOf(body, "planId"), Digest: docString(body, "confirmation.digest"), Findings: fs, Texts: map[string]string{}, Private: map[string]string{}}
	for _, o := range outputs {
		pl.Texts[strOf(o, "path")] = strOf(o, "text")
	}
	for _, p := range private {
		pl.Private[p.path] = p.text
	}
	return pl, nil
}

func pyStrOrEmpty(v any) string {
	if v == nil {
		return ""
	}
	return pyStr(v)
}
