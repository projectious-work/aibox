package lifecycle

import (
	"bytes"
	"encoding/json"
	"errors"
	"io/fs"
	"os"
	"path"
	"path/filepath"
	"reflect"
	"runtime"
	"slices"
	"strings"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/jsonc"
)

// revalidate computes the classification and the input digest again (LC-375):
// input_changed, or after an effect the partial result of LC-143.
func (f *flow) revalidate() *contract.Result {
	digest, err := f.recompute(f.ctx)
	if f.ctx.Err() != nil {
		return f.interrupted(f.ctx.Err())
	}
	if err == nil && digest == f.digest {
		return nil
	}
	completed, _ := f.m.Journal.Effects()
	stopped := false
	for _, effect := range completed {
		stopped = stopped || effect.Action == "stop" || effect.Action == "remove"
	}
	switch {
	case stopped:
		return f.partial(CodePostcondition, "The declared input changed after containers were stopped or removed; nothing further was run.")
	case err != nil:
		return f.stepError(err)
	}
	return f.refusedOrPartial(CodeInputChanged, "The declared input changed since the request was approved.")
}

// unchangedAfterStop is the second sentence of LC-375: a rebuild removes
// nothing where the input differs once every member is stopped.
func (f *flow) unchangedAfterStop() *contract.Result {
	approved := f.def
	var now *Definition
	f.recomputed = &now
	digest, err := f.recompute(f.ctx)
	f.recomputed = nil
	if f.ctx.Err() != nil {
		return f.interrupted(f.ctx.Err())
	}
	if err == nil && digest == f.digest {
		return nil
	}
	message := "The declared input changed while the containers were stopped; no container was removed and the stopped containers are kept."
	if !f.req.FrozenLockfile && now != nil && onlyLockfileDiffers(approved, now) {
		message += " The build wrote the lockfile. Run `aibox build --no-frozen-lockfile` first, then confirm the rebuild for the new digest."
	}
	return f.partial(CodePostcondition, message)
}

// onlyLockfileDiffers reports whether two computations of the input set differ
// in the lockfile and in nothing else (LC-375).
func onlyLockfileDiffers(before, after *Definition) bool {
	lockfile := path.Join(path.Dir(ConfigRelPath), lockfileName)
	differs := false
	for _, rel := range append(append([]string{}, before.InputFiles...), after.InputFiles...) {
		was, errWas := before.in.sum(rel)
		is, errIs := after.in.sum(rel)
		same := errWas == nil && errIs == nil && was.Digest == is.Digest &&
			slices.Contains(before.InputFiles, rel) && slices.Contains(after.InputFiles, rel)
		if same {
			continue
		}
		if rel != lockfile {
			return false
		}
		differs = true
	}
	return differs
}

type lockEntry struct {
	Resolved  string `json:"resolved"`
	Integrity string `json:"integrity"`
}

// lockfile reads devcontainer-lock.json next to the configuration from the
// inputs of this computation; an absent or unreadable file records nothing.
func (f *flow) lockfile() map[string]lockEntry {
	data, err := f.def.in.read(filepath.Join(f.configDir(), lockfileName), maxDeclarationBytes)
	if err != nil {
		return nil
	}
	// by exact names, as JSON.parse reads them: decoding into a struct would
	// accept a member in another case
	var parsed map[string]any
	standard, err := jsonc.Standardize(data)
	if err != nil || json.Unmarshal(standard, &parsed) != nil {
		return nil
	}
	out := map[string]lockEntry{}
	for key, value := range asMap(parsed["features"]) {
		entry := asMap(value)
		resolved, _ := entry["resolved"].(string)
		integrity, _ := entry["integrity"].(string)
		out[key] = lockEntry{Resolved: resolved, Integrity: integrity}
	}
	return out
}

// registryFeature reports whether a key of `features` names a Feature of a
// registry: no relative path and no address of an archive.
func registryFeature(key string) bool {
	lower := strings.ToLower(key)
	return !strings.HasPrefix(key, ".") && !strings.HasPrefix(lower, "http://") && !strings.HasPrefix(lower, "https://")
}

// legacyNames are lockfile.legacyNames: the short names that the pinned CLI
// maps to a registry name and keeps as userFeatureId.
var legacyNames = func() map[string]string {
	const features = "ghcr.io/devcontainers/features/"
	out := map[string]string{"golang": features + "go", "common": features + "common-utils"}
	for _, name := range []string{"aws-cli", "azure-cli", "desktop-lite", "docker-in-docker", "docker-from-docker", "dotnet",
		"git", "git-lfs", "github-cli", "java", "kubectl-helm-minikube", "node", "powershell", "python", "ruby", "rust", "sshd", "terraform"} {
		out[name] = features + name
	}
	return out
}()

