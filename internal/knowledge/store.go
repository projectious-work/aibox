package knowledge

import (
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"path"
	"sort"
	"strings"
)

// Media types of resources.mimeTypes.
const (
	SchemaMIME   = "application/schema+json"
	JSONMIME     = "application/json"
	MarkdownMIME = "text/markdown"
)

// Public addresses of the product resource.
const (
	SiteURL       = "https://projectious-work.github.io/aibox/v1.x/"
	RepositoryURL = "https://github.com/projectious-work/aibox"
)

// ProtocolVersions are the MCP protocol versions that aibox claims (protocol.claimed).
var ProtocolVersions = []string{"2025-06-18", "2025-11-25"}

// URI roots.
const (
	ProductURI       = "aibox://product/" + StoreVersion
	GuideIndexURI    = "aibox://guides/" + StoreVersion + "/index"
	TemplateIndexURI = "aibox://templates/" + StoreVersion + "/index"
)

// Store is the in-memory store: everything is read at start and a read
// touches no file, path or process (OI-050, OI-058).
type Store struct {
	version string

	guideIndex    []byte
	templateIndex []byte
	topics        []guideTopic
	guides        map[string]*loadedGuide
	templates     map[string]*loadedTemplate
	templateOrder []string
	schemas       map[string]*loadedSchema
	schemaOrder   []string
}

type loadedGuide struct {
	topic guideTopic
	body  string
}

type loadedTemplate struct {
	entry templateEntry
	files map[string]string
}

type loadedSchema struct {
	meta  SchemaMeta
	title string
	text  string
}

// Version is the running product version the store reports.
func (s *Store) Version() string { return s.version }

// Load reads the generated store from fsys and applies the running product
// version (without a leading v) to the indexes and metadata. It fails where
// the version is outside the appliesTo range of an item.
func Load(fsys fs.FS, version string) (*Store, error) {
	version = strings.TrimPrefix(version, "v")
	s := &Store{version: version, guides: map[string]*loadedGuide{}, templates: map[string]*loadedTemplate{}, schemas: map[string]*loadedSchema{}}
	readFile := func(name string) ([]byte, error) { return fs.ReadFile(fsys, name) }

	raw, err := readFile(FileGuideIndex)
	if err != nil {
		return nil, fmt.Errorf("knowledge store: %w", err)
	}
	var gi guideIndexDoc
	if err := json.Unmarshal(raw, &gi); err != nil {
		return nil, fmt.Errorf("knowledge store: guide index: %w", err)
	}
	gi.Product.Version = version
	_, perr := parseSemver(strings.TrimPrefix(version, "v"))
	versionParses := perr == nil // a product version that is not semver (a test build) is not checked
	for _, t := range gi.Topics {
		if ok, err := AppliesTo(t.AppliesTo, version); !ok && err == nil || err != nil && versionParses {
			return nil, fmt.Errorf("knowledge store: guide %s does not apply to version %s", t.ID, version)
		}
		body, err := readFile("guide-" + t.ID + ".md")
		if err != nil {
			return nil, fmt.Errorf("knowledge store: %w", err)
		}
		s.guides[t.ID] = &loadedGuide{topic: t, body: string(body)}
	}
	s.topics = gi.Topics
	if s.guideIndex, err = Serialize(gi); err != nil {
		return nil, err
	}

	raw, err = readFile(FileTemplateIndex)
	if err != nil {
		return nil, fmt.Errorf("knowledge store: %w", err)
	}
	var ti templateIndexDoc
	if err := json.Unmarshal(raw, &ti); err != nil {
		return nil, fmt.Errorf("knowledge store: template index: %w", err)
	}
	ti.Product.Version = version
	for _, t := range ti.Templates {
		if ok, err := AppliesTo(t.AppliesTo, version); !ok && err == nil || err != nil && versionParses {
			return nil, fmt.Errorf("knowledge store: template %s does not apply to version %s", t.ID, version)
		}
		lt := &loadedTemplate{entry: t, files: map[string]string{}}
		for _, f := range t.Files {
			data, err := readFile(path.Join("template-"+t.ID, f.Path))
			if err != nil {
				return nil, fmt.Errorf("knowledge store: %w", err)
			}
			lt.files[f.Path] = string(data)
		}
		s.templates[t.ID] = lt
		s.templateOrder = append(s.templateOrder, t.ID)
	}
	if s.templateIndex, err = Serialize(ti); err != nil {
		return nil, err
	}

	raw, err = readFile(FileSchemaList)
	if err != nil {
		return nil, fmt.Errorf("knowledge store: %w", err)
	}
	var list []schemaListEntry
	if err := json.Unmarshal(raw, &list); err != nil {
		return nil, fmt.Errorf("knowledge store: schema list: %w", err)
	}
	for _, e := range list {
		text, err := readFile("schema-" + e.ID + ".json")
		if err != nil {
			return nil, fmt.Errorf("knowledge store: %w", err)
		}
		metaRaw, err := readFile("schema-" + e.ID + ".meta.json")
		if err != nil {
			return nil, fmt.Errorf("knowledge store: %w", err)
		}
		var meta SchemaMeta
		if err := json.Unmarshal(metaRaw, &meta); err != nil {
			return nil, fmt.Errorf("knowledge store: schema meta: %w", err)
		}
		meta.ProductVersion = version
		s.schemas[e.ID] = &loadedSchema{meta: meta, title: e.Title, text: string(text)}
		s.schemaOrder = append(s.schemaOrder, e.ID)
	}
	sort.Strings(s.templateOrder)
	sort.Strings(s.schemaOrder)
	return s, nil
}

