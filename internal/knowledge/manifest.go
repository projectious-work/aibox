package knowledge

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
)

// StoreVersion is the store line of every URI (store line v1, D5).
const StoreVersion = "v1"

// The limits of resources.limits.
const (
	MaxGuideIndexBytes    = 16384
	MaxTopicBytes         = 65536
	MaxTemplateFileBytes  = 65536
	MaxTemplateBytes      = 262144
	MaxTemplateFiles      = 32
	MaxTopics             = 64
	MaxTemplates          = 16
	MaxSchemaBytes        = 65536
	MaxSchemas            = 16
	MaxReadResultBytes    = 1048576
	maxIDLength           = 64
	manifestSchemaVersion = "aibox.store-source/v1"
)

// GuideSections are store.guideSections: the level-2 headings of a guide, in order.
var GuideSections = []string{"applies-to", "prerequisites", "procedure", "validation", "undo", "related"}

// GuideSource is one guide of the source manifest (store-source.schema.json).
type GuideSource struct {
	ID         string   `json:"id"`
	Title      string   `json:"title"`
	Summary    string   `json:"summary"`
	AppliesTo  string   `json:"appliesTo"`
	Source     string   `json:"source"`
	PublicPath string   `json:"publicPath"`
	Related    []string `json:"related"`
	// Sections, when present, replaces GuideSections as the exact level-2
	// headings of this guide. The shipped guides leave it out; a guide with a
	// recipe of its own shape (processkit-integration@v1 docs.guideTopic) lists it.
	Sections []string `json:"sections,omitempty"`
}

// TemplateSource is one template of the source manifest.
type TemplateSource struct {
	ID           string `json:"id"`
	Title        string `json:"title"`
	Summary      string `json:"summary"`
	AppliesTo    string `json:"appliesTo"`
	Source       string `json:"source"`
	RelatedGuide string `json:"relatedGuide"`
}

// SchemaSource is one schema of the source manifest.
type SchemaSource struct {
	ID        string `json:"id"`
	Title     string `json:"title"`
	Summary   string `json:"summary"`
	AppliesTo string `json:"appliesTo"`
	Source    string `json:"source"`
}

// Manifest is the hand-maintained input of the generator.
type Manifest struct {
	SchemaVersion string           `json:"schemaVersion"`
	Guides        []GuideSource    `json:"guides"`
	Templates     []TemplateSource `json:"templates"`
	Schemas       []SchemaSource   `json:"schemas"`
}

// ParseManifest reads a source manifest strictly: an unknown member or a
// wrong schemaVersion is an error that is not one of the drift reasons.
func ParseManifest(data []byte) (Manifest, error) {
	var m Manifest
	dec := json.NewDecoder(bytes.NewReader(data))
	dec.DisallowUnknownFields()
	if err := dec.Decode(&m); err != nil {
		return Manifest{}, fmt.Errorf("store source manifest: %w", err)
	}
	if m.SchemaVersion != manifestSchemaVersion {
		return Manifest{}, errors.New("store source manifest: unsupported schemaVersion")
	}
	return m, nil
}

// reservedGuides are the ids that no guide may use: the index and the five guides of store.reserved, which the
// phases that build their features add (V1-13, V1-17, V1-18, V1-20).
var reservedGuides = map[string]bool{
	"index": true, "sidebar": true, "review": true, "migration": true, "latex": true, "previews": true,
}

// shippedGuides are the guides of store.shipped.guides other than processkit; they keep the six sections of
// GuideSections and may not declare a list of their own.
var shippedGuides = map[string]bool{
	"adapt-feature": true, "audio": true, "authority": true, "doctor": true, "features": true, "harnesses": true,
	"lifecycle": true, "operations": true, "start": true, "terminal-title": true, "themes": true, "tmux-header": true, "tools": true,
}

var reservedTemplates = map[string]bool{"index": true}

var reservedSchemas = map[string]bool{"index": true, "list": true}
