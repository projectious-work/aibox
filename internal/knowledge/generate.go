package knowledge

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"unicode/utf8"

	"github.com/projectious-work/aibox/internal/redact"
)

// The reasons of store.driftReasons.
const (
	ReasonSourceDigest   = "sourceDigest"
	ReasonMissingSource  = "missing_source"
	ReasonRelatedUnknown = "related_unknown"
	ReasonDuplicateID    = "duplicate_id"
	ReasonReservedID     = "reserved_id"
	ReasonOversize       = "oversize"
	ReasonShortcode      = "shortcode"
	ReasonSecretShape    = "secret_shape"
	ReasonMissingSection = "missing_section"
	ReasonInvalidID      = "invalid_id"
	ReasonNotText        = "not_text"
	ReasonUnsafePath     = "unsafe_path"
	ReasonNotApplicable  = "not_applicable"
	ReasonGeneratedDrift = "generated_drift"
	ReasonInvalidSchema  = "invalid_schema"
)

// Failure is a generation or verification failure with the reason of
// store.driftReasons. Item names the guide, template or schema that failed.
type Failure struct {
	Reason string
	Item   string
	Detail string
}

func (f *Failure) Error() string {
	if f.Item == "" {
		return fmt.Sprintf("knowledge store: %s: %s", f.Reason, f.Detail)
	}
	return fmt.Sprintf("knowledge store: %s: %s: %s", f.Reason, f.Item, f.Detail)
}

func fail(reason, item, format string, args ...any) *Failure {
	return &Failure{Reason: reason, Item: item, Detail: fmt.Sprintf(format, args...)}
}

// Layout of the generated store (the committed directory and the embedded files).
const (
	FileGuideIndex    = "guide-index.json"
	FileTemplateIndex = "template-index.json"
	FileSchemaList    = "schema-list.json"
)

var (
	idPattern       = regexp.MustCompile(`^[a-z][a-z0-9]*(-[a-z0-9]+)*$`)
	filePartPattern = regexp.MustCompile(`^[A-Za-z0-9._-]+$`)
	sectionPattern  = regexp.MustCompile(`(?m)^## (.+)$`)
	shapes          = compileShapes()
)

func compileShapes() []*regexp.Regexp {
	out := make([]*regexp.Regexp, len(redact.SecretShapes))
	for i, s := range redact.SecretShapes {
		out[i] = regexp.MustCompile(s)
	}
	return out
}

func hasSecretShape(data []byte) bool {
	for _, re := range shapes {
		if re.Match(data) {
			return true
		}
	}
	return false
}

func hasShortcode(data []byte) bool {
	return bytes.Contains(data, []byte("{{<")) || bytes.Contains(data, []byte("{{%"))
}

func digestOf(data []byte) string {
	sum := sha256.Sum256(data)
	return "sha256:" + hex.EncodeToString(sum[:])
}

// ---- generated documents (members in the order of their schemas' properties)

type productRef struct {
	Name    string `json:"name"`
	Version string `json:"version"`
}

type guideTopic struct {
	ID           string   `json:"id"`
	Title        string   `json:"title"`
	Summary      string   `json:"summary"`
	URI          string   `json:"uri"`
	AppliesTo    string   `json:"appliesTo"`
	SourcePath   string   `json:"sourcePath"`
	SourceDigest string   `json:"sourceDigest"`
	Bytes        int      `json:"bytes"`
	PublicPath   string   `json:"publicPath"`
	Related      []string `json:"related"`
}

type guideIndexDoc struct {
	SchemaVersion string       `json:"schemaVersion"`
	StoreVersion  string       `json:"storeVersion"`
	Product       productRef   `json:"product"`
	Topics        []guideTopic `json:"topics"`
}

type templateFileEntry struct {
	Path   string `json:"path"`
	Bytes  int    `json:"bytes"`
	SHA256 string `json:"sha256"`
}

type templateEntry struct {
	ID           string              `json:"id"`
	Title        string              `json:"title"`
	Summary      string              `json:"summary"`
	URI          string              `json:"uri"`
	AppliesTo    string              `json:"appliesTo"`
	SourcePath   string              `json:"sourcePath"`
	SourceDigest string              `json:"sourceDigest"`
	Bytes        int                 `json:"bytes"`
	Files        []templateFileEntry `json:"files"`
	RelatedGuide string              `json:"relatedGuide"`
}

