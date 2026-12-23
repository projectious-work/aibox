package lifecycle

import (
	"encoding/json"
	"errors"
	"io"
	"os"
	"path/filepath"
	"slices"
	"sort"
	"strings"

	"github.com/projectious-work/aibox/internal/jsonc"

	"github.com/projectious-work/aibox/internal/credentialdelivery"
	"github.com/projectious-work/aibox/internal/project"
	"github.com/projectious-work/aibox/internal/redact"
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

	// in holds the bytes of every input file of this computation.
	in *inputs
	// native is the configuration as decoded, sub the substitution of the
	// child environment.
	native map[string]any
	sub    substitution
	found  sources
	// features are the local Feature directories with their members.
	features []localFeature
	// HookLines is the host hook as the pinned CLI will run it, HookFiles
	// the files below the root that it names.
	HookLines []string
	// HookBytes is the length of the host command (hostHook.commandLimitBytes).
	HookBytes int
	HookFiles []string
	// composeSources are the host paths of the Compose files.
	composeSources []hostSource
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
	return LoadDefinitionEnv(root, redact, nil)
}

// LoadDefinitionEnv is LoadDefinition with the child environment whose values
// the variables of the definition take.
func LoadDefinitionEnv(root string, redact func(string) string, environ []string) (*Definition, error) {
	canonical, err := project.CanonicalRoot(root)
	if err != nil {
		return nil, refuse(CodeInvalidInput, "the project root cannot be resolved")
	}
	configAbs := filepath.Join(canonical, filepath.FromSlash(ConfigRelPath))
	configReal, err := project.ConfinedRegularFile(canonical, configAbs)
	if err != nil {
		return nil, refuse(CodeInvalidInput, "the configuration file "+ConfigRelPath+" is absent or outside the root")
	}
	in := newInputs(canonical)
	declaration, err := in.read(configReal, maxDeclarationBytes)
	if err != nil {
		return nil, refuse(CodeInvalidInput, "the configuration file cannot be read within the bounds")
	}
	standard, err := jsonc.Standardize(declaration)
	if errors.Is(err, jsonc.ErrAmbiguous) {
		return nil, readDifferently(ConfigRelPath)
	}
	if err != nil {
		return nil, refuse(CodeInvalidInput, "the configuration file is not JSON with comments")
	}
	var native map[string]any
	if err := json.Unmarshal(standard, &native); err != nil {
		return nil, refuse(CodeInvalidInput, "the configuration file is not a JSON object")
	}
	entries, _, err := credentialdelivery.ClassifyWithVolumes(declaration, redact, func(source string) bool { return foreignHomeVolume(source, canonical) })
	if err != nil {
		return nil, refuse(CodeInvalidInput, "the configuration file cannot be classified")
	}
	configDir := filepath.Dir(configAbs)
	d := &Definition{Root: canonical, ConfigPath: configAbs, in: in, native: native,
		sub: substitution{env: environMap(environ), root: canonical, container: placeholderFolder}}
	if refusal := configurationVariables(native); refusal != nil {
		return nil, refusal
	}
	d.HasFeatures = len(asMap(native["features"])) > 0
	d.MountSources = mountSources(native["mounts"])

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
			d.HookLines = hookDisplay(d.sub.value(native["initializeCommand"]))
			d.HookBytes = stringBytes(d.sub.value(native["initializeCommand"]))
			d.HostHooks = append(d.HostHooks, entry.Target)
		}
	}

	inputs := []string{ConfigRelPath}
	lockfile := filepath.Join(configDir, "devcontainer-lock.json")
	if _, err := os.Stat(lockfile); err == nil {
		d.HasLockfile = true
		if data, err := in.read(resolvedPath(lockfile), maxDeclarationBytes); err == nil {
			if _, err := jsonc.Standardize(data); errors.Is(err, jsonc.ErrAmbiguous) {
				return nil, readDifferently(lockfileName)
			}
		}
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
		d.found.home, d.found.env = d.sub.env["HOME"], d.sub.env
		compose, refusal := loadCompose(canonical, configDir, composeFiles, service, runServices, in, &d.found)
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
		if refusal := composeArguments(native["runServices"], compose); refusal != nil {
			d.InputFiles = dedupe(append(inputs, compose.InputFiles...))
			return d, refusal
		}
		d.Classification = append(d.Classification, compose.Entries...)
		inputs = append(inputs, compose.InputFiles...)
	}
	if refusal := argumentValue("image", native["image"]); refusal != nil {
		d.InputFiles = dedupe(inputs)
		return d, refusal
	}
	local, featureFiles, refusal := loadLocalFeatures(in, canonical, configDir, asMap(native["features"]))
	if refusal != nil {
		return nil, refusal
	}
	d.features = local
	inputs = append(inputs, featureFiles...)
	if len(d.HostHooks) > 0 {
		files, refusal := hookFiles(canonical, canonical, configDir, d.sub.value(native["initializeCommand"]))
		if refusal != nil {
			return nil, refusal
		}
		d.HookFiles = files
		inputs = append(inputs, files...)
	}
	d.composeSources = append([]hostSource{}, d.found.list...)
	d.collectSources(configDir)
	for _, source := range d.found.list {
		if abs, ok := source.lexical(d.sub.env["HOME"]); ok {
			if refusal := checkBelowRoot(canonical, canonical, abs); refusal != nil {
				return nil, refusal
			}
		}
	}
	d.InputFiles = dedupe(inputs)
	if len(d.InputFiles) > maxInputFiles {
		return nil, refuse(CodeInvalidInput, "the input set holds too many files")
	}
	sortClassification(d.Classification)
	// every input file is read now, so that the digest is over one read of
	// each (LC-070); a file that cannot be read fails when it is hashed
	for _, rel := range d.InputFiles {
		_, _ = in.sum(rel)
	}
	afterInputsRead(canonical, environ)
	return d, nil
}

