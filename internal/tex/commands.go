package tex

import (
	"context"
	"os"
	"os/signal"
	"path"
	"path/filepath"
	"sort"
	"strings"
	"syscall"
	"time"

	"go.yaml.in/yaml/v3"

	"github.com/projectious-work/aibox/internal/preview"
)

func base(cmd string) Result {
	return Result{SchemaVersion: "aibox.tex-result/v1", Command: cmd, Status: "ok", Documents: []ResultDocument{}, Findings: []Finding{}, MissingTools: []MissingTool{}}
}

func (r *Runner) invalid(cmd string) Result {
	res := base(cmd)
	res.Status, res.Exit, res.Error = "config_invalid", 4, errp(ErrConfigInvalid)
	for _, e := range r.V.Errors {
		res.Findings = append(res.Findings, Finding{e})
	}
	return res
}

func (r *Runner) docState(d Document) ResultDocument {
	rd := ResultDocument{Name: d.Name, Source: *d.Source, OutputDir: *d.OutputDir, PDF: *d.OutputDir + "/" + d.Name + ".pdf", Status: "never_built", LastGoodPDF: r.LastGood(d.Name)}
	if st := r.readState(d.Name); st != nil {
		switch st.Status {
		case "built", "failed", "timeout":
			rd.Status = st.Status
		}
	}
	rd.Published = rd.Status == "built"
	return rd
}

// List implements `list` (PV-133); it rewrites the manifest.
func (r *Runner) List() Result {
	if !r.V.OK {
		return r.invalid("list")
	}
	res := base("list")
	eng := r.V.Engine
	res.Engine = &eng
	for _, d := range r.V.Documents {
		res.Documents = append(res.Documents, r.docState(d))
	}
	// PV-129: options that enable shell escape are reported wherever the configuration is read.
	for _, f := range Findings(r.V.Options) {
		res.Findings = append(res.Findings, Finding{f})
	}
	res.Findings = sortFindings(res.Findings)
	if len(r.V.Documents) > 0 {
		if err := r.Prepare(); err == nil {
			_ = r.WriteManifest()
		}
	}
	return res
}

// Clean implements `clean` (PV-131).
func (r *Runner) Clean(names []string, all, deep bool) Result {
	if !r.V.OK {
		return r.invalid("clean")
	}
	res := base("clean")
	eng := r.V.Engine
	res.Engine = &eng
	want := map[string]bool{}
	for _, n := range names {
		want[n] = true
	}
	known := map[string]bool{}
	for _, d := range r.V.Documents {
		known[d.Name] = true
	}
	for _, n := range names {
		if !known[n] {
			res.Status, res.Exit, res.Error = "config_invalid", 4, errp(ErrUnknownDoc)
			return res
		}
	}
	cache := *r.V.CacheDir
	var targets []string
	for _, d := range r.V.Documents {
		if !all && !want[d.Name] {
			continue
		}
		targets = append(targets, *d.OutputDir+"/.stage")
		if deep {
			targets = append(targets, *d.OutputDir+"/"+d.Name+".pdf", cache+"/logs/"+d.Name+".build.log", cache+"/logs/"+d.Name+".tex.log", cache+"/state/"+d.Name+".json")
		}
	}
	if deep {
		targets = append(targets, cache+"/texmf-var", cache+"/texmf-config")
	}
	paths := make([]string, 0, len(targets))
	for _, t := range targets { // every path is resolved first; nothing is deleted if one is refused
		if !strings.HasPrefix(t, cache+"/") {
			res.Status, res.Exit, res.Error = "config_invalid", 4, errp(ErrCleanOutside)
			return res
		}
		p, err := Safe(r.P.Workspace, t)
		if err != nil {
			res.Status, res.Exit, res.Error = "config_invalid", 4, errp(ErrCleanOutside)
			return res
		}
		paths = append(paths, p)
	}
	// clean takes the lock of every selected document first (latex.clean.lock): a document whose lock it does not get
	// within the bound is not cleaned and the command exits 1
	locked := map[string]bool{}
	var releases []func()
	defer func() {
		for _, rel := range releases {
			rel()
		}
	}()
	for _, d := range r.V.Documents {
		if !all && !want[d.Name] {
			continue
		}
		if fi, err := os.Lstat(r.abs(cache + "/state")); err != nil || !fi.IsDir() {
			locked[d.Name] = true // no state directory: no build can hold a lock, and clean creates none
			continue
		}
		rel, err := LockDocument(context.Background(), r.abs(cache+"/state/"+d.Name+".lock"), r.CleanLockWait, r.lockNotice(d.Name))
		if err != nil {
			r.note("clean: " + preview.Sanitize([]byte(d.Name), "data") + " was not cleaned: its lock is held by a running build")
			res.Status, res.Exit = "failed", 1
			continue
		}
		locked[d.Name] = true
		releases = append(releases, rel)
	}
	skip := map[string]bool{}
	for _, d := range r.V.Documents {
		if (all || want[d.Name]) && !locked[d.Name] {
			for _, s := range []string{*d.OutputDir + "/.stage", *d.OutputDir + "/" + d.Name + ".pdf", cache + "/logs/" + d.Name + ".build.log", cache + "/logs/" + d.Name + ".tex.log", cache + "/state/" + d.Name + ".json"} {
				p, err := Safe(r.P.Workspace, s)
				if err == nil {
					skip[p] = true
				}
			}
		}
	}
	for _, p := range paths {
		if !skip[p] {
			_ = os.RemoveAll(p)
		}
	}
	if deep {
		_ = r.WriteManifest() // not Prepare: the texmf directories that were just removed stay removed (PV-131)
	}
	for _, d := range r.V.Documents {
		if all || want[d.Name] {
			res.Documents = append(res.Documents, r.docState(d))
		}
	}
	return res
}