type templateIndexDoc struct {
	SchemaVersion string          `json:"schemaVersion"`
	StoreVersion  string          `json:"storeVersion"`
	Product       productRef      `json:"product"`
	Templates     []templateEntry `json:"templates"`
}

// SchemaMeta is the generated metadata of one schema copy
// (fixtures/store/golden/schema-sample.meta.json).
type SchemaMeta struct {
	URI            string `json:"uri"`
	MimeType       string `json:"mimeType"`
	Bytes          int    `json:"bytes"`
	SourceDigest   string `json:"sourceDigest"`
	ProductVersion string `json:"productVersion"`
	StoreVersion   string `json:"storeVersion"`
}

// Serialize is store.serialization.json: 2-space indentation, LF, no HTML
// escaping, exactly one LF at the end.
func Serialize(v any) ([]byte, error) {
	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	enc.SetIndent("", "  ")
	if err := enc.Encode(v); err != nil {
		return nil, err
	}
	return buf.Bytes(), nil
}

// ---- generation

// Options configure one generation.
type Options struct {
	// Root is the directory the manifest's source paths are relative to.
	Root string
	// Manifest is the parsed source manifest.
	Manifest Manifest
	// Version is the product version without a leading v.
	Version string
	// Lint turns on the guide lint of guidance@v2 and its limits (the index at most 16384 bytes). The grammar is read from
	// docs/specs/operator-interface/v4/interfaces.json and the stale-claim pattern from docs-site/guide-lint.json, both under Root.
	Lint bool

	profile *lintProfile
}

// Files are the generated files by slash-separated path relative to the store directory.
type Files map[string][]byte

// Paths returns the sorted paths.
func (f Files) Paths() []string {
	out := make([]string, 0, len(f))
	for p := range f {
		out = append(out, p)
	}
	sort.Strings(out)
	return out
}

// SafeRelative reports whether rel is a clean relative slash path without
// dot segments, empty segments or a backslash.
func safeRelative(rel string) bool {
	if rel == "" || strings.HasPrefix(rel, "/") || strings.Contains(rel, "\\") || strings.ContainsRune(rel, 0) {
		return false
	}
	for _, part := range strings.Split(rel, "/") {
		if part == "" || part == "." || part == ".." {
			return false
		}
	}
	return true
}

func resolveSource(root, rel string) (string, error) {
	if !safeRelative(rel) {
		return "", errors.New("the source path is not a clean relative path")
	}
	return filepath.Join(root, filepath.FromSlash(rel)), nil
}

// readRegular reads a regular file, refusing a symbolic link at any component
// below root. A missing file is reported as os.ErrNotExist.
func readRegular(root, rel string) ([]byte, error) {
	abs, err := resolveSource(root, rel)
	if err != nil {
		return nil, errUnsafe
	}
	cur := root
	for _, part := range strings.Split(rel, "/") {
		cur = filepath.Join(cur, part)
		info, err := os.Lstat(cur)
		if err != nil {
			return nil, err
		}
		if info.Mode()&os.ModeSymlink != 0 {
			return nil, errUnsafe
		}
	}
	info, err := os.Lstat(abs)
	if err != nil {
		return nil, err
	}
	if !info.Mode().IsRegular() {
		return nil, errUnsafe
	}
	return os.ReadFile(abs)
}

var errUnsafe = errors.New("unsafe path")

// Body is store.body: the source without its front matter, LF line ends.
func Body(source []byte) ([]byte, error) {
	text := strings.ReplaceAll(string(source), "\r\n", "\n")
	lines := strings.Split(text, "\n")
	if len(lines) == 0 || (lines[0] != "---" && lines[0] != "+++") {
		return []byte(text), nil
	}
	end := -1
	for i := 1; i < len(lines); i++ {
		if lines[i] == lines[0] {
			end = i
			break
		}
	}
	if end < 0 {
		return nil, errors.New("the front matter is not closed")
	}
	rest := lines[end+1:]
	for len(rest) > 0 && strings.TrimSpace(rest[0]) == "" {
		rest = rest[1:]
	}
	return []byte(strings.Join(rest, "\n")), nil
}

