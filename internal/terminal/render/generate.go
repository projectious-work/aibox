package render

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"path"
	"regexp"
	"sort"
	"strings"

	"github.com/projectious-work/aibox/internal/terminal/plan"
)

// MaxFileBytes is the bound of one generated file (TW-271).
const MaxFileBytes = 1 << 20

// ManifestSchemaVersion is the schemaVersion of manifest.json.
const ManifestSchemaVersion = "aibox.generation-manifest/v1"

func newIntent(def map[string]any, o IntentOptions) (Intent, error) {
	if strings.TrimSpace(o.FeatureVersion) == "" || len(o.FeatureVersion) > 64 || !regexp.MustCompile(`^[A-Za-z0-9._+-]+$`).MatchString(o.FeatureVersion) {
		return Intent{}, &ValidationError{Path: "featureVersion", Message: "the Feature version of the marker is missing or invalid"}
	}
	cfg, err := ParseConfig(plan.Workspace(def))
	if err != nil {
		return Intent{}, err
	}
	layout := o.Layout
	if layout == "" {
		layout = cfg.Layout()
	}
	if !plan.ValidLayout(layout) {
		return Intent{}, &ValidationError{Path: "workspace.layout", Message: plan.UnknownLayoutError(layout).Error()}
	}
	plans, err := plan.BuildAll(def, o.ProjectRoot)
	if err != nil {
		return Intent{}, err
	}
	// Status layout names are validated by ParseConfig; the effective lists
	// may still repeat a name across lines (a duplicate in @powerkit_plugins).
	lay := ResolveStatusLayout(cfg)
	seen := map[string]string{}
	for _, entry := range []struct {
		line string
		list []string
	}{{"line1-left", lay.Line1Left}, {"line1-right", lay.Line1Right}, {"line2-left", lay.Line2Left}, {"line2-right", lay.Line2Right}} {
		line := entry.line
		for _, name := range entry.list {
			if prev, dup := seen[name]; dup && prev != line {
				return Intent{}, &ValidationError{Path: "workspace.tmux.status.layout." + line, Message: fmt.Sprintf("%q is already in %s; the segments are %s", name, prev, strings.Join(SegmentNames(), ", "))}
			}
			seen[name] = line
		}
	}
	parts := append([]PartFile{}, o.Parts...)
	sort.Slice(parts, func(a, b int) bool { return parts[a].Path < parts[b].Path })
	in := Intent{
		Config: cfg, Project: projectName(o.ProjectRoot), Session: plans[layout].Session, Layout: layout,
		FeatureVersion: o.FeatureVersion, Plans: plans, Parts: parts, ThemePart: o.ThemePart,
	}
	if o.ThemePart {
		if _, err := keymapWithTheme(cfg, in.Session); err != nil {
			return Intent{}, err
		}
	}
	return in, nil
}

func projectName(root string) string {
	n := path.Base(strings.TrimRight(root, "/"))
	if n == "" || n == "." || n == "/" {
		return "aibox"
	}
	return n
}

func sha(data []byte) string {
	sum := sha256.Sum256(data)
	return hex.EncodeToString(sum[:])
}

// canonical marshals with sorted map keys and struct field order.
func canonical(v any) []byte {
	data, _ := json.Marshal(v)
	return data
}

// model is everything that determines the bytes of the generation.
func (i Intent) model() (conf []byte, km []KeyBinding, opts []Option) {
	opts = effectiveOptions(i.Config, i.Project, i.Layout)
	km = keymap(i.Config, i.Session)
	if i.ThemePart {
		if withTheme, err := keymapWithTheme(i.Config, i.Session); err == nil {
			km = withTheme
		}
	}
	conf = renderConf(i, opts, km)
	return
}

func (i Intent) digest() string {
	conf, km, _ := i.model()
	plans := map[string]plan.Plan{}
	for k, v := range i.Plans {
		plans[k] = v
	}
	parts := make([][2]string, 0, len(i.Parts))
	for _, p := range i.Parts {
		parts = append(parts, [2]string{p.Path, sha(p.Data)})
	}
	doc := map[string]any{
		"schema": "aibox.generation-intent/v1", "featureVersion": i.FeatureVersion, "layout": i.Layout,
		"conf": sha(conf), "keymap": km, "plans": plans,
	}
	if len(parts) > 0 {
		doc["parts"] = parts // a generation without a part keeps the digest of the version without parts
	}
	return "sha256:" + sha(canonical(doc))
}

func marshalIndent(v any) []byte {
	data, _ := json.MarshalIndent(v, "", "  ")
	return append(data, '\n')
}

