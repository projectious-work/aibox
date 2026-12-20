// Package tex implements aibox-tex (workspace-preview@v2 PV-120 to PV-135, PV-187): validation of
// customizations.aibox.latex, command lines, multi-document build, watch, clean, check and the preview manifest.
package tex

import (
	"encoding/json"
	"path"
	"regexp"
	"sort"
	"strings"

	"github.com/projectious-work/aibox/internal/preview"
)

// Engine is one entry of latex.engines.
type Engine struct {
	Flag     *string  `json:"flag"`
	Requires []string `json:"requires"`
	Watch    bool     `json:"watch"`
}

// Validation is latex.validation.
type Validation struct {
	NameRegex string `json:"nameRegex"`
	Limits    struct {
		Documents    int `json:"documents"`
		Options      int `json:"options"`
		OptionLength int `json:"optionLength"`
	} `json:"limits"`
	ForbiddenOptions   []string `json:"forbiddenOptions"`
	ForbiddenWithValue []string `json:"forbiddenWithValue"`
	// AllowedOptions is the rule (PV-235, latex.validation.allowedOptions): an option that is not listed for the
	// engine is refused; the two denylists are for the record.
	AllowedOptions struct {
		Latexmk  []string `json:"latexmk"`
		Tectonic []string `json:"tectonic"`
	} `json:"allowedOptions"`
}

// Contract is the LaTeX part of the embedded contract.
type Contract struct {
	Defaults struct {
		Engine   string `json:"engine"`
		CacheDir string `json:"cache_dir"`
	} `json:"defaults"`
	Engines    map[string]Engine `json:"engines"`
	Validation Validation        `json:"validation"`
	Watch      struct {
		Loop struct {
			PollMilliseconds     int `json:"pollMilliseconds"`
			DebounceMilliseconds int `json:"debounceMilliseconds"`
		} `json:"loop"`
	} `json:"watch"`
	BuildCfg struct {
		TimeoutSeconds struct {
			Default int `json:"default"`
			Min     int `json:"min"`
			Max     int `json:"max"`
		} `json:"timeoutSeconds"`
	} `json:"build"`
	ToolFeatures map[string]*string `json:"-"`
}

// Load returns the LaTeX contract.
func Load() *Contract {
	c := &Contract{}
	pc := preview.Load()
	if err := pc.RawSection("latex", c); err != nil {
		panic("tex: embedded contract: " + err.Error())
	}
	c.ToolFeatures = pc.ToolFeatures
	return c
}

// Document is a normalized document.
type Document struct {
	Name      string  `json:"name"`
	Source    *string `json:"source"`
	OutputDir *string `json:"output_dir"`
}

// Validated is the normalized configuration (fixtures/latex/normalized.golden.json).
type Validated struct {
	OK              bool       `json:"ok"`
	Errors          []string   `json:"errors"`
	Engine          string     `json:"engine"`
	CacheDir        *string    `json:"cache_dir"`
	Options         []string   `json:"options"`
	Documents       []Document `json:"documents"`
	PreviewDocument *string    `json:"preview_document"`
}

// NormPath applies the path rule of latex.validation; nil means the path is unsafe.
func NormPath(v any) *string {
	p, ok := v.(string)
	if !ok || p == "" || len(p) > 256 || strings.ContainsRune(p, 0) || strings.Contains(p, "\\") || strings.HasPrefix(p, "/") || strings.HasPrefix(p, "~") {
		return nil
	}
	var parts []string
	for _, x := range strings.Split(p, "/") {
		if x == "" || x == "." {
			continue
		}
		if x == ".." {
			return nil
		}
		parts = append(parts, x)
	}
	r := strings.Join(parts, "/")
	if r == "" {
		r = "."
	}
	return &r
}

func optNorm(o string) string {
	if strings.HasPrefix(o, "--") {
		return "-" + o[2:]
	}
	return o
}

var optNameRe = regexp.MustCompile(`^[^= ]*`)

func optName(o string) string { return optNameRe.FindString(optNorm(o)) }

// optAllowed reports whether option o is allowed for the engine: after turning a leading `--` into `-` (latexmk
// names only) it equals a name of allowedOptions exactly.
func (v Validation) optAllowed(engine, o string) bool {
	if engine == "tectonic" {
		for _, a := range v.AllowedOptions.Tectonic {
			if o == a {
				return true
			}
		}
		return false
	}
	n := optNorm(o)
	for _, a := range v.AllowedOptions.Latexmk {
		if n == a {
			return true
		}
	}
	return false
}

func has(m map[string]any, key string) bool { _, ok := m[key]; return ok }