// volumeNames are the named volumes that the definition holds.
func (d *Definition) volumeNames() map[string]string { return d.found.volumes }

// wantsGPU reports hostRequirements.gpu present and not false.
func (d *Definition) wantsGPU() bool {
	value, ok := asMap(d.native["hostRequirements"])["gpu"]
	return ok && value != nil && value != false
}

// collectSources records the host paths of the native definition and of its
// local Features.
func (d *Definition) collectSources(configDir string) {
	for _, element := range asList(d.native["mounts"]) {
		d.found.mountElement(element, d.sub, d.Root)
	}
	if element, ok := d.native["workspaceMount"]; ok && element != nil {
		d.found.mountElement(element, d.sub, d.Root)
	} else if d.Compose == nil {
		d.found.bind(d.Root, "", d.Root)
	}
	d.found.runArgs(asList(d.native["runArgs"]), d.sub, d.Root)
	d.found.buildOptions(asList(asMap(d.native["build"])["options"]), d.sub, d.Root)
	for _, feature := range d.features {
		for _, element := range asList(feature.members["mounts"]) {
			d.found.mountElement(element, d.sub, d.Root)
		}
	}
}

// configurationVariables is LC-369 (a): no variable in a member that names a
// file, a folder, a service or a cache.
func configurationVariables(native map[string]any) *refusal {
	build := asMap(native["build"])
	values := map[string]any{
		"dockerComposeFile": native["dockerComposeFile"], "service": native["service"], "dockerFile": native["dockerFile"],
		"context": native["context"], "build.dockerfile": build["dockerfile"], "build.context": build["context"],
		"build.cacheFrom": build["cacheFrom"],
	}
	for _, key := range sortedKeys(values) {
		items := []any{values[key]}
		if list, ok := values[key].([]any); ok {
			items = list
		}
		for _, item := range items {
			if text, ok := item.(string); ok && strings.Contains(text, "${") {
				return refuse(CodeUnsupportedDefinition, ConfigRelPath+" key "+key+": a variable is not supported there")
			}
		}
	}
	return nil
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
		if refusal := checkBelowRoot(root, root, abs); refusal != nil {
			return nil, refusal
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
	if refusal := checkBelowRoot(root, root, contextDir); refusal != nil {
		return nil, refusal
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
	manifest, digest, err := project.HashReadManifest(d.Root, d.InputFiles, policyDigest, launcherDigest, d.Compose == nil, d.in.sum)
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

// readDifferently is LC-381.
func readDifferently(file string) *refusal {
	return refuse(CodeUnsupportedDefinition, visible(file)+" is read differently by the Dev Container CLI: a carriage return without a line feed in a // comment, the name __proto__, constructor or prototype, a byte order mark or text that is not valid Unicode")
}

// argumentValue refuses a value of the definition that a child would read as
// an option (LC-387).
func argumentValue(member string, value any) *refusal {
	if text, ok := value.(string); ok && strings.HasPrefix(text, "-") {
		return refuse(CodeUnsupportedDefinition, member+" starts with -, which a child process reads as an option")
	}
	return nil
}

// composeArguments is LC-387 for a Compose definition: the names of the
// services and of the project start with no -, and runServices holds declared
// services only.
func composeArguments(runServices any, compose *Compose) *refusal {
	for _, name := range append([]string{compose.Service, compose.ProjectName}, compose.Services...) {
		if refusal := argumentValue("a service or project name", name); refusal != nil {
			return refusal
		}
	}
	list, ok := runServices.([]any)
	if !ok && runServices != nil {
		return refuse(CodeUnsupportedDefinition, "runServices is not a list")
	}
	for _, element := range list {
		name, ok := element.(string)
		if !ok || !slices.Contains(compose.Services, name) {
			return refuse(CodeUnsupportedDefinition, "runServices holds a value that is no service of the Compose files")
		}
	}
	return nil
}

// Gate applies LC-074 to LC-076, LC-360 and LC-366 (and LC-335 for
// services). Its refusals are sensitive_request_refused: the message names the
// entry, never a value. A host hook is not refused here; its approval is part
// of the authorization (LC-075).
func (d *Definition) Gate(protected Protected) (Gate, error) {
	var gate Gate
	for _, entry := range d.Classification {
		if refusedAlways[entry.Kind] {
			return gate, refuse(CodeSensitiveRefused, "the definition requests "+visible(entry.String())+", which no approval can allow")
		}
	}
	held := d.heldEntries(d.sub.withFolder(""))
	for _, feature := range d.features {
		added := memberEntries(feature.members, d.sub.withFolder(""), d.foreignVolume)
		if entry, found := newSensitive(added, held, false); found {
			return gate, refuse(CodeSensitiveRefused, "a local Feature requests "+entry.kind+" ("+visible(entry.member)+") that the definition does not hold: "+visible(feature.dir))
		}
	}
	if d.found.refused != nil {
		return gate, d.found.refused
	}
	if refusal := d.checkProtected(protected); refusal != nil {
		return gate, refusal
	}
	if refusal := d.permitted(); refusal != nil {
		return gate, refusal
	}
	for _, entry := range d.Classification {
		switch {
		case entry.Kind == "not_inspected" && entry.Input != "" && relativeReference(entry.Target):
			// LC-360 classified what this local Feature declares
		case entry.Kind == "not_inspected":
			gate.Warnings = appendOnce(gate.Warnings, "features_not_inspected")
		case entry.Kind == "host_hook":
		case entry.Class == classSensitive:
			gate.NeedsApproval = true
		}
	}
	return gate, nil
}

// heldEntries is the classification of the definition's own members that
// metadata can repeat.
func (d *Definition) heldEntries(sub substitution) []memberEntry {
	members := map[string]any{}
	for _, key := range membersRead {
		if value, present := d.native[key]; present {
			members[key] = value
		}
	}
	return memberEntries(members, sub, d.foreignVolume)
}

func (d *Definition) foreignVolume(source string) bool { return foreignHomeVolume(source, d.Root) }

// checkProtected is protectedPathRule and the broad and socket rules on the
// resolved sources.
func (d *Definition) checkProtected(protected Protected) *refusal {
	// A volume that binds a protected path is refused too. A device that is
	// itself a broad path stays a volume that needs approval, as the
	// definition fixtures of the contract state.
	for _, device := range d.found.devices {
		if _, broad := refusedMount(device, ""); !broad && protected.meets(device) {
			return refuse(CodeSensitiveRefused, "a volume of the definition binds a path that aibox protects, which no approval can allow")
		}
	}
	for _, source := range d.found.list {
		if source.linksOnly {
			continue
		}
		abs, ok := source.lexical(d.sub.env["HOME"])
		if !ok {
			continue
		}
		if protected.meets(abs) {
			return refuse(CodeSensitiveRefused, "a source of the definition is, holds or lies in a path that aibox protects (operator policy, records, executables, settings or engine socket), which no approval can allow: "+visible((*redact.Redactor)(nil).All(abs)))
		}
		if kind, refused := refusedMount(resolvedPath(abs), source.target); refused && (!source.build || kind == "runtime_socket_mount") {
			return refuse(CodeSensitiveRefused, "the definition requests "+kind+":sensitive, which no approval can allow: "+
				visible((*redact.Redactor)(nil).All(abs)))
		}
	}
	return nil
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