func escapedSize(texts ...string) int {
	total := 0
	for _, t := range texts {
		b, _ := json.Marshal(t)
		total += len(b) + 1024
	}
	return total
}

type guideData struct {
	src    GuideSource
	source []byte
	body   []byte
}

type templateData struct {
	src    TemplateSource
	files  []templateFileEntry
	texts  map[string][]byte
	digest string
	bytes  int
}

type schemaData struct {
	src schemaItem
	raw []byte
}

type schemaItem = SchemaSource

// Generate builds the store files from the sources: it runs the checks of
// store.driftOrder per item and returns the first failure; it writes nothing.
func Generate(opts Options) (Files, error) {
	m := opts.Manifest
	if len(m.Guides) > MaxTopics || len(m.Templates) > MaxTemplates || len(m.Schemas) > MaxSchemas {
		return nil, fail(ReasonOversize, "", "the manifest declares too many items")
	}
	guideIDs := map[string]bool{}
	for _, g := range m.Guides {
		guideIDs[g.ID] = true
	}
	// The identifier checks (the first three of store.driftOrder) run over the
	// whole manifest first, so that a duplicate is reported whatever else the
	// items before it hold.
	if err := checkIDs(m); err != nil {
		return nil, err
	}
	if opts.Lint {
		profile, err := loadLintProfile(opts)
		if err != nil {
			return nil, fail(ReasonMissingSource, "", "the guide lint profile cannot be read: %v", err)
		}
		opts.profile = profile
	}
	var guides []guideData
	for _, g := range m.Guides {
		data, err := checkGuide(opts, g, guideIDs)
		if err != nil {
			return nil, err
		}
		guides = append(guides, data)
	}
	var templates []templateData
	for _, t := range m.Templates {
		data, err := checkTemplate(opts, t, guideIDs)
		if err != nil {
			return nil, err
		}
		templates = append(templates, data)
	}
	var schemas []schemaData
	for _, s := range m.Schemas {
		data, err := checkSchema(opts, s)
		if err != nil {
			return nil, err
		}
		schemas = append(schemas, data)
	}
	return render(opts, guides, templates, schemas)
}

func checkID(kind, id string, reserved map[string]bool, seen map[string]bool) error {
	if len(id) > maxIDLength || !idPattern.MatchString(id) {
		return fail(ReasonInvalidID, id, "%s id is not a valid identifier", kind)
	}
	if reserved[id] {
		return fail(ReasonReservedID, id, "%s id is reserved", kind)
	}
	if seen[id] {
		return fail(ReasonDuplicateID, id, "%s id is declared twice", kind)
	}
	seen[id] = true
	return nil
}

func sourceError(item string, err error) error {
	if errors.Is(err, errUnsafe) {
		return fail(ReasonUnsafePath, item, "the source is a symbolic link or not a clean relative path")
	}
	return fail(ReasonMissingSource, item, "the source cannot be read")
}

func checkIDs(m Manifest) error {
	seen := map[string]bool{}
	for _, g := range m.Guides {
		if err := checkID("guide", g.ID, reservedGuides, seen); err != nil {
			return err
		}
	}
	seen = map[string]bool{}
	for _, t := range m.Templates {
		if err := checkID("template", t.ID, reservedTemplates, seen); err != nil {
			return err
		}
	}
	seen = map[string]bool{}
	for _, s := range m.Schemas {
		if err := checkID("schema", s.ID, reservedSchemas, seen); err != nil {
			return err
		}
	}
	return nil
}

