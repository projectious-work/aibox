package contract

// HarnessStateSchemaVersion is the schemaVersion of HarnessState.
const HarnessStateSchemaVersion = "aibox.harness-state/v1"

// HarnessState is data.harnessState of inspect_workspace and the document of
// `aibox-harness plan` (harness-state@v1, schemas/harness-state.schema.json).
// It holds only closed values and catalog identifiers; it never echoes a
// project string, a path, a mount source or a value (HS-094).
type HarnessState struct {
	SchemaVersion string           `json:"schemaVersion"`
	Probed        bool             `json:"probed"`
	Harnesses     []HarnessEntry   `json:"harnesses"`
	Panes         []string         `json:"panes"`
	Home          HarnessHome      `json:"home"`
	Authority     HarnessAuthority `json:"authority"`
	Findings      []HarnessFinding `json:"findings"`
	Probe         *HarnessProbe    `json:"probe,omitempty"`
}

// HarnessEntry is one included harness: installed or named, in catalog order.
type HarnessEntry struct {
	ID        string         `json:"id"`
	Kind      string         `json:"kind"`
	Status    string         `json:"status"`
	Feature   HarnessFeature `json:"feature"`
	Launch    HarnessLaunch  `json:"launch"`
	StateDirs []string       `json:"stateDirs"`
	// BinaryPresent and BinaryVersionMatches exist only in a probed document.
	BinaryPresent        *bool    `json:"binaryPresent,omitempty"`
	BinaryVersionMatches *TriBool `json:"binaryVersionMatches,omitempty"`
}

// TriBool is true, false or an explicit JSON null (the probe could not decide).
type TriBool struct {
	Known bool
	Value bool
}

// MarshalJSON writes null, true or false.
func (t TriBool) MarshalJSON() ([]byte, error) {
	switch {
	case !t.Known:
		return []byte("null"), nil
	case t.Value:
		return []byte("true"), nil
	}
	return []byte("false"), nil
}

// HarnessFeature is the Feature selection of one harness.
type HarnessFeature struct {
	ID              *string `json:"id"`
	Selected        bool    `json:"selected"`
	SelectedVersion *string `json:"selectedVersion"`
}

// HarnessLaunch is the launch intent of one harness (rules R1 to R9).
type HarnessLaunch struct {
	Enabled   *bool `json:"enabled"`
	Ordered   bool  `json:"ordered"`
	Requested bool  `json:"requested"`
	Position  *int  `json:"position"`
}

// HarnessHome is the resolved home and its mount (state.userHomeRule, mountRule).
type HarnessHome struct {
	User       *string          `json:"user"`
	Path       *string          `json:"path"`
	Mount      HarnessHomeMount `json:"mount"`
	Persistent bool             `json:"persistent"`
}

// HarnessHomeMount is the kind of the home mount, never its source.
type HarnessHomeMount struct {
	Kind     string `json:"kind"`
	ReadOnly bool   `json:"readOnly"`
}

// HarnessAuthority counts the sensitive requests of the definition.
type HarnessAuthority struct {
	SensitiveRequestCount int      `json:"sensitiveRequestCount"`
	Kinds                 []string `json:"kinds"`
}

// HarnessFinding is one closed finding; Harness is a catalog id or null.
type HarnessFinding struct {
	Code     string  `json:"code"`
	Severity string  `json:"severity"`
	Harness  *string `json:"harness"`
}

// HarnessProbe is the probe object of a probed document.
type HarnessProbe struct {
	BinDir                 string `json:"binDir"`
	RuntimeEndpointVisible bool   `json:"runtimeEndpointVisible"`
}