// otherName is the full form to write for a key that the CLI reads in another
// way than as a registry name: another short name, or owner/repository/feature.
func otherName(key string) string {
	if _, legacy := legacyNames[key]; legacy {
		return ""
	}
	first, rest, nested := strings.Cut(key, "/")
	switch {
	case !nested:
		switch first {
		case "gradle", "maven":
			return "ghcr.io/devcontainers/features/java"
		case "jupyterlab":
			return "ghcr.io/devcontainers/features/python"
		}
		return "<registry>/<namespace>/" + visible(key)
	case !strings.ContainsAny(first, ".:") && first != "localhost" && rest != "":
		return "ghcr.io/" + visible(key)
	}
	return ""
}

// registryRepository is R of metadata.lockfileRule: the key in lower case
// without digest and tag, a legacy name the one that it maps to.
func registryRepository(key string) string {
	if mapped, legacy := legacyNames[key]; legacy {
		return mapped
	}
	repository, _, _ := strings.Cut(strings.ToLower(key), "@")
	last := strings.LastIndexByte(repository, '/') + 1
	name, _, _ := strings.Cut(repository[last:], ":")
	return repository[:last] + name
}

// checkResolved is LC-385 as the files decide it: a resolved value names the
// registry and repository of its key and the digest of integrity.
func (f *flow) checkResolved() *contract.Result {
	lock := f.lockfile()
	for _, key := range sortedKeys(asMap(f.def.native["features"])) {
		if registryFeature(key) {
			if full := otherName(key); full != "" {
				return f.fail(CodeUnsupportedDefinition, contract.Refused, "The Feature "+visible(key)+
					" is a name that the Dev Container CLI reads in another way; write "+full+".")
			}
		}
		entry, ok := lock[key]
		if !ok {
			continue
		}
		valid := !strings.Contains(entry.Resolved, "@sha256:")
		if registryFeature(key) {
			valid = strings.HasPrefix(entry.Integrity, "sha256:") && entry.Resolved == registryRepository(key)+"@"+entry.Integrity
		}
		if !valid {
			return f.fail(CodeUnsupportedDefinition, contract.Refused, "The lockfile resolves the Feature "+visible(key)+
				" to something other than its own registry, repository and integrity; update the lockfile with `devcontainer upgrade`.")
		}
	}
	return nil
}

const lockfileName = "devcontainer-lock.json"

func (f *flow) configDir() string { return filepath.Dir(f.def.ConfigPath) }

// pinnedCopy is the configuration with the key of each Feature that the
// lockfile resolves to a digest replaced by that resolved value (LC-362).
// renamed maps the new key to the key of the configuration.
func pinnedCopy(configuration []byte, lock map[string]lockEntry) (copied []byte, renamed map[string]string, err error) {
	standard, err := jsonc.Standardize(configuration)
	if err != nil {
		return nil, nil, err
	}
	decoder := json.NewDecoder(bytes.NewReader(standard))
	if _, err := decoder.Token(); err != nil {
		return nil, nil, err
	}
	type splice struct {
		from, to int
		key      string
	}
	var splices []splice
	renamed = map[string]string{}
	for decoder.More() {
		key, err := decoder.Token()
		if err != nil {
			return nil, nil, err
		}
		if key != "features" {
			var skipped json.RawMessage
			if err := decoder.Decode(&skipped); err != nil {
				return nil, nil, err
			}
			continue
		}
		open, err := decoder.Token()
		if err != nil {
			return nil, nil, err
		}
		if open != json.Delim('{') {
			break // no object: nothing of it is pinned
		}
		for decoder.More() {
			from := int(decoder.InputOffset())
			token, err := decoder.Token()
			if err != nil {
				return nil, nil, err
			}
			name, _ := token.(string)
			to := int(decoder.InputOffset())
			from += bytes.IndexByte(standard[from:to], '"')
			if entry, ok := lock[name]; ok && strings.Contains(entry.Resolved, "@sha256:") && entry.Resolved != name {
				splices = append(splices, splice{from, to, entry.Resolved})
				renamed[entry.Resolved] = name
			}
			var skipped json.RawMessage
			if err := decoder.Decode(&skipped); err != nil {
				return nil, nil, err
			}
		}
		// the closing bracket; a later `features` member is pinned too
		if _, err := decoder.Token(); err != nil {
			return nil, nil, err
		}
	}
	if len(splices) == 0 {
		return nil, renamed, nil
	}
	at := 0
	for _, one := range splices {
		quoted, err := json.Marshal(one.key)
		if err != nil {
			return nil, nil, err
		}
		copied = append(append(copied, standard[at:one.from]...), quoted...)
		at = one.to
	}
	return append(copied, standard[at:]...), renamed, nil
}