func checkGuide(opts Options, g GuideSource, guideIDs map[string]bool) (guideData, error) {
	if !safeRelative(g.Source) {
		return guideData{}, fail(ReasonUnsafePath, g.ID, "the source path is not a clean relative path")
	}
	source, err := readRegular(opts.Root, g.Source)
	if err != nil {
		return guideData{}, sourceError(g.ID, err)
	}
	if bytes.IndexByte(source, 0) >= 0 || !utf8.Valid(source) {
		return guideData{}, fail(ReasonNotText, g.ID, "the source is not UTF-8 text")
	}
	body, err := Body(source)
	if err != nil {
		return guideData{}, fail(ReasonMissingSection, g.ID, "%v", err)
	}
	if len(body) > MaxTopicBytes || escapedSize(string(body)) > MaxReadResultBytes {
		return guideData{}, fail(ReasonOversize, g.ID, "the body exceeds %d bytes", MaxTopicBytes)
	}
	if hasShortcode(source) {
		return guideData{}, fail(ReasonShortcode, g.ID, "the source holds a Hugo shortcode")
	}
	if hasSecretShape(source) {
		return guideData{}, fail(ReasonSecretShape, g.ID, "the source holds a secret-shaped string")
	}
	if !strings.HasPrefix(string(body), "# "+g.Title+"\n") && string(body) != "# "+g.Title {
		return guideData{}, fail(ReasonMissingSection, g.ID, "the first heading is not the level-1 title")
	}
	var heads []string
	for _, m := range sectionPattern.FindAllStringSubmatch(string(body), -1) {
		heads = append(heads, m[1])
	}
	want := GuideSections
	if g.Sections != nil {
		if err := checkSections(g); err != nil {
			return guideData{}, err
		}
		want = g.Sections
	}
	if strings.Join(heads, "\n") != strings.Join(want, "\n") {
		return guideData{}, fail(ReasonMissingSection, g.ID, "the level-2 sections are not exactly %s", strings.Join(want, ", "))
	}
	for _, r := range g.Related {
		if !guideIDs[r] {
			return guideData{}, fail(ReasonRelatedUnknown, g.ID, "the related guide %q is not declared", r)
		}
	}
	if err := checkApplies(g.ID, g.AppliesTo, opts.Version); err != nil {
		return guideData{}, err
	}
	if opts.profile != nil {
		if reason := FirstLintReason(Lint(string(body), opts.profile.contextFor(opts, g))); reason != "" {
			return guideData{}, fail(reason, g.ID, "the guide lint reports %s", reason)
		}
	}
	return guideData{src: g, source: source, body: body}, nil
}

// checkSections validates the own section list of a guide: not for a shipped guide, not empty, each name an id, once each.
func checkSections(g GuideSource) error {
	if shippedGuides[g.ID] {
		return fail(ReasonMissingSection, g.ID, "a shipped guide has exactly the six sections and no sections list")
	}
	if len(g.Sections) == 0 {
		return fail(ReasonMissingSection, g.ID, "the sections list is empty")
	}
	seen := map[string]bool{}
	for _, s := range g.Sections {
		if len(s) > maxIDLength || !idPattern.MatchString(s) {
			return fail(ReasonMissingSection, g.ID, "the section name %q is not a valid id", s)
		}
		if seen[s] {
			return fail(ReasonMissingSection, g.ID, "the section name %q is listed twice", s)
		}
		seen[s] = true
	}
	return nil
}

func checkApplies(item, rng, version string) error {
	ok, err := AppliesTo(rng, version)
	if err != nil || !ok {
		return fail(ReasonNotApplicable, item, "the product version %s is outside %s", version, rng)
	}
	return nil
}

