package lifecycle

import (
	"encoding/json"
	"errors"
	"io"
	"os"
	"path/filepath"
	"sort"
	"strings"

	"github.com/tailscale/hujson"

	"github.com/projectious-work/aibox/internal/credentialdelivery"
	"github.com/projectious-work/aibox/internal/project"
)

// ConfigRelPath is the selected configuration file (operation-core OPC-110).
const ConfigRelPath = ".devcontainer/devcontainer.json"

const maxDeclarationBytes = 2 * 1024 * 1024

// Definition is the analysis of the selected Dev Container definition: its
// classification, its host hooks and the input files that the input digest
// covers. It is a pure function of the files of the project (LC-073, LC-332).
type Definition struct {
	Root       string // canonical project root
	ConfigPath string // canonical path of the configuration file
	// Classification is data.declared.classification, ordered by service,
	// kind and target (the reading of LC-335 recorded in the dev notes).
	Classification []Entry
	// HostHooks names the members that run on the host (LC-075).
	HostHooks []string
	// Compose is non-nil for a definition with dockerComposeFile.
	Compose *Compose
	// HasFeatures and HasLockfile feed the lockfile check of the flow.
	HasFeatures bool
	HasLockfile bool
	// InputFiles are the files of the input digest, relative to the root, in
	// the order of selection.
	InputFiles []string
	// MountSources are the sources of the `mounts` entries of devcontainer.json,
	// in order (LC-312 f).
	MountSources []string
}

// ClassificationStrings are the distinct entries as <service>/<kind>:<class>,
// in classification order (the status summary of the goldens, where two
// entries of one kind and class give one string).
func (d *Definition) ClassificationStrings() []string {
	out := make([]string, 0, len(d.Classification))
	seen := map[string]bool{}
	for _, entry := range d.Classification {
		if text := entry.String(); !seen[text] {
			seen[text] = true
			out = append(out, text)
		}
	}
	return out
}

// LoadDefinition reads the selected configuration of the canonical root and
// every file that the classification and the input digest need, and refuses
// with the *refusal of LC-072, LC-334 or LC-336 where it cannot inspect the
// definition. redact is applied to the targets of the classification; nil
// means none. It reads nothing outside the root and runs nothing.
func LoadDefinition(root string, redact func(string) string) (*Definition, error) {
	canonical, err := project.CanonicalRoot(root)
	if err != nil {
		return nil, refuse(CodeInvalidInput, "the project root cannot be resolved")
	}
	configAbs := filepath.Join(canonical, filepath.FromSlash(ConfigRelPath))
	configReal, err := project.ConfinedRegularFile(canonical, configAbs)
	if err != nil {
		return nil, refuse(CodeInvalidInput, "the configuration file "+ConfigRelPath+" is absent or outside the root")
	}
	declaration, err := readLimited(configReal, maxDeclarationBytes)
	if err != nil {
		return nil, refuse(CodeInvalidInput, "the configuration file cannot be read within the bounds")
	}
	standard, err := hujson.Standardize(declaration)
	if err != nil {
		return nil, refuse(CodeInvalidInput, "the configuration file is not JSON with comments")
	}
	var native map[string]any
	if err := json.Unmarshal(standard, &native); err != nil {
		return nil, refuse(CodeInvalidInput, "the configuration file is not a JSON object")
	}
	entries, _, err := credentialdelivery.Classify(declaration, redact)
	if err != nil {
		return nil, refuse(CodeInvalidInput, "the configuration file cannot be classified")
	}
	configDir := filepath.Dir(configAbs)
	d := &Definition{Root: canonical, ConfigPath: configAbs}
	d.HasFeatures = len(asMap(native["features"])) > 0
	d.MountSources = mountSources(native["mounts"])

	for _, source := range d.MountSources {
		if foreignHomeVolume(source, canonical) {
			entry := credentialdelivery.MountEntry("type=volume,source=" + source + ",target=/mnt,volume-opt=disguised")
			entry.Input = "/mounts"
			d.Classification = append(d.Classification, Entry{CredentialEntry: entry})
		}
	}

	composeFiles, isCompose, refusal := composeFileList(native)
	if refusal != nil {
		return nil, refusal
	}
	for _, entry := range entries {
		if isCompose && entry.Kind == "not_inspected" && entry.Input == "/dockerComposeFile" {
			continue // the Compose files are inspected below
		}
		d.Classification = append(d.Classification, Entry{CredentialEntry: entry})
		if entry.Kind == "host_hook" {
			d.HostHooks = append(d.HostHooks, entry.Target)
		}
	}

	inputs := []string{ConfigRelPath}
	lockfile := filepath.Join(configDir, "devcontainer-lock.json")
	if _, err := os.Stat(lockfile); err == nil {
		d.HasLockfile = true
		inputs = append(inputs, ConfigRelPath[:strings.LastIndexByte(ConfigRelPath, '/')+1]+"devcontainer-lock.json")
	}
	buildFiles, refusal := nativeBuildInputs(canonical, configDir, native)
	if refusal != nil {
		return nil, refusal
	}
	inputs = append(inputs, buildFiles...)

	if isCompose {
		service, _ := native["service"].(string)
		var runServices []string
		for _, name := range asList(native["runServices"]) {
			if text, ok := name.(string); ok {
				runServices = append(runServices, text)
			}
		}
		compose, refusal := loadCompose(canonical, configDir, composeFiles, service, runServices)
		if refusal != nil {
			// The refusal carries the input set that is known without the
			// Compose analysis, so that the refused result has an
			// inputDigest (reading D5): the native inputs and the declared
			// Compose files that exist inside the root.
			for _, file := range composeFiles {
				abs := filepath.Join(configDir, filepath.FromSlash(file))
				if _, err := project.ConfinedRegularFile(canonical, abs); err != nil {
					continue
				}
				if rel, err := filepath.Rel(canonical, abs); err == nil {
					inputs = append(inputs, filepath.ToSlash(rel))
				}
			}
			d.InputFiles = dedupe(inputs)
			return d, refusal
		}
		d.Compose = compose
		d.Classification = append(d.Classification, compose.Entries...)
		inputs = append(inputs, compose.InputFiles...)
	}
	d.InputFiles = dedupe(inputs)
	sortClassification(d.Classification)
	return d, nil
}