type manifestFile struct {
	Path         string `json:"path"`
	Owner        string `json:"owner"`
	Mode         string `json:"mode"`
	SourceSHA256 string `json:"sourceSha256"`
	OutputSHA256 string `json:"outputSha256"`
}

type manifest struct {
	SchemaVersion       string         `json:"schemaVersion"`
	GenerationID        string         `json:"generationId"`
	InputDigest         string         `json:"inputDigest"`
	DistributionVersion string         `json:"distributionVersion"`
	Files               []manifestFile `json:"files"`
}

func generate(i Intent) (Generation, error) {
	conf, km, _ := i.Model()
	digest := i.Digest()
	var files []File
	add := func(p string, data []byte) error {
		if len(data) > MaxFileBytes {
			return fmt.Errorf("generated file %s exceeds 1 MiB", p)
		}
		files = append(files, File{Path: p, Mode: "0644", Data: data, OutputSHA256: sha(data),
			SourceSHA256: sha(canonical(map[string]string{"file": p, "intentDigest": digest}))})
		return nil
	}
	if err := add("tmux/tmux.conf", conf); err != nil {
		return Generation{}, err
	}
	if err := add("tmux/keymap.json", marshalIndent(km)); err != nil {
		return Generation{}, err
	}
	for _, l := range plan.Layouts {
		data, err := plan.Marshal(i.Plans[l])
		if err != nil {
			return Generation{}, err
		}
		if err := add("tmux/plan."+l+".json", data); err != nil {
			return Generation{}, err
		}
	}
	for _, part := range i.Parts {
		if err := add(part.Path, part.Data); err != nil {
			return Generation{}, err
		}
	}
	type pair struct{ Path, Hash string }
	pairs := make([]pair, 0, len(files))
	for _, f := range files {
		pairs = append(pairs, pair{f.Path, f.OutputSHA256})
	}
	id := sha(canonical(map[string]any{"inputDigest": digest, "files": pairs}))[:12]
	m := manifest{SchemaVersion: ManifestSchemaVersion, GenerationID: id, InputDigest: digest, DistributionVersion: i.FeatureVersion}
	for _, f := range files {
		m.Files = append(m.Files, manifestFile{Path: f.Path, Owner: "aibox", Mode: f.Mode, SourceSHA256: f.SourceSHA256, OutputSHA256: f.OutputSHA256})
	}
	return Generation{ID: id, InputDigest: digest, Files: files, Manifest: marshalIndent(m), Layout: i.Layout}, nil
}

// Model exposes the rendered conf, the keymap and the ordered options of an
// intent (used by tests and by aibox-tmux keys).
func (i Intent) Model() ([]byte, []KeyBinding, []Option) { return i.model() }

var (
	manifestPath = regexp.MustCompile(`^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$`)
	hex64        = regexp.MustCompile(`^[0-9a-f]{64}$`)
)

func verifyManifest(data []byte, read func(string) ([]byte, error)) ([]string, error) {
	var m manifest
	dec := json.NewDecoder(bytes.NewReader(data))
	dec.DisallowUnknownFields()
	if err := dec.Decode(&m); err != nil {
		return nil, fmt.Errorf("manifest: %w", err)
	}
	if m.SchemaVersion != ManifestSchemaVersion || !regexp.MustCompile(`^[0-9a-f]{12}$`).MatchString(m.GenerationID) ||
		!regexp.MustCompile(`^sha256:[0-9a-f]{64}$`).MatchString(m.InputDigest) || m.DistributionVersion == "" || len(m.DistributionVersion) > 64 ||
		len(m.Files) == 0 || len(m.Files) > 64 {
		return nil, errors.New("manifest: invalid members")
	}
	var paths []string
	for _, f := range m.Files {
		if !manifestPath.MatchString(f.Path) || len(f.Path) > 256 || strings.Contains("/"+f.Path+"/", "/../") || strings.Contains("/"+f.Path+"/", "/./") ||
			f.Owner != "aibox" || (f.Mode != "0644" && f.Mode != "0755") || !hex64.MatchString(f.SourceSHA256) || !hex64.MatchString(f.OutputSHA256) {
			return nil, fmt.Errorf("manifest: invalid file entry %q", f.Path)
		}
		if read != nil {
			content, err := read(f.Path)
			if err != nil {
				return nil, fmt.Errorf("manifest: %s: %w", f.Path, err)
			}
			if sha(content) != f.OutputSHA256 {
				return nil, fmt.Errorf("manifest: %s does not match its recorded hash", f.Path)
			}
		}
		paths = append(paths, f.Path)
	}
	return paths, nil
}