// preflightDir is the directory that holds the private copies.
func (f *flow) preflightDir() string { return filepath.Join(f.s.cfg.LockDir, "preflight") }

// removeStalePreflight removes the copies that other operations of this
// environment left (LC-362). No symbolic link is followed.
func (f *flow) removeStalePreflight() {
	info, err := os.Lstat(f.preflightDir())
	if err != nil || !info.IsDir() {
		return
	}
	for _, record := range f.records {
		if record.OperationID != f.req.RequestID {
			_ = os.RemoveAll(filepath.Join(f.preflightDir(), record.OperationID))
		}
	}
}

// writePinned writes the private copy with the modes of metadata.pinnedConfig,
// whatever the umask.
func (f *flow) writePinned(content []byte) (path string, remove func(), err error) {
	base := f.preflightDir()
	if err := os.Mkdir(base, 0o700); err == nil {
		if err := os.Chmod(base, 0o700); err != nil {
			return "", nil, err
		}
	} else if !errors.Is(err, fs.ErrExist) {
		return "", nil, err
	}
	info, err := os.Lstat(base)
	if err != nil || !info.IsDir() || info.Mode().Perm()&0o077 != 0 || !ownedByEffectiveUser(info) {
		return "", nil, errors.New("the preflight directory is not a private directory of this user")
	}
	dir := filepath.Join(base, f.req.RequestID)
	if err := os.RemoveAll(dir); err != nil {
		return "", nil, err
	}
	if err := os.Mkdir(dir, 0o700); err != nil {
		return "", nil, err
	}
	remove = func() { _ = os.RemoveAll(dir) }
	path = filepath.Join(dir, "devcontainer.json")
	file, err := os.OpenFile(path, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o600)
	if err == nil {
		err = errors.Join(os.Chmod(dir, 0o700), file.Chmod(0o600))
		if err == nil {
			_, err = file.Write(content)
		}
		err = errors.Join(err, file.Close())
	}
	if err != nil {
		remove()
		return "", nil, err
	}
	return path, remove, nil
}

type mergedOutput struct {
	MergedConfiguration map[string]any `json:"mergedConfiguration"`
	Features            struct {
		Sets []struct {
			ComputedDigest string `json:"computedDigest"`
			Source         struct {
				Type          string `json:"type"`
				UserFeatureID string `json:"userFeatureId"`
			} `json:"sourceInformation"`
		} `json:"featureSets"`
	} `json:"featuresConfiguration"`
	Workspace struct {
		Folder *string `json:"workspaceFolder"`
	} `json:"workspace"`
}

// readConfiguration is LC-361 to LC-363: the metadata check before aibox
// creates a container and before the preflight build of a rebuild.
func (f *flow) readConfiguration() *contract.Result {
	lock := f.lockfile()
	declaration, err := f.def.in.read(f.def.ConfigPath, maxDeclarationBytes)
	if err != nil {
		return f.stepError(err)
	}
	named := map[string]lockEntry{}
	for key := range asMap(f.def.native["features"]) {
		if entry, ok := lock[key]; ok {
			named[key] = entry
		}
	}
	content, renamed, err := pinnedCopy(declaration, named)
	if err != nil {
		return f.stepError(err)
	}
	override := ""
	if content != nil {
		if within(f.root, resolvedPath(f.s.cfg.LockDir)) {
			return f.failedOrPartial(CodeInvalidInput, "The lock directory lies inside the project root.")
		}
		path, remove, err := f.writePinned(content)
		if err != nil {
			return f.failedOrPartial(CodeInternal, "The private copy of the configuration cannot be created.")
		}
		defer remove()
		override = path
	}
	argv := f.rt.ReadConfigurationArgv(f.req.RequestID, override, f.def.Compose != nil)
	out, runErr := f.rt.call(f.ctx, f.tools.Devcontainer, argv)
	if f.ctx.Err() != nil {
		return f.interrupted(f.ctx.Err())
	}
	var parsed mergedOutput
	if runErr != nil || out.Truncated || json.Unmarshal([]byte(strings.TrimSpace(out.Stdout)), &parsed) != nil ||
		parsed.MergedConfiguration == nil || parsed.Workspace.Folder == nil {
		return f.failedOrPartial(CodeChildFailed, "devcontainer read-configuration did not report the merged configuration.")
	}
	if err := f.checkMerged(parsed.MergedConfiguration, *parsed.Workspace.Folder); err != nil {
		return f.stepError(err)
	}
	seen := map[string]bool{}
	for _, set := range parsed.Features.Sets {
		if set.Source.Type == "oci" {
			name := set.Source.UserFeatureID
			if original, ok := renamed[name]; ok {
				name = original
			}
			seen[name] = true
		}
	}
	for _, key := range sortedKeys(asMap(f.def.native["features"])) {
		if registryFeature(key) && !seen[key] {
			return f.refusedOrPartial(CodeUnsupportedDefinition, "The Dev Container CLI does not take the Feature "+visible(key)+
				" from its registry.")
		}
	}
	// lockfileRule
	for _, set := range parsed.Features.Sets {
		if set.Source.Type != "oci" && set.Source.Type != "direct-tarball" {
			continue
		}
		name := set.Source.UserFeatureID
		if original, ok := renamed[name]; ok {
			name = original
		}
		entry, ok := lock[name]
		if !ok && !f.req.FrozenLockfile {
			continue
		}
		if !ok || entry.Integrity != set.ComputedDigest {
			return f.refusedOrPartial(CodeUnsupportedDefinition, "The Feature "+visible(name)+
				" differs from the lockfile; update the lockfile with `devcontainer upgrade`.")
		}
	}
	return nil
}