func checkTemplate(opts Options, t TemplateSource, guideIDs map[string]bool) (templateData, error) {
	if !safeRelative(t.Source) {
		return templateData{}, fail(ReasonUnsafePath, t.ID, "the source path is not a clean relative path")
	}
	base, _ := resolveSource(opts.Root, t.Source)
	if info, err := os.Lstat(base); err != nil {
		return templateData{}, fail(ReasonMissingSource, t.ID, "the template source cannot be read")
	} else if info.Mode()&os.ModeSymlink != 0 || !info.IsDir() {
		return templateData{}, fail(ReasonUnsafePath, t.ID, "the template source is not a plain directory")
	}
	var rels []string
	walkErr := filepath.WalkDir(base, func(path string, d fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if path == base {
			return nil
		}
		rel, _ := filepath.Rel(base, path)
		rel = filepath.ToSlash(rel)
		if d.Type()&fs.ModeSymlink != 0 || (!d.IsDir() && !d.Type().IsRegular()) {
			return errUnsafe
		}
		if d.IsDir() {
			return nil
		}
		parts := strings.Split(rel, "/")
		for _, part := range parts {
			if !filePartPattern.MatchString(part) || part == "." || part == ".." {
				return errUnsafe
			}
		}
		if len(rel) > 256 {
			return errUnsafe
		}
		rels = append(rels, rel)
		return nil
	})
	if walkErr != nil {
		if errors.Is(walkErr, errUnsafe) {
			return templateData{}, fail(ReasonUnsafePath, t.ID, "the template holds a symbolic link, a special file or an unsafe path")
		}
		return templateData{}, fail(ReasonMissingSource, t.ID, "the template source cannot be read")
	}
	if len(rels) == 0 {
		return templateData{}, fail(ReasonMissingSource, t.ID, "the template has no file")
	}
	sort.Slice(rels, func(i, j int) bool { return rels[i] < rels[j] })
	data := templateData{src: t, texts: map[string][]byte{}}
	for _, rel := range rels {
		raw, err := os.ReadFile(filepath.Join(base, filepath.FromSlash(rel)))
		if err != nil {
			return templateData{}, fail(ReasonMissingSource, t.ID, "a template file cannot be read")
		}
		data.texts[rel] = raw
		data.files = append(data.files, templateFileEntry{Path: rel, Bytes: len(raw), SHA256: digestOf(raw)})
		data.bytes += len(raw)
	}
	for _, rel := range rels {
		if raw := data.texts[rel]; bytes.IndexByte(raw, 0) >= 0 || !utf8.Valid(raw) {
			return templateData{}, fail(ReasonNotText, t.ID, "%s is not UTF-8 text", rel)
		}
	}
	if len(rels) > MaxTemplateFiles || data.bytes > MaxTemplateBytes {
		return templateData{}, fail(ReasonOversize, t.ID, "the template exceeds its limits")
	}
	size := 0
	for _, rel := range rels {
		if len(data.texts[rel]) > MaxTemplateFileBytes {
			return templateData{}, fail(ReasonOversize, t.ID, "%s exceeds %d bytes", rel, MaxTemplateFileBytes)
		}
		size += escapedSize(string(data.texts[rel]))
	}
	if size > MaxReadResultBytes {
		return templateData{}, fail(ReasonOversize, t.ID, "a read of the template would exceed 1 MiB")
	}
	for _, rel := range rels {
		if hasShortcode(data.texts[rel]) {
			return templateData{}, fail(ReasonShortcode, t.ID, "%s holds a Hugo shortcode", rel)
		}
	}
	for _, rel := range rels {
		if hasSecretShape(data.texts[rel]) {
			return templateData{}, fail(ReasonSecretShape, t.ID, "%s holds a secret-shaped string", rel)
		}
	}
	if !guideIDs[t.RelatedGuide] {
		return templateData{}, fail(ReasonRelatedUnknown, t.ID, "the related guide %q is not declared", t.RelatedGuide)
	}
	if err := checkApplies(t.ID, t.AppliesTo, opts.Version); err != nil {
		return templateData{}, err
	}
	compact, _ := json.Marshal(data.files)
	data.digest = digestOf(compact)
	return data, nil
}

func checkSchema(opts Options, s SchemaSource) (schemaData, error) {
	if !safeRelative(s.Source) {
		return schemaData{}, fail(ReasonUnsafePath, s.ID, "the source path is not a clean relative path")
	}
	raw, err := readRegular(opts.Root, s.Source)
	if err != nil {
		return schemaData{}, sourceError(s.ID, err)
	}
	if bytes.IndexByte(raw, 0) >= 0 || !utf8.Valid(raw) {
		return schemaData{}, fail(ReasonNotText, s.ID, "the schema is not UTF-8 text")
	}
	if len(raw) > MaxSchemaBytes || escapedSize(string(raw)) > MaxReadResultBytes {
		return schemaData{}, fail(ReasonOversize, s.ID, "the schema exceeds %d bytes or a read would exceed 1 MiB", MaxSchemaBytes)
	}
	if hasSecretShape(raw) {
		return schemaData{}, fail(ReasonSecretShape, s.ID, "the schema holds a secret-shaped string")
	}
	var doc map[string]json.RawMessage
	if err := json.Unmarshal(raw, &doc); err != nil {
		return schemaData{}, fail(ReasonInvalidSchema, s.ID, "the schema is not a JSON object")
	}
	if _, ok := doc["$schema"]; !ok {
		return schemaData{}, fail(ReasonInvalidSchema, s.ID, "the schema has no $schema member")
	}
	if err := checkApplies(s.ID, s.AppliesTo, opts.Version); err != nil {
		return schemaData{}, err
	}
	return schemaData{src: s, raw: raw}, nil
}

