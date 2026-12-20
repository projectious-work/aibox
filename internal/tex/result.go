package tex

import "sort"

// ResultDocument is a document entry of a tex-result.
type ResultDocument struct {
	Name        string `json:"name"`
	Source      string `json:"source"`
	OutputDir   string `json:"outputDir"`
	PDF         string `json:"pdf"`
	Status      string `json:"status"`
	LastGoodPDF bool   `json:"lastGoodPdf"`
	Published   bool   `json:"published"`
	ExitCode    *int   `json:"exitCode,omitempty"`
	DurationMs  *int64 `json:"durationMs,omitempty"`
	Log         string `json:"log,omitempty"`
}

// Finding is a finding of a tex-result.
type Finding struct {
	ID string `json:"id"`
}

// MissingTool names a command and the catalog Feature that provides it.
type MissingTool struct {
	Tool    string  `json:"tool"`
	Feature *string `json:"feature"`
}

// Result is schemas/tex-result.schema.json.
type Result struct {
	SchemaVersion string           `json:"schemaVersion"`
	Command       string           `json:"command"`
	Status        string           `json:"status"`
	Exit          int              `json:"exit"`
	Engine        *string          `json:"engine"`
	Documents     []ResultDocument `json:"documents"`
	Findings      []Finding        `json:"findings"`
	MissingTools  []MissingTool    `json:"missingTools"`
	Error         *string          `json:"error"`
}

func errp(s string) *string { return &s }

// Outcome of one document attempt: "built", "failed", "timeout" or "missing_source", plus run details.
type Outcome struct {
	Status     string
	ExitCode   *int
	DurationMs *int64
	Log        string
	// LockTimeout: the budget was spent waiting for the lock of the document (latex.lock); a finding `timeout` follows.
	LockTimeout bool
}

// Selection errors.
const (
	ErrConfigInvalid  = "latex_config_invalid"
	ErrNoDocuments    = "no_documents"
	ErrUnknownDoc     = "unknown_document"
	ErrToolchain      = "toolchain_missing"
	ErrCleanOutside   = "clean_outside_cache"
	ErrCacheNA        = "cache_unavailable"
	ErrProjectMissing = "project_not_found"
	ErrWatchEngine    = "unsupported_watch_engine"
)

// Deps are the ports of Build: the toolchain, the file system and the engine.
type Deps struct {
	Have       func(tool string) bool
	LastGood   func(name string) bool
	Run        func(p Plan, d Document) Outcome // called for documents whose source exists
	SourceHere func(source string) bool
}

func sortFindings(f []Finding) []Finding {
	sort.Slice(f, func(i, j int) bool { return f[i].ID < f[j].ID })
	return f
}

// Build runs the build algorithm of latex.build for the selected documents (PV-122 to PV-126, PV-130).
func (c *Contract) Build(cfg any, names []string, workspace string, deps Deps) Result {
	base := Result{SchemaVersion: "aibox.tex-result/v1", Command: "build", Documents: []ResultDocument{}, Findings: []Finding{}, MissingTools: []MissingTool{}}
	v := c.Validate(cfg)
	if !v.OK {
		r := base
		r.Status, r.Exit, r.Error = "config_invalid", 4, errp(ErrConfigInvalid)
		for _, e := range v.Errors {
			r.Findings = append(r.Findings, Finding{e})
		}
		return r
	}
	eng := v.Engine
	if len(v.Documents) == 0 {
		r := base
		r.Status, r.Exit, r.Engine, r.Error = "config_invalid", 4, &eng, errp(ErrNoDocuments)
		return r
	}
	known := map[string]bool{}
	for _, d := range v.Documents {
		known[d.Name] = true
	}
	for _, n := range names {
		if !known[n] {
			r := base
			r.Status, r.Exit, r.Engine, r.Error = "config_invalid", 4, &eng, errp(ErrUnknownDoc)
			return r
		}
	}
	// the order given on the command line (latex.build.order): a name given twice builds once, at its first place;
	// without names, the definition order
	var sel []Document
	if len(names) == 0 {
		sel = append(sel, v.Documents...)
	} else {
		byName := map[string]Document{}
		for _, d := range v.Documents {
			byName[d.Name] = d
		}
		seen := map[string]bool{}
		for _, n := range names {
			if !seen[n] {
				seen[n] = true
				sel = append(sel, byName[n])
			}
		}
	}
	r := base
	r.Engine = &eng
	for _, f := range Findings(v.Options) {
		r.Findings = append(r.Findings, Finding{f})
	}
	doc := func(d Document, st string, good, published bool) ResultDocument {
		return ResultDocument{Name: d.Name, Source: *d.Source, OutputDir: *d.OutputDir, PDF: *d.OutputDir + "/" + d.Name + ".pdf", Status: st, LastGoodPDF: good, Published: published}
	}
	var missing []string
	for _, t := range c.Engines[eng].Requires {
		if !deps.Have(t) {
			missing = append(missing, t)
		}
	}
	if len(missing) > 0 {
		for _, d := range sel {
			r.Documents = append(r.Documents, doc(d, "not_attempted", deps.LastGood(d.Name), false))
		}
		for _, t := range missing {
			r.MissingTools = append(r.MissingTools, MissingTool{Tool: t, Feature: c.ToolFeatures[t]})
		}
		r.Findings = sortFindings(append(r.Findings, Finding{"toolchain_missing"}))
		r.Status, r.Exit = "toolchain_missing", 3
		return r
	}
	bad := false
	for _, d := range sel {
		var oc Outcome
		if !deps.SourceHere(*d.Source) {
			oc = Outcome{Status: "missing_source"}
		} else {
			oc = deps.Run(c.MakePlan(v, d.Name, workspace), d)
		}
		bad = bad || oc.Status != "built"
		rd := doc(d, oc.Status, oc.Status == "built" || deps.LastGood(d.Name), oc.Status == "built")
		rd.ExitCode, rd.DurationMs, rd.Log = oc.ExitCode, oc.DurationMs, oc.Log
		r.Documents = append(r.Documents, rd)
	}
	r.Findings = sortFindings(r.Findings)
	r.Status, r.Exit = "ok", 0
	if bad {
		r.Status, r.Exit = "failed", 1
	}
	return r
}