// Check implements `check` (PV-132, PV-187). The returned lines are the text report.
func (r *Runner) Check(errorIDs map[string]bool) (Result, []string) {
	if !r.V.OK {
		return r.invalid("check"), nil
	}
	res := base("check")
	eng := r.V.Engine
	res.Engine = &eng
	var lines []string
	ids := map[string]bool{}
	for _, f := range Findings(r.V.Options) {
		ids[f] = true
	}
	for _, t := range r.C.Engines[eng].Requires {
		if r.Have(t) {
			lines = append(lines, "tool "+t+": present")
		} else {
			res.MissingTools = append(res.MissingTools, MissingTool{Tool: t, Feature: r.C.ToolFeatures[t]})
			ids["toolchain_missing"] = true
			feat := "none (install it yourself)"
			if f := r.C.ToolFeatures[t]; f != nil {
				feat = "Feature " + *f
			}
			lines = append(lines, "tool "+t+": missing ("+feat+")")
		}
	}
	if !r.Have("biber") {
		ids["optional_tool_missing"] = true
		lines = append(lines, "tool biber: missing, optional (Feature latex/biber)")
	}
	for _, d := range r.V.Documents {
		if !r.SourceHere(*d.Source) {
			lines = append(lines, "document "+d.Name+": source "+*d.Source+" is missing")
		}
		res.Documents = append(res.Documents, r.docState(d))
	}
	exp := []string{}
	unread := false // a Compose file that cannot be read gives no statement about the exposure (PV-238, M8)
	for _, cf := range r.P.ComposeFiles() {
		b, err := ReadRegular(cf, 4<<20)
		var doc map[string]any
		services, _ := doc["services"].(map[string]any)
		if err == nil {
			err = yaml.Unmarshal(b, &doc)
			services, _ = doc["services"].(map[string]any)
		}
		if err != nil || services == nil {
			unread = true
			ids["preview_service_absent"] = true
			lines = append(lines, "compose file "+preview.SanitizePath(filepath.Base(cf))+": unreadable or without services; preview exposure not determined")
			continue
		}
		rel, _ := filepath.Rel(r.P.Workspace, filepath.Dir(cf))
		exp = append(exp, Exposure(doc, filepath.ToSlash(rel), *r.V.CacheDir)...)
		if svc, ok := services[ServiceName].(map[string]any); ok {
			for _, m := range mounts(svc) {
				if m.typ == "bind" && !strings.HasPrefix(m.source, "/") {
					ids["preview_lifecycle_approval"] = true
				}
			}
		}
	}
	for _, e := range exp {
		if e != "preview_service_absent" || len(r.P.ComposeFiles()) > 0 {
			ids[e] = true
		}
	}
	if !unread && (len(exp) > 0 || len(r.P.ComposeFiles()) > 0) {
		lines = append(lines, ExposureLine(exp, errorIDs))
	}
	if fi, err := os.Stat(r.abs(*r.V.CacheDir)); err != nil || !fi.IsDir() {
		ids["preview_cache_dir_missing"] = true
	}
	for id := range ids {
		res.Findings = append(res.Findings, Finding{id})
	}
	res.Findings = sortFindings(res.Findings)
	return res, lines
}

// Logs implements `logs NAME [--tail N]` (PV-134).
func (r *Runner) Logs(name string, tail int) (string, bool) {
	var found bool
	for _, d := range r.V.Documents {
		found = found || d.Name == name
	}
	if !found {
		return "", false
	}
	b, err := ReadRegular(r.abs(*r.V.CacheDir+"/logs/"+name+".build.log"), 16<<20)
	if err != nil || len(b) == 0 {
		return "", true
	}
	return preview.Sanitize([]byte(lastLines(b, tail)), "data"), true
}

// WatchOnce reports each build of a watch through emit.
type WatchHandler func(name string, res Result, o Outcome)

func (r *Runner) signature(files []string) map[string][2]int64 {
	m := map[string][2]int64{}
	for _, f := range files {
		if fi, err := os.Stat(r.abs(f)); err == nil {
			m[f] = [2]int64{fi.ModTime().UnixNano(), fi.Size()}
		}
	}
	return m
}