// ResourceInfo is one concrete resource of resources/list.
type ResourceInfo struct {
	URI, Name, Title, Description, MIMEType string
	Size                                    int64
}

// TemplateInfo is one entry of resources/templates/list.
type TemplateInfo struct{ URITemplate, Name, Title, Description, MIMEType string }

// Resources returns the concrete resources sorted by URI in byte order
// (resources.list).
func (s *Store) Resources() []ResourceInfo {
	out := []ResourceInfo{
		{URI: ProductURI, Name: "product", Title: "aibox product", Description: "Identity and capability snapshot of this aibox server.", MIMEType: JSONMIME},
		{URI: GuideIndexURI, Name: "guide-index", Title: "Guide index", Description: "The how-to guides of this aibox release.", MIMEType: JSONMIME, Size: int64(len(s.guideIndex))},
		{URI: TemplateIndexURI, Name: "template-index", Title: "Template index", Description: "The file templates of this aibox release.", MIMEType: JSONMIME, Size: int64(len(s.templateIndex))},
	}
	for _, t := range s.topics {
		out = append(out, ResourceInfo{URI: t.URI, Name: "guide-" + t.ID, Title: t.Title, Description: t.Summary, MIMEType: MarkdownMIME, Size: int64(t.Bytes)})
	}
	for _, id := range s.templateOrder {
		e := s.templates[id].entry
		out = append(out, ResourceInfo{URI: e.URI, Name: "template-" + id, Title: e.Title, Description: e.Summary, MIMEType: JSONMIME, Size: int64(e.Bytes)})
	}
	for _, id := range s.schemaOrder {
		sc := s.schemas[id]
		out = append(out, ResourceInfo{URI: sc.meta.URI, Name: "schema-" + id, Title: sc.title, Description: "JSON Schema " + id + ".", MIMEType: SchemaMIME, Size: int64(sc.meta.Bytes)})
	}
	sort.Slice(out, func(i, j int) bool { return out[i].URI < out[j].URI })
	return out
}

// ResourceTemplates returns resources/templates/list in its fixed order.
func ResourceTemplates() []TemplateInfo {
	return []TemplateInfo{
		{URITemplate: "aibox://guides/v1/{topic}", Name: "guide", Title: "Guide by topic", Description: "A how-to guide by topic ID.", MIMEType: MarkdownMIME},
		{URITemplate: "aibox://templates/v1/{template}", Name: "template", Title: "Template by ID", Description: "A file template by ID; its files are read as aibox://templates/v1/{template}/{path}.", MIMEType: JSONMIME},
		{URITemplate: "aibox://schemas/v1/{name}", Name: "schema", Title: "Schema by name", Description: "A JSON Schema by name.", MIMEType: SchemaMIME},
	}
}

// Content is one contents entry of a resource read.
type Content struct {
	URI, MIMEType, Text string
	Meta                map[string]any
}

// Error codes of resources.errors.
const (
	CodeNotFound      = -32002
	CodeInvalidParams = -32602
)

// Data codes of resources.errors.
const (
	DataUnknownTopic    = "unknown_topic"
	DataUnknownTemplate = "unknown_template"
	DataUnknownSchema   = "unknown_schema"
	DataUnknownVersion  = "unknown_version"
	DataInvalidInput    = "invalid_input"
)