func render(opts Options, guides []guideData, templates []templateData, schemas []schemaData) (Files, error) {
	files := Files{}
	product := productRef{Name: "aibox", Version: opts.Version}
	sort.Slice(guides, func(i, j int) bool { return guides[i].src.ID < guides[j].src.ID })
	gi := guideIndexDoc{SchemaVersion: "aibox.guide-index/v1", StoreVersion: StoreVersion, Product: product, Topics: []guideTopic{}}
	for _, g := range guides {
		related := append([]string{}, g.src.Related...)
		gi.Topics = append(gi.Topics, guideTopic{
			ID: g.src.ID, Title: g.src.Title, Summary: g.src.Summary, URI: "aibox://guides/" + StoreVersion + "/" + g.src.ID,
			AppliesTo: g.src.AppliesTo, SourcePath: g.src.Source, SourceDigest: digestOf(g.source), Bytes: len(g.body),
			PublicPath: g.src.PublicPath, Related: related,
		})
		files["guide-"+g.src.ID+".md"] = g.body
	}
	index, err := Serialize(gi)
	if err != nil {
		return nil, err
	}
	if len(index) > MaxGuideIndexBytes {
		return nil, fail(ReasonOversize, "", "the guide index exceeds %d bytes", MaxGuideIndexBytes)
	}
	files[FileGuideIndex] = index

	sort.Slice(templates, func(i, j int) bool { return templates[i].src.ID < templates[j].src.ID })
	ti := templateIndexDoc{SchemaVersion: "aibox.template-index/v1", StoreVersion: StoreVersion, Product: product, Templates: []templateEntry{}}
	for _, t := range templates {
		ti.Templates = append(ti.Templates, templateEntry{
			ID: t.src.ID, Title: t.src.Title, Summary: t.src.Summary, URI: "aibox://templates/" + StoreVersion + "/" + t.src.ID,
			AppliesTo: t.src.AppliesTo, SourcePath: t.src.Source, SourceDigest: t.digest, Bytes: t.bytes, Files: t.files, RelatedGuide: t.src.RelatedGuide,
		})
		for rel, raw := range t.texts {
			files["template-"+t.src.ID+"/"+rel] = raw
		}
	}
	tindex, err := Serialize(ti)
	if err != nil {
		return nil, err
	}
	files[FileTemplateIndex] = tindex

	for _, s := range schemas {
		meta, err := Serialize(SchemaMeta{
			URI: "aibox://schemas/" + StoreVersion + "/" + s.src.ID, MimeType: SchemaMIME, Bytes: len(s.raw), SourceDigest: digestOf(s.raw),
			ProductVersion: opts.Version, StoreVersion: StoreVersion,
		})
		if err != nil {
			return nil, err
		}
		files["schema-"+s.src.ID+".json"] = s.raw
		files["schema-"+s.src.ID+".meta.json"] = meta
	}
	// The titles and summaries of schemas are listed in the resource list; keep
	// them in the generated store so that the binary needs no source file.
	listing, err := Serialize(schemaListing(opts.Manifest.Schemas))
	if err != nil {
		return nil, err
	}
	files[FileSchemaList] = listing
	return files, nil
}

type schemaListEntry struct {
	ID      string `json:"id"`
	Title   string `json:"title"`
	Summary string `json:"summary"`
}