func sameSig(a, b map[string][2]int64) bool {
	if len(a) != len(b) {
		return false
	}
	for k, v := range a {
		if b[k] != v {
			return false
		}
	}
	return true
}

func (r *Runner) watchSet(d Document, p Plan) []string {
	fls := ""
	stem := strings.TrimSuffix(path.Base(*d.Source), ".tex")
	if b, err := ReadRegular(r.abs(p.Stage+"/"+stem+".fls"), 16<<20); err == nil {
		fls = string(b)
	}
	return WatchSet(r.P.Workspace, *r.V.CacheDir, *d.Source, fls)
}

// Watch implements the loop of latex.watch for one document and returns the exit code.
func (r *Runner) Watch(name string, emit func(Result)) int {
	r.Kind = "watch"
	var doc Document
	for _, d := range r.V.Documents {
		if d.Name == name {
			doc = d
		}
	}
	for _, t := range r.C.Engines[r.V.Engine].Requires {
		if !r.Have(t) {
			res, _ := r.Check(nil)
			res.Command, res.Status, res.Exit, res.Error = "watch", "toolchain_missing", 3, errp(ErrToolchain)
			// PV-130: the selected document is not attempted; the check's listing of every document is not the answer to a watch.
			res.Documents = []ResultDocument{}
			if doc.Name != "" {
				rd := r.docState(doc)
				rd.Status, rd.Published = "not_attempted", false
				res.Documents = append(res.Documents, rd)
			}
			emit(res)
			return 3
		}
	}
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	sig := make(chan os.Signal, 1)
	signal.Notify(sig, syscall.SIGINT, syscall.SIGTERM, syscall.SIGHUP)
	defer signal.Stop(sig)
	go func() {
		select {
		case <-sig:
			cancel()
		case <-ctx.Done():
		}
	}()
	if r.Prepare() != nil {
		// a cache directory that cannot be used is a finding, not a silent exit (PV-238)
		r.note("aibox-tex: cache_unavailable")
		res := base("watch")
		eng := r.V.Engine
		res.Engine, res.Status, res.Exit = &eng, "failed", 1
		res.Findings = []Finding{{ErrCacheNA}}
		emit(res)
		return 1
	}
	plan := r.C.MakePlan(r.V, name, r.P.Workspace)
	poll := time.Duration(r.C.Watch.Loop.PollMilliseconds) * time.Millisecond
	deb := time.Duration(r.C.Watch.Loop.DebounceMilliseconds) * time.Millisecond
	build := func() {
		res := base("watch")
		eng := r.V.Engine
		res.Engine = &eng
		var o Outcome
		if !r.SourceHere(*doc.Source) {
			o = Outcome{Status: "missing_source"}
		} else {
			o = r.BuildOne(ctx, name)
		}
		if ctx.Err() != nil {
			return
		}
		rd := r.docState(doc)
		rd.Status, rd.ExitCode, rd.DurationMs, rd.Log = o.Status, o.ExitCode, o.DurationMs, o.Log
		rd.Published = o.Status == "built"
		res.Documents = append(res.Documents, rd)
		if o.Status != "built" {
			res.Status, res.Exit = "failed", 1
		}
		emit(res)
	}
	// A change that happens while a build runs is detected against the signature taken before the build started, and
	// counts from the time of the change (its modification time): exactly one further build follows the running one.
	rebuild := func(set []string) ([]string, map[string][2]int64, time.Time) {
		pre := r.signature(set)
		build()
		set = r.watchSet(doc, plan)
		now := r.signature(set)
		var changed time.Time
		for f, v := range now {
			if old, ok := pre[f]; ok && old != v {
				if mt := time.Unix(0, v[0]); mt.After(changed) {
					changed = mt
				}
			}
		}
		for f := range pre { // a file deleted during the build is a change too (m3)
			if _, ok := now[f]; !ok {
				changed = time.Now()
			}
		}
		if !changed.IsZero() && changed.After(time.Now()) {
			changed = time.Now()
		}
		return set, now, changed
	}
	set, last, changedAt := rebuild([]string{*doc.Source})
	for {
		if !changedAt.IsZero() && time.Since(changedAt) >= deb {
			set, last, changedAt = rebuild(set)
			continue
		}
		select {
		case <-ctx.Done():
			return 0
		case <-time.After(poll):
		}
		now := r.signature(set)
		if !sameSig(now, last) {
			last, changedAt = now, time.Now()
		}
	}
}

// PreviewArgs returns the argument vector of `aibox-tex preview` (the in-container variant).
func (r *Runner) PreviewArgs(port int, hosts []string) []string {
	args := []string{"aibox-pdf-server", "serve", "--root", r.abs(*r.V.CacheDir), "--bind", "127.0.0.1", "--port", itoa(port)}
	sort.Strings(hosts)
	for _, h := range hosts {
		args = append(args, "--allowed-host", h)
	}
	return args
}

func itoa(n int) string {
	if n == 0 {
		return "0"
	}
	var b []byte
	for ; n > 0; n /= 10 {
		b = append([]byte{byte('0' + n%10)}, b...)
	}
	return string(b)
}