// sortClassification orders the entries by service, kind and target; entries
// that tie keep the document order.
func sortClassification(entries []Entry) {
	sort.SliceStable(entries, func(i, j int) bool {
		a, b := entries[i], entries[j]
		if a.Service != b.Service {
			return a.Service < b.Service
		}
		if a.Kind != b.Kind {
			return a.Kind < b.Kind
		}
		return a.Target < b.Target
	})
}

func dedupe(list []string) []string {
	seen := map[string]bool{}
	out := make([]string, 0, len(list))
	for _, item := range list {
		if !seen[item] {
			seen[item] = true
			out = append(out, item)
		}
	}
	return out
}

func asMap(value any) map[string]any {
	out, _ := value.(map[string]any)
	return out
}

func asList(value any) []any {
	out, _ := value.([]any)
	return out
}

func readLimited(path string, limit int64) ([]byte, error) {
	file, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	data, err := io.ReadAll(io.LimitReader(file, limit+1))
	if err != nil {
		return nil, err
	}
	if int64(len(data)) > limit {
		return nil, errors.New("over bound")
	}
	return data, nil
}

// composeFileList reads dockerComposeFile (a string or a list of strings) and
// service (LC-330 detection).
func composeFileList(native map[string]any) ([]string, bool, *refusal) {
	value, present := native["dockerComposeFile"]
	if !present || value == nil {
		return nil, false, nil
	}
	var files []string
	switch typed := value.(type) {
	case string:
		files = []string{typed}
	case []any:
		for _, item := range typed {
			text, ok := item.(string)
			if !ok {
				return nil, true, refuse(CodeUnsupportedDefinition, "dockerComposeFile holds an entry that is not a string")
			}
			files = append(files, text)
		}
	default:
		return nil, true, refuse(CodeUnsupportedDefinition, "dockerComposeFile is neither a string nor a list of strings")
	}
	if service, ok := native["service"].(string); !ok || service == "" {
		return nil, true, refuse(CodeUnsupportedDefinition, "a Compose definition needs a service member")
	}
	return files, true, nil
}

