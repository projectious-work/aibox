package harnessstate

import (
	"encoding/json"
	"errors"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"sort"
	"strings"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/credentialdelivery"
	"github.com/tailscale/hujson"
)

// MaxDefinitionBytes is the HS-097 bound on the definition that aibox and
// aibox-harness read: 2 MiB (SD-3, OPC-110 of operation-core@v1).
const MaxDefinitionBytes = 2 << 20

// ErrTooLarge is returned for a definition over MaxDefinitionBytes.
var ErrTooLarge = errors.New("definition exceeds the harness state limit")

// ParseDefinition reads a devcontainer.json (JSON with comments). A document
// that is not an object gives an empty object: every member is then absent.
func ParseDefinition(declaration []byte) (map[string]any, error) {
	if len(declaration) > MaxDefinitionBytes {
		return nil, ErrTooLarge
	}
	standard, err := hujson.Standardize(append([]byte(nil), declaration...))
	if err != nil {
		return nil, err
	}
	var value any
	if err := json.Unmarshal(standard, &value); err != nil {
		return nil, err
	}
	if object, ok := value.(map[string]any); ok {
		return object, nil
	}
	return map[string]any{}, nil
}

// FromDeclaration returns the static projection of one definition text. The
// authority section is the credential-transfer@v2 classification of the same
// text, filtered to authority.sensitiveKinds; it never echoes a value.
func FromDeclaration(declaration []byte) (*contract.HarnessState, error) {
	doc, err := ParseDefinition(declaration)
	if err != nil {
		return nil, err
	}
	entries, _, err := credentialdelivery.Classify(declaration, nil)
	if err != nil {
		return nil, err
	}
	return Project(doc, entries), nil
}

type finding struct {
	code    string
	harness string // "" is null
}

func authorityOf(entries []contract.CredentialEntry) contract.HarnessAuthority {
	sensitive := map[string]bool{}
	for _, kind := range sensitiveKinds {
		sensitive[kind] = true
	}
	kinds := map[string]bool{}
	count := 0
	for _, entry := range entries {
		if sensitive[entry.Kind] {
			count++
			kinds[entry.Kind] = true
		}
	}
	list := []string{}
	for kind := range kinds {
		list = append(list, kind)
	}
	sort.Strings(list)
	return contract.HarnessAuthority{SensitiveRequestCount: count, Kinds: list}
}

func object(value any) (map[string]any, bool) {
	m, ok := value.(map[string]any)
	return m, ok
}

// section reads customizations.aibox.harnesses by rule R9. invalid is true
// when the section exists (not null) but does not match the schema of
// workspace-customization@v1; the whole section is then ignored.
func section(doc map[string]any) (order []string, launch map[string]map[string]any, invalid bool) {
	customizations, _ := object(doc["customizations"])
	aibox, _ := object(customizations["aibox"])
	raw := aibox["harnesses"]
	if raw == nil {
		return nil, map[string]map[string]any{}, false
	}
	fail := func() ([]string, map[string]map[string]any, bool) { return nil, map[string]map[string]any{}, true }
	members, ok := object(raw)
	if !ok {
		return fail()
	}
	for key := range members {
		if key != "order" && key != "launch" {
			return fail()
		}
	}
	order = []string{}
	if rawOrder, present := members["order"]; present {
		list, ok := rawOrder.([]any)
		if !ok {
			return fail()
		}
		seen := map[string]bool{}
		for _, item := range list {
			text, ok := item.(string)
			if !ok || seen[text] {
				return fail()
			}
			seen[text] = true
			order = append(order, text)
		}
	}
	launch = map[string]map[string]any{}
	if rawLaunch, present := members["launch"]; present {
		table, ok := object(rawLaunch)
		if !ok {
			return fail()
		}
		for name, entry := range table {
			fields, ok := object(entry)
			if !ok {
				return fail()
			}
			for key, value := range fields {
				if _, isBool := value.(bool); key != "enabled" || !isBool {
					return fail()
				}
			}
			launch[name] = fields
		}
	}
	return order, launch, false
}

