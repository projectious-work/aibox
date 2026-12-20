package refresh

import (
	"bufio"
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"syscall"

	"github.com/projectious-work/aibox/internal/settings"
	"github.com/projectious-work/aibox/internal/terminal/render"
	"github.com/projectious-work/aibox/internal/terminal/seam"
	"github.com/projectious-work/aibox/internal/terminal/signals"
	"github.com/projectious-work/aibox/internal/theme"
)

// Bounds of the preview part (TW-290).
const (
	previewMaxFiles = 256
	previewMaxBytes = 1 << 20
)

// parts is the outcome of the theme part and the preview part for one refresh.
type parts struct {
	files           []render.PartFile
	themeRendered   bool
	previewRendered bool
	rebuildRequired bool
	previewSkipped  bool
	previewReason   string
}

func definitionFeatures(def map[string]any) []string {
	feats, _ := def["features"].(map[string]any)
	var keys []string
	for k := range feats {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	return keys
}

func selectsFeature(def map[string]any, name string) (selects bool, incompatibleTag bool) {
	for _, k := range definitionFeatures(def) {
		if ok, major := theme.FeatureSelects(k, name); ok {
			selects = true
			if major >= 0 && major != theme.CompatibleMajor {
				incompatibleTag = true
			}
		}
	}
	return
}

var semver = regexp.MustCompile(`^[0-9]+\.[0-9]+\.[0-9]+$`)

// themeMarkerState reads <marker root>/theme/feature.json: absent, compatible or incompatible (TW-281).
func (s *Service) themeMarkerState() string {
	data, err := os.ReadFile(s.d.ThemeMarker)
	if err != nil || len(data) > 1<<20 {
		return "absent"
	}
	var m struct {
		FeatureVersion string `json:"featureVersion"`
	}
	if json.Unmarshal(data, &m) != nil || m.FeatureVersion == "" {
		return "absent"
	}
	major := strings.SplitN(m.FeatureVersion, ".", 2)[0]
	if major != "1" {
		return "incompatible"
	}
	return "compatible"
}

// themeInputs builds the validated theme intent of the definition and the settings layers (TH-020).
func (s *Service) themeInputs(resolved *settings.Resolved, def map[string]any, _ map[string]any) (theme.Inputs, error) {
	ws := workspaceOf(def)
	in := theme.Inputs{Overrides: map[string]string{}}
	// customization.schema.json closes the workspace object (WC-015, TH-020): an unknown member is refused before any change.
	for k := range ws {
		switch k {
		case "theme", "mode", "variant", "prompt", "emphasis", "emphasis_overrides", "tmux", "layout", "sidebar", "review":
		default:
			return in, &theme.Error{Code: "invalid_input", Message: "workspace." + k + " is not a member of customizations.aibox.workspace"}
		}
	}
	str := func(key string) (string, bool, error) {
		v, present := ws[key]
		if !present {
			return "", false, nil
		}
		x, ok := v.(string)
		if !ok || x == "" {
			return "", true, &theme.Error{Code: "invalid_input", Message: "workspace." + key + " must be a non-empty string"}
		}
		return x, true, nil
	}
	var err error
	var present bool
	if th := resolved.Get(settings.WorkspaceTheme); th.Value != nil {
		in.Theme, _ = th.Value.(string)
		in.ThemeLayer = string(th.Layer)
	}
	if m := resolved.Get(settings.WorkspaceMode); m.Value != nil {
		in.Mode, _ = m.Value.(string)
		if in.ThemeLayer == "" || layerRank(string(m.Layer)) > layerRank(in.ThemeLayer) {
			in.ThemeLayer = string(m.Layer)
		}
	}
	if v, present, err := str("variant"); err != nil {
		return in, err
	} else if present {
		in.Variant = &v
	}
	if in.Prompt, present, err = str("prompt"); err != nil {
		return in, err
	} else if present {
		known := false
		for _, id := range theme.PresetIDs() {
			known = known || id == in.Prompt
		}
		if !known {
			return in, &theme.Error{Code: "invalid_input", Message: "workspace.prompt " + in.Prompt + " is not one of " + strings.Join(theme.PresetIDs(), ", ")}
		}
	}
	if in.Emphasis, present, err = str("emphasis"); err != nil {
		return in, err
	} else if present && !theme.ValidEmphasis(in.Emphasis) {
		return in, &theme.Error{Code: "invalid_input", Message: "workspace.emphasis must be auto, full, standard, minimal or none"}
	}
	if raw, ok := ws["emphasis_overrides"]; ok {
		obj, isObj := raw.(map[string]any)
		if !isObj {
			return in, &theme.Error{Code: "invalid_input", Message: "workspace.emphasis_overrides must be an object"}
		}
		for k, v := range obj {
			x, isStr := v.(string)
			if !isStr {
				return in, &theme.Error{Code: "invalid_input", Message: "workspace.emphasis_overrides." + k + " must be a string"}
			}
			in.Overrides[k] = x
		}
		if err := theme.ValidateOverrides(in.Overrides); err != nil {
			return in, err
		}
	}
	tmux, _ := ws["tmux"].(map[string]any)
	sw, err := theme.MergeThemeSwitch(mapOf(tmux["theme_switch"]))
	if err != nil {
		return in, err
	}
	in.ThemeSwitch = &sw
	in.Signals = themeSignals(signals.ReadSignals(signals.SignalsPath(s.d.StateHome, s.d.Home)))
	in.Choice = s.readChoice()
	return in, nil
}

func layerRank(l string) int {
	switch l {
	case "environment":
		return 4
	case "env_file":
		return 3
	}
	return 1
}

func themeSignals(s signals.Signals) theme.Signals {
	return theme.Signals{Colorfgbg: s.Colorfgbg, NoColor: s.NoColor, Italic: s.Italic}
}

func workspaceOf(def map[string]any) map[string]any {
	c, _ := def["customizations"].(map[string]any)
	a, _ := c["aibox"].(map[string]any)
	w, _ := a["workspace"].(map[string]any)
	if w == nil {
		return map[string]any{}
	}
	return w
}

func mapOf(v any) map[string]any {
	m, _ := v.(map[string]any)
	return m
}

// readChoice returns the catalog id of a valid choice file (TH-025); an invalid file is ignored and kept.
func (s *Service) readChoice() string {
	path := filepath.Join(s.d.StateHome, "aibox", "theme-choice.json")
	info, err := os.Lstat(path)
	if err != nil || !info.Mode().IsRegular() || info.Size() > 4096 {
		return ""
	}
	data, err := os.ReadFile(path)
	if err != nil {
		return ""
	}
	dec := json.NewDecoder(bytes.NewReader(data))
	dec.DisallowUnknownFields()
	var c theme.Choice
	if dec.Decode(&c) != nil || !theme.ValidChoice(c) {
		return ""
	}
	id, err := theme.ChoiceID(c)
	if err != nil {
		return ""
	}
	return id
}

// themePart decides TW-281 and renders the files where it applies.
func (s *Service) themePart(resolved *settings.Resolved, def map[string]any) (files []render.PartFile, rendered, rebuild bool, err error) {
	selects, badTag := selectsFeature(def, "theme")
	if !selects {
		return nil, false, false, nil
	}
	state := s.themeMarkerState()
	if badTag && state == "compatible" {
		state = "incompatible"
	}
	if state != "compatible" {
		return nil, false, true, nil
	}
	in, err := s.themeInputs(resolved, def, nil)
	if err != nil {
		return nil, false, false, err
	}
	res, err := theme.Render(in)
	if err != nil {
		return nil, false, false, err
	}
	for p, data := range res.Files {
		files = append(files, render.PartFile{Path: p, Data: data})
	}
	return files, true, false, nil
}

// previewPart decides TW-290 and TW-292; the marker alone decides whether the part applies.
func (s *Service) previewPart(ctx context.Context, def map[string]any) (files []render.PartFile, rendered bool, rebuild, skipped bool, reason string) {
	selects, _ := selectsFeature(def, "preview")
	markerPath := filepath.Join(s.d.PreviewRoot, "preview", "feature.json")
	data, err := os.ReadFile(markerPath)
	if err != nil {
		return nil, false, selects, false, "feature_absent"
	}
	files, reason = s.verifyPreview(ctx, data)
	if reason != "" {
		return nil, false, false, true, reason
	}
	return files, true, false, false, ""
}

// verifyPreview checks the marker and the assets; it returns the files or the skip reason.
func (s *Service) verifyPreview(ctx context.Context, markerData []byte) ([]render.PartFile, string) {
	const unverified, mismatch = "assets_unverified", "yazi_version_mismatch"
	if len(markerData) > 1<<20 {
		return nil, unverified
	}
	var m struct {
		FeatureVersion *string `json:"featureVersion"`
		AssetRoot      *string `json:"assetRoot"`
		YaziPin        *string `json:"yaziPin"`
	}
	var members map[string]json.RawMessage
	if json.Unmarshal(markerData, &members) != nil || json.Unmarshal(markerData, &m) != nil {
		return nil, unverified
	}
	for _, k := range []string{"featureVersion", "assetRoot", "yaziPin"} {
		if _, ok := members[k]; !ok {
			return nil, unverified
		}
	}
	if m.FeatureVersion == nil || m.AssetRoot == nil || !semver.MatchString(*m.FeatureVersion) ||
		*m.AssetRoot != "/usr/local/share/aibox/"+*m.FeatureVersion+"/preview/" || (m.YaziPin != nil && !semver.MatchString(*m.YaziPin)) {
		return nil, unverified
	}
	root := filepath.Join(s.d.PreviewRoot, strings.TrimPrefix(*m.AssetRoot, "/usr/local/share/aibox/"))
	sums, err := readSums(filepath.Join(root, "SHA256SUMS"))
	if err != nil {
		return nil, unverified
	}
	base := filepath.Join(root, "yazi")
	var rels []string
	listed := map[string]bool{}
	walkErr := filepath.WalkDir(base, func(path string, d fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if path == base {
			if !d.IsDir() {
				return errors.New("yazi is not a directory")
			}
			return nil
		}
		if d.IsDir() {
			return nil
		}
		info, err := d.Info()
		if err != nil || !info.Mode().IsRegular() {
			return errors.New("not a regular file")
		}
		if st, ok := info.Sys().(*syscall.Stat_t); !ok || int(st.Uid) != *s.d.AssetOwner {
			return errors.New("not owned by root")
		}
		if info.Size() > previewMaxBytes || len(rels) >= previewMaxFiles {
			return errors.New("bounds")
		}
		rel, _ := filepath.Rel(root, path)
		rels = append(rels, filepath.ToSlash(rel))
		return nil
	})
	if walkErr != nil {
		return nil, unverified
	}
	var out []render.PartFile
	for _, rel := range rels {
		if rel == "yazi/theme.toml" {
			return nil, unverified
		}
		want, ok := sums[rel]
		if !ok {
			return nil, unverified
		}
		listed[rel] = true
		content, err := os.ReadFile(filepath.Join(root, filepath.FromSlash(rel)))
		if err != nil {
			return nil, unverified
		}
		sum := sha256.Sum256(content)
		if hex.EncodeToString(sum[:]) != want {
			return nil, unverified
		}
		out = append(out, render.PartFile{Path: rel, Data: content})
	}
	for rel := range sums {
		if strings.HasPrefix(rel, "yazi/") && !listed[rel] {
			return nil, unverified // an entry names a missing file
		}
	}
	out2, err := s.observedYazi(ctx)
	if err != nil || m.YaziPin == nil || out2 != *m.YaziPin {
		return nil, mismatch
	}
	return out, ""
}

func readSums(path string) (map[string]string, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	sums := map[string]string{}
	sc := bufio.NewScanner(io.LimitReader(f, 1<<20))
	for sc.Scan() {
		line := strings.TrimSpace(sc.Text())
		if line == "" {
			continue
		}
		fields := strings.Fields(line)
		if len(fields) != 2 || len(fields[0]) != 64 {
			return nil, errors.New("invalid SHA256SUMS line")
		}
		sums[strings.TrimPrefix(fields[1], "./")] = fields[0]
	}
	return sums, sc.Err()
}

var yaziToken = regexp.MustCompile(`(?:^|[^0-9.])([0-9]+\.[0-9]+\.[0-9]+)(?:$|[^0-9.])`)

// ParseYaziVersion is the first <digits>.<digits>.<digits> token of the output of `yazi --version` (TW-290); "" where none.
func ParseYaziVersion(output string) string {
	if m := yaziToken.FindStringSubmatch(output); m != nil {
		return m[1]
	}
	return ""
}

var yaziVersionLine = regexp.MustCompile(`^(?:Version: |Yazi )([0-9]+\.[0-9]+\.[0-9]+)(?: .*)?$`)

// ParseYaziVersionStrict is the rule of workspace-preview@v2 `yaziVersion` (PV-237): the first line that, trimmed,
// is `Version: x.y.z` or `Yazi x.y.z` optionally followed by a space and text; "" where none. A suffix such as
// `-nightly`, a version with a fourth component and a token elsewhere in the output never count.
func ParseYaziVersionStrict(output string) string {
	for _, line := range strings.Split(output, "\n") {
		if m := yaziVersionLine.FindStringSubmatch(strings.TrimSpace(line)); m != nil {
			return m[1]
		}
	}
	return ""
}

func (s *Service) observedYazi(ctx context.Context) (string, error) {
	out, err := s.d.Runner.Run(ctx, []string{seam.Executable("yazi"), "--version"})
	if err != nil || out.ExitCode != 0 {
		return "", errors.New("yazi does not report its version")
	}
	v := ParseYaziVersionStrict(out.Stdout)
	if v == "" {
		return "", errors.New("no version token")
	}
	return v, nil
}