// Validate checks a configuration (decoded JSON) against latex.validation (PV-120, PV-121).
func (c *Contract) Validate(cfg any) Validated {
	v := c.Validation
	errs := map[string]bool{}
	m, isMap := cfg.(map[string]any)
	if !isMap {
		errs["unknown_member"] = true
		m = map[string]any{}
	}
	for k := range m {
		switch k {
		case "engine", "cache_dir", "options", "documents", "preview":
		default:
			errs["unknown_member"] = true
		}
	}
	engine := c.Defaults.Engine
	if e, ok := m["engine"]; ok {
		s, _ := e.(string)
		engine = s
	}
	if _, ok := c.Engines[engine]; !ok {
		errs["engine_unsupported"] = true
	}
	var cacheDefault any = c.Defaults.CacheDir
	if x, ok := m["cache_dir"]; ok {
		cacheDefault = x
	}
	cache := NormPath(cacheDefault)
	if cache == nil || *cache == "." {
		errs["cache_dir_unsafe"] = true
		cache = nil
	}
	var opts []string
	if raw, ok := m["options"]; ok {
		list, isList := raw.([]any)
		if !isList {
			errs["option_invalid"] = true
		}
		if len(list) > v.Limits.Options {
			errs["options_too_many"] = true
		}
		skip := false
		for i, x := range list {
			if skip {
				skip = false
				opts = append(opts, x.(string))
				continue
			}
			o, isStr := x.(string)
			if !isStr || o == "" || len(o) > v.Limits.OptionLength || strings.ContainsAny(o, "\x00\r\n") {
				errs["option_invalid"] = true
				if isStr {
					opts = append(opts, o)
				}
				continue
			}
			opts = append(opts, o)
			if engine == "tectonic" && o == "-Z" {
				// two-element form: `-Z` followed by the value that completes an allowed `-Z <value>`
				if i+1 < len(list) {
					if nx, ok := list[i+1].(string); ok && v.optAllowed(engine, "-Z "+nx) {
						skip = true
						continue
					}
				}
				errs["option_forbidden"] = true
				continue
			}
			if !v.optAllowed(engine, o) {
				errs["option_forbidden"] = true
			}
		}
	}
	if opts == nil {
		opts = []string{}
	}
	var docsIn []any
	if raw, ok := m["documents"]; ok {
		docsIn, _ = raw.([]any)
	}
	if len(docsIn) > v.Limits.Documents {
		errs["documents_too_many"] = true
	}
	nameRe := regexp.MustCompile(v.NameRegex)
	names := map[string]bool{}
	docs := []Document{}
	for _, di := range docsIn {
		d, isMap := di.(map[string]any)
		if !isMap {
			errs["unknown_member"] = true
			d = map[string]any{}
		}
		for k := range d {
			if k != "name" && k != "source" && k != "output_dir" {
				errs["unknown_member"] = true
			}
		}
		name, isStr := d["name"].(string)
		if !isStr || !nameRe.MatchString(name) {
			errs["document_name_invalid"] = true
		} else if names[name] {
			errs["document_name_duplicate"] = true
		}
		if isStr {
			names[name] = true
		}
		src := NormPath(d["source"])
		if src == nil {
			errs["document_source_unsafe"] = true
		} else if !strings.HasSuffix(*src, ".tex") {
			errs["document_source_not_tex"] = true
		}
		var out *string
		if raw, ok := d["output_dir"]; ok {
			out = NormPath(raw)
			if out == nil {
				errs["document_output_dir_unsafe"] = true
			}
		} else if cache != nil && isStr {
			s := *cache + "/" + name
			out = &s
		}
		if out != nil && cache != nil && !strings.HasPrefix(*out, *cache+"/") {
			errs["document_output_dir_outside_cache"] = true
		}
		docs = append(docs, Document{Name: name, Source: src, OutputDir: out})
	}
	var outs []string
	for _, d := range docs {
		if d.OutputDir != nil {
			outs = append(outs, *d.OutputDir)
		}
	}
	for i, a := range outs {
		for _, b := range outs[i+1:] {
			if a == b || strings.HasPrefix(a, b+"/") || strings.HasPrefix(b, a+"/") {
				errs["document_output_dir_duplicate"] = true
			}
		}
	}
	var previewDoc *string
	if raw, ok := m["preview"]; ok {
		pv, isMap := raw.(map[string]any)
		if !isMap {
			errs["unknown_member"] = true
			pv = map[string]any{}
		}
		for k := range pv {
			if k != "document" {
				errs["unknown_member"] = true
			}
		}
		if dv, ok := pv["document"]; ok {
			s, isStr := dv.(string)
			if !isStr || !names[s] {
				errs["preview_document_unknown"] = true
			}
			if isStr {
				previewDoc = &s
			}
		}
	}
	list := make([]string, 0, len(errs))
	for e := range errs {
		list = append(list, e)
	}
	sort.Strings(list)
	ok := len(list) == 0
	res := Validated{OK: ok, Errors: list, Engine: engine, CacheDir: cache, Options: opts, Documents: []Document{}, PreviewDocument: previewDoc}
	if ok {
		res.Documents = docs
	}
	return res
}