// cliAnswer is the answer of read-configuration that LC-382 compares.
type cliAnswer struct {
	Configuration map[string]any `json:"configuration"`
	Workspace     struct {
		Folder *string `json:"workspaceFolder"`
		Mount  any     `json:"workspaceMount"`
	} `json:"workspace"`
}

// readOtherwise names the first member that the CLI read otherwise than aibox
// (LC-382), or "". The whole configuration is compared, at every depth and
// both ways; the exceptions of metadata.configurationComparison are applied to
// what aibox read, and configFilePath, which the CLI adds, is left out.
func (f *flow) readOtherwise(answer cliAnswer, host string) string {
	d := f.def
	folder := d.workspaceFolder()
	// the pinned CLI substitutes this one again and again
	if text, ok := d.native["workspaceFolder"].(string); ok && strings.Contains(text, "${containerWorkspaceFolder") {
		return "workspaceFolder"
	}
	sub := d.sub.withFolder(folder)
	expected, ok := convertOldMembers(d.native)
	if !ok {
		return "configuration.customizations"
	}
	expected, _ = sub.value(expected).(map[string]any)
	names := map[string]bool{}
	for name := range expected {
		names[name] = true
	}
	for name := range answer.Configuration {
		if name != "configFilePath" {
			names[name] = true
		}
	}
	for _, name := range sortedKeys(names) {
		left, written := expected[name]
		right, read := answer.Configuration[name]
		if written != read || !reflect.DeepEqual(left, right) {
			return "configuration." + visible(name)
		}
	}
	if answer.Workspace.Folder == nil || *answer.Workspace.Folder != folder {
		return "workspace.workspaceFolder"
	}
	var mount any
	if written, has := d.native["workspaceMount"]; has {
		mount = sub.value(written)
	} else if d.native["dockerComposeFile"] == nil {
		mount = defaultWorkspaceMount(d.Root, host)
	}
	if !reflect.DeepEqual(mount, answer.Workspace.Mount) {
		return "workspace.workspaceMount"
	}
	return ""
}

// defaultWorkspaceMount is the mount of the root that the pinned CLI writes
// where the definition states none.
func defaultWorkspaceMount(root, host string) string {
	field := func(text, value string) string {
		if strings.Contains(value, ",") {
			return `"` + text + `"`
		}
		return text
	}
	name := baseName(root)
	mount := "type=bind," + field("source="+root, root) + "," + field("target=/workspaces/"+name, name)
	if host != "linux" {
		mount += ",consistency=consistent"
	}
	return mount
}

// deepCopy copies a JSON value.
func deepCopy(v any) any {
	switch typed := v.(type) {
	case []any:
		out := make([]any, len(typed))
		for i, item := range typed {
			out[i] = deepCopy(item)
		}
		return out
	case map[string]any:
		out := make(map[string]any, len(typed))
		for key, item := range typed {
			out[key] = deepCopy(item)
		}
		return out
	}
	return v
}

