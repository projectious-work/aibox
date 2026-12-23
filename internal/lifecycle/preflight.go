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

// registryRepository is R of metadata.lockfileRule: the key in lower case
// without digest and tag.
func registryRepository(key string) string {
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
	Configuration       map[string]any `json:"configuration"`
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
		parsed.Configuration == nil || parsed.MergedConfiguration == nil || parsed.Workspace.Folder == nil {
		return f.failedOrPartial(CodeChildFailed, "devcontainer read-configuration did not report the merged configuration.")
	}
	if member := f.readOtherwise(parsed.Configuration, renamed, *parsed.Workspace.Folder); member != "" {
		return f.refusedComparison(member)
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

// comparedMembers are metadata.configurationComparison.members.
var comparedMembers = []string{"initializeCommand", "runArgs", "mounts", "workspaceMount", "workspaceFolder", "service",
	"runServices", "dockerComposeFile", "image", "build", "dockerFile", "context", "containerEnv", "remoteUser",
	"overrideCommand", "features"}

// readOtherwise names the first member that the CLI read otherwise than aibox
// (LC-382), or "". What the CLI reports is taken as returned; the member of
// the document is substituted, its Feature keys those of the private copy
// where one was passed (renamed maps them back).
func (f *flow) readOtherwise(configuration map[string]any, renamed map[string]string, folder string) string {
	sub := f.def.sub.withFolder(folder)
	for _, member := range comparedMembers {
		written := f.def.native[member]
		// the pinned CLI substitutes this one again and again
		if text, ok := written.(string); ok && member == "workspaceFolder" && strings.Contains(text, "${containerWorkspaceFolder") {
			return member
		}
		if member == "features" {
			read := map[string]any{}
			for key, value := range asMap(written) {
				for pinned, original := range renamed {
					if original == key {
						key = pinned
					}
				}
				read[key] = value
			}
			if len(read) > 0 {
				written = read
			}
		}
		left, right := sub.value(written), configuration[member]
		if emptyValue(left) && emptyValue(right) {
			continue
		}
		if !reflect.DeepEqual(left, right) {
			return member
		}
	}
	return ""
}

// emptyValue reports whether a member is absent or an empty array or object,
// which the comparison holds equal.
func emptyValue(value any) bool {
	switch typed := value.(type) {
	case nil:
		return true
	case []any:
		return len(typed) == 0
	case map[string]any:
		return len(typed) == 0
	}
	return false
}

// refusedComparison is the refusal of a member that the CLI read otherwise.
func (f *flow) refusedComparison(member string) *contract.Result {
	return f.refusedOrPartial(CodeSensitiveRefused, "The Dev Container CLI reads "+member+
		" of the configuration otherwise than aibox classified it.")
}

// compareExisting is LC-361 and LC-382 before the start of an existing
// container: read-configuration without the merged configuration and without
// an override serves the comparison alone.
func (f *flow) compareExisting() *contract.Result {
	argv := f.rt.ReadConfigurationOfExistingArgv(f.req.RequestID, f.def.Compose != nil)
	out, runErr := f.rt.call(f.ctx, f.tools.Devcontainer, argv)
	if f.ctx.Err() != nil {
		return f.interrupted(f.ctx.Err())
	}
	var parsed mergedOutput
	if runErr != nil || out.Truncated || json.Unmarshal([]byte(strings.TrimSpace(out.Stdout)), &parsed) != nil ||
		parsed.Configuration == nil || parsed.Workspace.Folder == nil {
		return f.failedOrPartial(CodeChildFailed, "devcontainer read-configuration did not report the configuration.")
	}
	if member := f.readOtherwise(parsed.Configuration, nil, *parsed.Workspace.Folder); member != "" {
		return f.refusedComparison(member)
	}
	return nil
}

// checkMerged applies LC-361 and LC-366 to the merged members.
func (f *flow) checkMerged(merged map[string]any, folder string) error {
	f.containerFolder = folder
	if refusal := permittedForms(merged); refusal != nil {
		return refusal
	}
	sub := f.def.sub.withFolder(folder)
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