// Findings returns the shell-escape finding ids of an option list (PV-129).
func Findings(opts []string) []string {
	norm := make([]string, len(opts))
	hit := false
	for i, o := range opts {
		norm[i] = optNorm(o)
		if n := optName(o); n == "-shell-escape" || n == "-shell-restricted" {
			hit = true
		}
	}
	for i, o := range norm {
		if strings.HasPrefix(o, "-Z") && strings.HasPrefix(strings.TrimSpace(o[2:]), "shell-escape") {
			hit = true
		}
		if o == "-Z" && i+1 < len(norm) && strings.HasPrefix(norm[i+1], "shell-escape") {
			hit = true
		}
	}
	if hit {
		return []string{"shell_escape_enabled"}
	}
	return []string{}
}

// Plan is the command line plan of one document (fixtures/latex/plans.golden.json).
type Plan struct {
	Name         string            `json:"name"`
	Engine       string            `json:"engine"`
	Cwd          string            `json:"cwd"`
	Argv         []string          `json:"argv"`
	Env          map[string]string `json:"env"`
	Stage        string            `json:"stage"`
	StagePDF     string            `json:"stagePdf"`
	PublishedPDF string            `json:"publishedPdf"`
	BuildLog     string            `json:"buildLog"`
	TexLog       string            `json:"texLog"`
	State        string            `json:"state"`
	Findings     []string          `json:"findings"`
}

// MakePlan builds the plan of a document of a valid configuration (PV-123, PV-129).
func (c *Contract) MakePlan(v Validated, name, workspace string) Plan {
	var doc Document
	for _, d := range v.Documents {
		if d.Name == name {
			doc = d
		}
	}
	stage := *doc.OutputDir + "/.stage"
	eng := c.Engines[v.Engine]
	var argv []string
	findings := Findings(v.Options)
	if v.Engine == "tectonic" {
		argv = append([]string{"tectonic", "--only-cached", "--outdir", stage}, v.Options...)
	} else {
		argv = []string{"latexmk", *eng.Flag, "-interaction=nonstopmode", "-halt-on-error", "-file-line-error", "-recorder"}
		if len(findings) == 0 {
			argv = append(argv, "-no-shell-escape")
		}
		argv = append(argv, "-outdir="+stage)
		argv = append(argv, v.Options...)
	}
	argv = append(argv, *doc.Source)
	stem := strings.TrimSuffix(path.Base(*doc.Source), path.Ext(*doc.Source))
	cache := *v.CacheDir
	return Plan{Name: name, Engine: v.Engine, Cwd: workspace, Argv: argv,
		Env: map[string]string{"HOME": "<inherited>", "PATH": "<inherited>", "LANG": "C.UTF-8", "TERM": "dumb",
			"TEXMFVAR": workspace + "/" + cache + "/texmf-var", "TEXMFCONFIG": workspace + "/" + cache + "/texmf-config", "openout_any": "p"},
		Stage: stage, StagePDF: stage + "/" + stem + ".pdf", PublishedPDF: *doc.OutputDir + "/" + name + ".pdf",
		BuildLog: cache + "/logs/" + name + ".build.log", TexLog: cache + "/logs/" + name + ".tex.log", State: cache + "/state/" + name + ".json",
		Findings: findings}
}

// ManifestDocument is a document of the preview manifest.
type ManifestDocument struct {
	Name string `json:"name"`
	PDF  string `json:"pdf"`
}

// Manifest is schemas/preview-site.schema.json.
type Manifest struct {
	SchemaVersion string             `json:"schemaVersion"`
	Preferred     *string            `json:"preferred"`
	Documents     []ManifestDocument `json:"documents"`
}

// MakeManifest builds the manifest of a valid configuration (PV-180).
func MakeManifest(v Validated) Manifest {
	m := Manifest{SchemaVersion: "aibox.preview-site/v1", Documents: []ManifestDocument{}}
	for _, d := range v.Documents {
		m.Documents = append(m.Documents, ManifestDocument{Name: d.Name, PDF: (*d.OutputDir)[len(*v.CacheDir)+1:] + "/" + d.Name + ".pdf"})
	}
	if v.PreviewDocument != nil {
		m.Preferred = v.PreviewDocument
	} else if len(m.Documents) > 0 {
		n := m.Documents[0].Name
		m.Preferred = &n
	}
	return m
}

// Decode parses JSON into the generic form that Validate reads.
func Decode(data []byte) (any, error) {
	var v any
	err := json.Unmarshal(data, &v)
	return v, err
}