// ReadError is the typed error of a resource read: the JSON-RPC code and the
// error.data.code of resources.errors.
type ReadError struct {
	Code     int
	DataCode string
	Message  string
}

func (e *ReadError) Error() string { return e.Message }

// ProductInfo is the capability snapshot of the running server context.
type ProductInfo struct {
	Context string
	Tools   []string
}

type productDoc struct {
	SchemaVersion   string   `json:"schemaVersion"`
	Product         string   `json:"product"`
	ProductVersion  string   `json:"productVersion"`
	StoreVersion    string   `json:"storeVersion"`
	Context         string   `json:"context"`
	ProtocolVersion []string `json:"protocolVersions"`
	Tools           []string `json:"tools"`
	Resources       []string `json:"resources"`
	Site            string   `json:"site"`
	Repository      string   `json:"repository"`
}

// ProductJSON is the body of aibox://product/v1.
func (s *Store) ProductJSON(p ProductInfo) ([]byte, error) {
	tools := append([]string{}, p.Tools...)
	sort.Strings(tools)
	return Serialize(productDoc{
		SchemaVersion: "aibox.product/v1", Product: "aibox", ProductVersion: s.version, StoreVersion: StoreVersion, Context: p.Context,
		ProtocolVersion: append([]string{}, ProtocolVersions...), Tools: tools,
		Resources: []string{GuideIndexURI, ProductURI, TemplateIndexURI}, Site: SiteURL, Repository: RepositoryURL,
	})
}

func (s *Store) meta(sourceDigest string) map[string]any {
	m := map[string]any{"productVersion": s.version, "storeVersion": StoreVersion}
	if sourceDigest != "" {
		m["sourceDigest"] = sourceDigest
	}
	return m
}

// FileMIME is resources.mimeTypes.templateFile.
func FileMIME(name string) string {
	switch strings.ToLower(path.Ext(name)) {
	case ".json":
		return JSONMIME
	case ".md":
		return MarkdownMIME
	case ".sh":
		return "text/x-shellscript"
	}
	return "text/plain"
}

// Read serves one resource by exact lookup in memory (resources.lookup).
func (s *Store) Read(uri string, product ProductInfo) ([]Content, *ReadError) {
	target, rerr := parseURI(uri)
	if rerr != nil {
		return nil, rerr
	}
	notFound := func(code, format string, args ...any) *ReadError {
		return &ReadError{Code: CodeNotFound, DataCode: code, Message: fmt.Sprintf(format, args...)}
	}
	if target.line != StoreVersion {
		return nil, notFound(DataUnknownVersion, "the store line %s does not exist in this release; the store line is %s", target.line, StoreVersion)
	}
	switch target.kind {
	case kindProduct:
		body, err := s.ProductJSON(product)
		if err != nil {
			return nil, &ReadError{Code: -32603, DataCode: DataInvalidInput, Message: "the product resource cannot be built"}
		}
		return []Content{{URI: ProductURI, MIMEType: JSONMIME, Text: string(body), Meta: s.meta("")}}, nil
	case kindGuideIndex:
		return []Content{{URI: GuideIndexURI, MIMEType: JSONMIME, Text: string(s.guideIndex), Meta: s.meta("")}}, nil
	case kindTemplateIndex:
		return []Content{{URI: TemplateIndexURI, MIMEType: JSONMIME, Text: string(s.templateIndex), Meta: s.meta("")}}, nil
	case kindGuide:
		g, ok := s.guides[target.id]
		if !ok {
			return nil, notFound(DataUnknownTopic, "no guide has the topic ID %s in this release", target.id)
		}
		return []Content{{URI: g.topic.URI, MIMEType: MarkdownMIME, Text: g.body, Meta: s.meta(g.topic.SourceDigest)}}, nil
	case kindTemplate:
		t, ok := s.templates[target.id]
		if !ok {
			return nil, notFound(DataUnknownTemplate, "no template has the ID %s in this release", target.id)
		}
		if target.file != "" {
			text, ok := t.files[target.file]
			if !ok {
				return nil, notFound(DataUnknownTemplate, "the template %s has no such file", target.id)
			}
			meta := s.meta(t.entry.SourceDigest)
			meta["sha256"] = digestOf([]byte(text))
			return []Content{{URI: t.entry.URI + "/" + target.file, MIMEType: FileMIME(target.file), Text: text, Meta: meta}}, nil
		}
		return s.templateContents(t), nil
	case kindSchema:
		sc, ok := s.schemas[target.id]
		if !ok {
			return nil, notFound(DataUnknownSchema, "no schema has the name %s in this release", target.id)
		}
		return []Content{{URI: sc.meta.URI, MIMEType: SchemaMIME, Text: sc.text, Meta: s.meta(sc.meta.SourceDigest)}}, nil
	}
	return nil, &ReadError{Code: CodeNotFound, DataCode: DataInvalidInput, Message: "the URI matches no registered resource"}
}