// convertOldMembers is what the pinned CLI makes of extensions, settings and
// devPort, on a copy; false where a member that is used so has another type.
func convertOldMembers(native map[string]any) (map[string]any, bool) {
	copied, _ := deepCopy(native).(map[string]any)
	truthy := func(value any) bool { return value != nil && value != false && value != float64(0) && value != "" }
	extensions, settings := truthy(copied["extensions"]), truthy(copied["settings"])
	port, hasPort := copied["devPort"]
	if !extensions && !settings && !hasPort {
		return copied, true
	}
	object := func(of map[string]any, key string) (map[string]any, bool) {
		if !truthy(of[key]) {
			of[key] = map[string]any{}
		}
		out, ok := of[key].(map[string]any)
		return out, ok
	}
	customizations, ok := object(copied, "customizations")
	if !ok {
		return nil, false
	}
	vscode, ok := object(customizations, "vscode")
	if !ok {
		return nil, false
	}
	if extensions {
		added, ok := copied["extensions"].([]any)
		existing, isList := vscode["extensions"].([]any)
		if !ok || truthy(vscode["extensions"]) && !isList {
			return nil, false
		}
		vscode["extensions"] = append(append([]any{}, existing...), added...)
		delete(copied, "extensions")
	}
	if settings {
		added, ok := copied["settings"].(map[string]any)
		existing, isMap := object(vscode, "settings")
		if !ok || !isMap {
			return nil, false
		}
		for key, value := range added {
			if _, there := existing[key]; !there {
				existing[key] = value
			}
		}
		delete(copied, "settings")
	}
	if hasPort {
		if _, there := vscode["devPort"]; !there {
			vscode["devPort"] = port
		}
		delete(copied, "devPort")
	}
	return copied, true
}

// refusedComparison is the refusal of a member that the CLI read otherwise.
func (f *flow) refusedComparison(member string) *contract.Result {
	return f.refusedOrPartial(CodeSensitiveRefused, "The Dev Container CLI reads "+member+
		" of the configuration otherwise than aibox classified it.")
}

// compareRead is LC-382, before every delegated up: read-configuration
// without the merged configuration and without an override, which reads the
// files that up reads.
func (f *flow) compareRead() *contract.Result {
	argv := f.rt.ReadConfigurationOfExistingArgv(f.req.RequestID, f.def.Compose != nil)
	out, runErr := f.rt.call(f.ctx, f.tools.Devcontainer, argv)
	if f.ctx.Err() != nil {
		return f.interrupted(f.ctx.Err())
	}
	var answer cliAnswer
	if runErr != nil || out.Truncated || json.Unmarshal([]byte(strings.TrimSpace(out.Stdout)), &answer) != nil ||
		answer.Configuration == nil || answer.Workspace.Folder == nil {
		return f.failedOrPartial(CodeChildFailed, "devcontainer read-configuration did not report the configuration.")
	}
	if member := f.readOtherwise(answer, runtime.GOOS); member != "" {
		return f.refusedComparison(member)
	}
	return nil
}

// checkMerged applies LC-361 and LC-366 to the merged members.
func (f *flow) checkMerged(merged map[string]any, folder string) error {
	f.containerFolder = folder
	sub := f.def.sub.withFolder(folder)
	sub.id = DevcontainerID(f.def.Root, f.def.ConfigPath)
	written := map[string]any{}
	for _, key := range []string{"containerUser", "remoteUser", "containerEnv", "mounts", "capAdd", "securityOpt", "entrypoints"} {
		if value, ok := merged[key]; ok {
			written[key] = sub.value(value)
		}
	}
	if refusal := permittedForms(written, f.def.Compose != nil); refusal != nil {
		return refusal
	}
	members := map[string]any{}
	for _, key := range membersRead {
		if value, ok := merged[key]; ok {
			members[key] = value
		}
	}
	added := memberEntries(members, sub, f.def.foreignVolume)
	for _, entry := range added {
		if refusedAlways[entry.kind] {
			return refuse(CodeSensitiveRefused, "the image or a Feature requests "+entry.kind+" ("+visible(entry.member)+"), which no approval can allow")
		}
	}
	found := sources{}
	for _, element := range asList(members["mounts"]) {
		found.mountElement(element, sub, f.root)
	}
	if found.refused != nil {
		return found.refused
	}
	for _, source := range found.list {
		abs, ok := source.lexical(sub.env["HOME"])
		if !ok {
			continue
		}
		if f.protected().meets(abs) {
			return refuse(CodeSensitiveRefused, "a mount of the image or of a Feature meets a path that aibox protects, which no approval can allow")
		}
		if r := checkBelowRoot(f.root, f.root, abs); r != nil {
			return r
		}
	}
	if entry, found := newSensitive(added, f.def.heldEntries(sub), true); found {
		return refuse(CodeSensitiveRefused, "the image or a Feature requests "+entry.kind+" ("+visible(entry.member)+") that the definition does not hold; write it into the definition to approve it")
	}
	f.mergedSources = found.list
	f.mergedVolumes = found.volumes
	return nil
}