// nativeBuildInputs is the build part of inputSet.files: the Dockerfile and
// the files directly inside the build context, where the definition has a
// build member.
func nativeBuildInputs(root, configDir string, native map[string]any) ([]string, *refusal) {
	build := asMap(native["build"])
	dockerfile, context := "", ""
	if build != nil {
		dockerfile, _ = build["dockerfile"].(string)
		context, _ = build["context"].(string)
	}
	if legacy, ok := native["dockerFile"].(string); ok && dockerfile == "" {
		dockerfile = legacy
		if text, ok := native["context"].(string); ok && context == "" {
			context = text
		}
	}
	if build == nil && dockerfile == "" {
		return nil, nil
	}
	var out []string
	if dockerfile != "" {
		abs := resolveAgainst(configDir, dockerfile)
		rel, inside := insideRoot(root, abs)
		if !inside {
			return nil, refuse(CodeInvalidInput, "build.dockerfile is outside the project root")
		}
		if info, err := os.Stat(abs); err != nil || !info.Mode().IsRegular() {
			return nil, refuse(CodeInvalidInput, "build.dockerfile is absent or not a regular file: "+safeName(rel))
		}
		out = append(out, filepath.ToSlash(rel))
	}
	contextDir := configDir
	if context != "" {
		contextDir = resolveAgainst(configDir, context)
	}
	if _, inside := insideRoot(root, contextDir); !inside {
		return nil, refuse(CodeInvalidInput, "build.context is outside the project root")
	}
	files, refusal := contextFiles(root, contextDir)
	if refusal != nil {
		return nil, refusal
	}
	return append(out, files...), nil
}

// InputDigest computes inputDigest (LC-070) over the input files, bound to the
// policy digest and to the digest of the resolved Dev Container CLI launcher.
// A native definition is hashed sorted by path; a Compose definition in the
// order of LC-332, so that reordering dockerComposeFile changes the digest.
func (d *Definition) InputDigest(policyDigest, launcherDigest string) (project.InputManifest, string, error) {
	var (
		manifest project.InputManifest
		digest   string
		err      error
	)
	if d.Compose != nil {
		manifest, digest, err = project.HashOrderedInputManifest(d.Root, d.InputFiles, policyDigest, launcherDigest)
	} else {
		manifest, digest, err = project.HashInputManifest(d.Root, d.InputFiles, policyDigest, launcherDigest)
	}
	if err != nil {
		return manifest, "", refuse(CodeInvalidInput, "the declared input files cannot be hashed: a file is absent, outside the root, not regular, changed or beyond the bounds")
	}
	return manifest, digest, nil
}

// Gate is the approval consequence of a classification.
type Gate struct {
	// NeedsApproval is true where an entry of class sensitive needs the
	// approval of LC-082 (LC-076).
	NeedsApproval bool
	// Warnings are the warning codes of the classification.
	Warnings []string
}

var refusedAlways = set("runtime_socket_mount", "privileged", "host_namespace", "broad_bind_mount")

// Gate applies LC-074 to LC-076 (and LC-335 for services). The refusals are
// sensitive_request_refused for a kind that no approval can add and
// unsupported_definition for a host hook; the first names the entry, never a
// value.
func (d *Definition) Gate() (Gate, error) {
	var gate Gate
	for _, entry := range d.Classification {
		if refusedAlways[entry.Kind] {
			return gate, refuse(CodeSensitiveRefused, "the definition requests "+entry.String()+", which no approval can allow")
		}
	}
	if len(d.HostHooks) > 0 {
		return gate, refuse(CodeUnsupportedDefinition, "the definition runs a hook on the host: "+safeName(strings.Join(d.HostHooks, ", ")))
	}
	for _, entry := range d.Classification {
		switch {
		case entry.Kind == "not_inspected":
			gate.Warnings = appendOnce(gate.Warnings, "features_not_inspected")
		case entry.Class == classSensitive:
			gate.NeedsApproval = true
		}
	}
	return gate, nil
}

func appendOnce(list []string, item string) []string {
	for _, existing := range list {
		if existing == item {
			return list
		}
	}
	return append(list, item)
}

// mountSources reads the `source` (or `src`) of every entry of `mounts`,
// whether the entry is a string of comma-separated key=value pairs or an
// object.
func mountSources(value any) []string {
	var out []string
	for _, entry := range asList(value) {
		switch item := entry.(type) {
		case string:
			for _, pair := range strings.Split(item, ",") {
				key, val, ok := strings.Cut(strings.TrimSpace(pair), "=")
				if ok && (key == "source" || key == "src") {
					out = append(out, val)
				}
			}
		case map[string]any:
			for _, key := range []string{"source", "src"} {
				if text, ok := item[key].(string); ok {
					out = append(out, text)
				}
			}
		}
	}
	return out
}