func (s *Store) templateContents(t *loadedTemplate) []Content {
	out := make([]Content, 0, len(t.entry.Files))
	for _, f := range t.entry.Files { // sorted by path in byte order
		meta := s.meta(t.entry.SourceDigest)
		meta["sha256"] = f.SHA256
		out = append(out, Content{URI: t.entry.URI + "/" + f.Path, MIMEType: FileMIME(f.Path), Text: t.files[f.Path], Meta: meta})
	}
	return out
}

// ---- the use cases of the compatibility tools (get_guide, get_template)

// KnowledgeError is the error member of a failed knowledge result.
type KnowledgeError struct {
	Code       string `json:"code"`
	Category   string `json:"category"`
	Message    string `json:"message"`
	Retryable  bool   `json:"retryable"`
	NextAction string `json:"nextAction"`
}

// GuideData is data of a guide result.
type GuideData struct {
	Topic          string   `json:"topic"`
	StoreVersion   string   `json:"storeVersion"`
	ProductVersion string   `json:"productVersion"`
	Title          string   `json:"title"`
	MimeType       string   `json:"mimeType"`
	Text           string   `json:"text"`
	SourceDigest   string   `json:"sourceDigest"`
	Related        []string `json:"related"`
}

// TemplateFileData is one file of a template result.
type TemplateFileData struct {
	Path     string `json:"path"`
	MimeType string `json:"mimeType"`
	Text     string `json:"text"`
	SHA256   string `json:"sha256"`
}

// TemplateData is data of a template result.
type TemplateData struct {
	Template       string             `json:"template"`
	StoreVersion   string             `json:"storeVersion"`
	ProductVersion string             `json:"productVersion"`
	Title          string             `json:"title"`
	Files          []TemplateFileData `json:"files"`
	SourceDigest   string             `json:"sourceDigest"`
	RelatedGuide   string             `json:"relatedGuide"`
}

// Result is the structured output of get_guide and get_template
// (schemas/knowledge-result.schema.json). It is not an operation envelope.
type Result struct {
	SchemaVersion string          `json:"schemaVersion"`
	Kind          string          `json:"kind"`
	Outcome       string          `json:"outcome"`
	Warnings      []string        `json:"warnings"`
	Data          any             `json:"data,omitempty"`
	Error         *KnowledgeError `json:"error,omitempty"`
}

// Failed reports whether the call failed (isError, tools.isError.knowledge).
func (r Result) Failed() bool { return r.Outcome == "failed" }

func newResult(kind string) Result {
	return Result{SchemaVersion: "aibox.knowledge-result/v1", Kind: kind, Outcome: "succeeded", Warnings: []string{}}
}

func failed(kind, code, message string) Result {
	r := newResult(kind)
	r.Outcome = "failed"
	next := "read_guide"
	if code == DataInvalidInput {
		next = "edit_configuration"
	}
	r.Error = &KnowledgeError{Code: code, Category: "invalid_input", Message: message, Retryable: false, NextAction: next}
	return r
}

// GetGuide is the use case ReadGuide for the tool get_guide: the text and
// digest are those of the resource aibox://guides/v1/{topic}.
func (s *Store) GetGuide(topic, version string) Result {
	if version == "" {
		version = StoreVersion
	}
	if version != StoreVersion {
		return failed("guide", DataUnknownVersion, fmt.Sprintf("The guide store line %s does not exist in this release; the store line is %s.", version, StoreVersion))
	}
	g, ok := s.guides[topic]
	if !ok {
		return failed("guide", DataUnknownTopic, fmt.Sprintf("No guide has the topic ID %s in this release; read the guide index for the declared topics.", topic))
	}
	r := newResult("guide")
	r.Data = GuideData{Topic: g.topic.ID, StoreVersion: StoreVersion, ProductVersion: s.version, Title: g.topic.Title,
		MimeType: MarkdownMIME, Text: g.body, SourceDigest: g.topic.SourceDigest, Related: append([]string{}, g.topic.Related...)}
	return r
}