func schemaListing(in []SchemaSource) []schemaListEntry {
	out := []schemaListEntry{}
	for _, s := range in {
		out = append(out, schemaListEntry{ID: s.ID, Title: s.Title, Summary: s.Summary})
	}
	sort.Slice(out, func(i, j int) bool { return out[i].ID < out[j].ID })
	return out
}

// Write writes the generated files into dir, removes the files of an earlier
// generation that are no longer generated, and leaves everything else alone.
func Write(dir string, files Files) error {
	existing, _ := listFiles(dir)
	for _, rel := range files.Paths() {
		abs := filepath.Join(dir, filepath.FromSlash(rel))
		if err := os.MkdirAll(filepath.Dir(abs), 0o755); err != nil {
			return err
		}
		if err := os.WriteFile(abs, files[rel], 0o644); err != nil {
			return err
		}
	}
	for rel := range existing {
		generated := rel == FileGuideIndex || rel == FileTemplateIndex || strings.HasPrefix(rel, "guide-") || strings.HasPrefix(rel, "schema-") || strings.HasPrefix(rel, "template-")
		if _, ok := files[rel]; !ok && generated {
			_ = os.Remove(filepath.Join(dir, filepath.FromSlash(rel)))
		}
	}
	return nil
}

func listFiles(dir string) (Files, error) {
	out := Files{}
	err := filepath.WalkDir(dir, func(path string, d fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if d.IsDir() {
			return nil
		}
		rel, _ := filepath.Rel(dir, path)
		data, err := os.ReadFile(path)
		if err != nil {
			return err
		}
		out[filepath.ToSlash(rel)] = data
		return nil
	})
	return out, err
}

// Verify regenerates the store from the sources and compares it with the
// committed directory: first every generation check, then the digests in the
// committed indexes (sourceDigest), then the bytes (generated_drift).
func Verify(opts Options, dir string) error {
	fresh, err := Generate(opts)
	if err != nil {
		return err
	}
	committed, err := listFiles(dir)
	if err != nil {
		return fail(ReasonGeneratedDrift, "", "the committed store cannot be read")
	}
	if err := compareDigests(fresh, committed); err != nil {
		return err
	}
	for _, rel := range fresh.Paths() {
		got, ok := committed[rel]
		if !ok || !bytes.Equal(got, fresh[rel]) {
			return fail(ReasonGeneratedDrift, rel, "the committed file differs from a regeneration")
		}
	}
	for rel := range committed {
		if _, ok := fresh[rel]; !ok {
			return fail(ReasonGeneratedDrift, rel, "the committed file is not generated")
		}
	}
	return nil
}

func compareDigests(fresh, committed Files) error {
	digests := func(files Files) (map[string]string, bool) {
		out := map[string]string{}
		var gi guideIndexDoc
		if raw, ok := files[FileGuideIndex]; ok {
			if json.Unmarshal(raw, &gi) != nil {
				return nil, false
			}
		}
		for _, t := range gi.Topics {
			out["guide:"+t.ID] = t.SourceDigest
		}
		var ti templateIndexDoc
		if raw, ok := files[FileTemplateIndex]; ok {
			if json.Unmarshal(raw, &ti) != nil {
				return nil, false
			}
		}
		for _, t := range ti.Templates {
			out["template:"+t.ID] = t.SourceDigest
		}
		for rel, raw := range files {
			if strings.HasPrefix(rel, "schema-") && strings.HasSuffix(rel, ".meta.json") {
				var m SchemaMeta
				if json.Unmarshal(raw, &m) != nil {
					return nil, false
				}
				out["schema:"+strings.TrimSuffix(strings.TrimPrefix(rel, "schema-"), ".meta.json")] = m.SourceDigest
			}
		}
		return out, true
	}
	want, _ := digests(fresh)
	got, ok := digests(committed)
	if !ok {
		return fail(ReasonGeneratedDrift, "", "a committed index cannot be read")
	}
	keys := make([]string, 0, len(want))
	for k := range want {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	for _, k := range keys {
		if have, present := got[k]; present && have != want[k] {
			return fail(ReasonSourceDigest, k, "the digest in the committed index differs from the source")
		}
	}
	return nil
}