// selection reads the Feature keys of the merged definition (HS-010, HS-015).
// selected maps a harness id to its selected version (nil when the version
// option is not the pin).
func selection(doc map[string]any) map[string]*string {
	selected := map[string]*string{}
	features, _ := object(doc["features"])
	keys := make([]string, 0, len(features))
	for key := range features {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	for _, key := range keys {
		match := featureKey.FindStringSubmatch(key)
		if match == nil {
			continue
		}
		identity, ok := Lookup(match[1])
		if !ok || identity.HostOnly {
			continue
		}
		var version any
		switch options := features[key].(type) {
		case map[string]any:
			version = options["version"]
		case string:
			version = options
		}
		pin := identity.Pin
		if version == nil || version == pin {
			selected[identity.ID] = &pin
		} else {
			selected[identity.ID] = nil
		}
	}
	return selected
}

// Project returns the static projection (probed false) of a parsed definition
// and the credential-delivery entries of the same text.
func Project(doc map[string]any, delivery []contract.CredentialEntry) *contract.HarnessState {
	selected := selection(doc)
	var findings []finding
	order, launch, invalid := section(doc)
	if invalid {
		findings = append(findings, finding{code: "launch_config_invalid"})
	}
	var named []string
	namedSet := map[string]bool{}
	candidates := append([]string(nil), order...)
	rest := make([]string, 0, len(launch))
	for id := range launch {
		rest = append(rest, id)
	}
	sort.Strings(rest)
	candidates = append(candidates, rest...)
	for _, id := range candidates {
		switch {
		case !IDPattern.MatchString(id):
			findings = append(findings, finding{code: "harness_invalid_id"})
		case index(id) < 0:
			findings = append(findings, finding{code: "harness_not_in_catalog"})
		case !namedSet[id]:
			namedSet[id] = true
			named = append(named, id)
		}
	}
	inOrder := map[string]bool{}
	for _, id := range order {
		inOrder[id] = true
	}
	explicit := func(id string) *bool {
		if value, ok := launch[id]["enabled"].(bool); ok {
			return &value
		}
		return nil
	}
	requested := map[string]bool{}
	for _, id := range named {
		if flag := explicit(id); flag != nil {
			requested[id] = *flag
		} else {
			requested[id] = inOrder[id]
		}
	}
	panes := []string{}
	paneSet := map[string]bool{}
	for _, id := range order {
		if namedSet[id] && requested[id] && !isHostOnly(id) && !paneSet[id] {
			paneSet[id] = true
			panes = append(panes, id)
		}
	}
	for _, identity := range Catalog {
		if namedSet[identity.ID] && requested[identity.ID] && !identity.HostOnly && !paneSet[identity.ID] {
			paneSet[identity.ID] = true
			panes = append(panes, identity.ID)
		}
	}
	harnesses := []contract.HarnessEntry{}
	for _, identity := range Catalog {
		id := identity.ID
		_, isSelected := selected[id]
		if !isSelected && !namedSet[id] {
			continue
		}
		flag := explicit(id)
		request := requested[id]
		var status string
		switch {
		case identity.HostOnly:
			status = "host_only"
			findings = append(findings, finding{"host_only_no_pane", id})
		case isSelected && request:
			status = "launchable"
		case isSelected:
			status = "installed_not_launched"
			findings = append(findings, finding{"installed_not_launched", id})
		case request:
			status = "requested_not_installed"
			findings = append(findings, finding{"launch_requested_not_installed", id})
		default:
			status = "not_requested"
		}
		if inOrder[id] && flag != nil && !*flag {
			findings = append(findings, finding{"order_entry_disabled", id})
		}
		if version, ok := selected[id]; ok && version == nil {
			findings = append(findings, finding{"version_unsupported", id})
		}
		entry := contract.HarnessEntry{
			ID: id, Kind: "container", Status: status,
			Feature:   contract.HarnessFeature{Selected: isSelected},
			Launch:    contract.HarnessLaunch{Enabled: flag, Ordered: inOrder[id], Requested: request},
			StateDirs: append([]string{}, identity.StateDirs...),
		}
		if identity.HostOnly {
			entry.Kind = "host_only"
		} else {
			feature := identity.Feature
			entry.Feature.ID = &feature
		}
		if version, ok := selected[id]; ok {
			entry.Feature.SelectedVersion = version
		}
		for position, pane := range panes {
			if pane == id {
				number := position + 1
				entry.Launch.Position = &number
			}
		}
		harnesses = append(harnesses, entry)
	}
	user, path := homeOf(doc)
	mount := contract.HarnessHomeMount{Kind: "none"}
	if path != nil {
		for _, candidate := range mounts(doc) {
			if candidate.target == *path {
				switch candidate.kind {
				case "volume":
					mount.Kind = "named_volume"
				case "bind":
					mount.Kind = "bind"
				default:
					mount.Kind = "other"
				}
				mount.ReadOnly = candidate.readOnly
				break
			}
		}
		if mount.Kind == "none" && doc["dockerComposeFile"] != nil {
			mount.Kind = "not_inspected"
		}
	}
	persistent := (mount.Kind == "named_volume" || mount.Kind == "bind" || mount.Kind == "other") && !mount.ReadOnly
	if len(harnesses) > 0 {
		switch {
		case path == nil:
			findings = append(findings, finding{code: "home_user_unknown"})
		case mount.Kind == "none":
			findings = append(findings, finding{code: "home_not_persistent"})
		case mount.Kind == "not_inspected":
			findings = append(findings, finding{code: "home_not_inspected"})
		case mount.ReadOnly:
			findings = append(findings, finding{code: "home_read_only"})
		}
	}
	authority := authorityOf(delivery)
	if authority.SensitiveRequestCount > 0 {
		findings = append(findings, finding{code: "sensitive_request_present"})
	}
	return &contract.HarnessState{
		SchemaVersion: contract.HarnessStateSchemaVersion, Probed: false, Harnesses: harnesses, Panes: panes,
		Home:      contract.HarnessHome{User: user, Path: path, Mount: mount, Persistent: persistent},
		Authority: authority,
		Findings:  orderFindings(findings, findingOrder),
	}
}

func isHostOnly(id string) bool {
	identity, ok := Lookup(id)
	return ok && identity.HostOnly
}

// orderFindings sorts by the list order, then catalog order, and removes
// duplicates (findings.order).
func orderFindings(list []finding, order []string) []contract.HarnessFinding {
	position := func(code string) int {
		for index, name := range order {
			if name == code {
				return index
			}
		}
		return len(order)
	}
	sort.SliceStable(list, func(a, b int) bool {
		if position(list[a].code) != position(list[b].code) {
			return position(list[a].code) < position(list[b].code)
		}
		return index(list[a].harness) < index(list[b].harness)
	})
	out := []contract.HarnessFinding{}
	seen := map[finding]bool{}
	for _, item := range list {
		if seen[item] {
			continue
		}
		seen[item] = true
		entry := contract.HarnessFinding{Code: item.code, Severity: severities[item.code]}
		if item.harness != "" {
			id := item.harness
			entry.Harness = &id
		}
		out = append(out, entry)
	}
	return out
}

func homeOf(doc map[string]any) (*string, *string) {
	user := ""
	if text, ok := doc["remoteUser"].(string); ok && text != "" {
		user = text
	} else if text, ok := doc["containerUser"].(string); ok && text != "" {
		user = text
	}
	if user == "" || !userName.MatchString(user) {
		return nil, nil
	}
	path := "/home/" + user
	if user == "root" {
		path = "/root"
	}
	return &user, &path
}

type mountSpec struct {
	kind     string
	target   string
	readOnly bool
}

var readOnlyFlags = map[string]bool{"readonly": true, "ro": true, "readonly=true": true, "ro=true": true, "readonly=1": true, "ro=1": true}

func mounts(doc map[string]any) []mountSpec {
	var out []mountSpec
	list, _ := doc["mounts"].([]any)
	for _, item := range list {
		switch value := item.(type) {
		case string:
			var kind, target string
			readOnly := false
			for _, token := range strings.Split(value, ",") {
				if key, rest, found := strings.Cut(token, "="); found {
					switch key {
					case "src":
						key = "source"
					case "dst", "destination":
						key = "target"
					}
					switch key {
					case "type":
						kind = rest
					case "target":
						target = rest
					}
				}
				if readOnlyFlags[token] {
					readOnly = true
				}
			}
			trimmed := strings.TrimRight(target, "/")
			if trimmed == "" {
				trimmed = target
			}
			out = append(out, mountSpec{kind: kind, target: trimmed, readOnly: readOnly})
		case map[string]any:
			kind, _ := value["type"].(string)
			target, _ := value["target"].(string)
			if len(target) > 1 {
				target = strings.TrimRight(target, "/")
			}
			ro := value["readOnly"] == true || value["readonly"] == true
			out = append(out, mountSpec{kind: kind, target: target, readOnly: ro})
		}
	}
	return out
}

// ReadDefinition reads .devcontainer/devcontainer.json of a project directory.
// A missing file is reported as absent, not as an error; a link, a file that
// resolves outside the project, a directory or a file over MaxDefinitionBytes
// is an error.
func ReadDefinition(project string) (data []byte, exists bool, err error) {
	// The default project is "." (aibox-harness merge in the docs runs without --project); the containment check below
	// compares absolute paths, so the root is made absolute before the links are resolved.
	abs, err := filepath.Abs(project)
	if err != nil {
		return nil, false, err
	}
	root, err := filepath.EvalSymlinks(abs)
	if err != nil {
		return nil, false, err
	}
	path := filepath.Join(root, ".devcontainer", "devcontainer.json")
	info, err := os.Lstat(path)
	if errors.Is(err, fs.ErrNotExist) {
		return nil, false, nil
	}
	if err != nil {
		return nil, false, err
	}
	resolved, err := filepath.EvalSymlinks(path)
	if err != nil || info.Mode()&os.ModeSymlink != 0 || !info.Mode().IsRegular() ||
		!strings.HasPrefix(resolved, strings.TrimRight(root, "/")+"/") {
		return nil, true, errors.New("the definition is not a regular file of the project")
	}
	if info.Size() > MaxDefinitionBytes {
		return nil, true, ErrTooLarge
	}
	file, err := os.Open(path)
	if err != nil {
		return nil, true, err
	}
	defer file.Close()
	data, err = io.ReadAll(io.LimitReader(file, MaxDefinitionBytes+1))
	if err == nil && len(data) > MaxDefinitionBytes {
		err = ErrTooLarge
	}
	return data, true, err
}