// GetTemplate is the use case ReadTemplate for the tool get_template.
func (s *Store) GetTemplate(id, version string) Result {
	if version == "" {
		version = StoreVersion
	}
	if version != StoreVersion {
		return failed("template", DataUnknownVersion, fmt.Sprintf("The template store line %s does not exist in this release; the store line is %s.", version, StoreVersion))
	}
	t, ok := s.templates[id]
	if !ok {
		return failed("template", DataUnknownTemplate, fmt.Sprintf("No template has the ID %s in this release; read the template index for the declared templates.", id))
	}
	files := make([]TemplateFileData, 0, len(t.entry.Files))
	for _, f := range t.entry.Files {
		files = append(files, TemplateFileData{Path: f.Path, MimeType: FileMIME(f.Path), Text: t.files[f.Path], SHA256: f.SHA256})
	}
	r := newResult("template")
	r.Data = TemplateData{Template: id, StoreVersion: StoreVersion, ProductVersion: s.version, Title: t.entry.Title, Files: files,
		SourceDigest: t.entry.SourceDigest, RelatedGuide: t.entry.RelatedGuide}
	return r
}

// ErrNoStore is returned where no store is available.
var ErrNoStore = errors.New("knowledge store is not loaded")

// SourceVersion is the product version of the committed generated store. The
// binary applies its own version when it loads the store.
const SourceVersion = "1.0.0-dev"

// SchemaText returns the bytes of a shipped schema, or nil.
func (s *Store) SchemaText(name string) []byte {
	if sc, ok := s.schemas[name]; ok {
		return []byte(sc.text)
	}
	return nil
}

// The use-case entry points of knowledgeSurface (A4). Each reads one resource
// family by exact lookup; the MCP adapter dispatches to them by Ref.Kind.

// ReadProduct reads aibox://product/<line>.
func (s *Store) ReadProduct(line string, p ProductInfo) ([]Content, *ReadError) {
	return s.Read("aibox://product/"+line, p)
}

// ReadGuideIndex reads aibox://guides/<line>/index.
func (s *Store) ReadGuideIndex(line string, p ProductInfo) ([]Content, *ReadError) {
	return s.Read("aibox://guides/"+line+"/index", p)
}

// ReadGuide reads aibox://guides/<line>/{topic}.
func (s *Store) ReadGuide(line, topic string, p ProductInfo) ([]Content, *ReadError) {
	return s.Read("aibox://guides/"+line+"/"+topic, p)
}

// ReadTemplateIndex reads aibox://templates/<line>/index.
func (s *Store) ReadTemplateIndex(line string, p ProductInfo) ([]Content, *ReadError) {
	return s.Read("aibox://templates/"+line+"/index", p)
}

// ReadTemplate reads aibox://templates/<line>/{template}[/{path}].
func (s *Store) ReadTemplate(line, template, file string, p ProductInfo) ([]Content, *ReadError) {
	uri := "aibox://templates/" + line + "/" + template
	if file != "" {
		uri += "/" + file
	}
	return s.Read(uri, p)
}

// ReadSchema reads aibox://schemas/<line>/{name}.
func (s *Store) ReadSchema(line, name string, p ProductInfo) ([]Content, *ReadError) {
	return s.Read("aibox://schemas/"+line+"/"+name, p)
}

// Kinds of a Ref.
const (
	RefProduct       = "product"
	RefGuideIndex    = "guide-index"
	RefGuide         = "guide"
	RefTemplateIndex = "template-index"
	RefTemplate      = "template"
	RefSchema        = "schema"
)

// Ref is a classified resource URI.
type Ref struct {
	Kind, Line, ID, File string
}

// ParseRef classifies a resource URI without touching the store. A malformed
// URI is -32602 invalid_input; a URI of no declared kind is not found.
func ParseRef(uri string) (Ref, *ReadError) {
	t, rerr := parseURI(uri)
	if rerr != nil {
		return Ref{}, rerr
	}
	names := map[kind]string{kindProduct: RefProduct, kindGuideIndex: RefGuideIndex, kindGuide: RefGuide,
		kindTemplateIndex: RefTemplateIndex, kindTemplate: RefTemplate, kindSchema: RefSchema}
	return Ref{Kind: names[t.kind], Line: t.line, ID: t.id, File: t.file}, nil
}
