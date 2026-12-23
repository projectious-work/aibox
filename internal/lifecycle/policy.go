package lifecycle

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"reflect"
	"regexp"
	"strconv"
	"strings"
	"syscall"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
)

// PolicySchemaVersion is the const of operator-policy.schema.json.
const PolicySchemaVersion = "aibox.operator-policy/v1"

const maxPolicyBytes = 1024 * 1024

var (
	identifierPattern  = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$`)
	fingerprintPattern = regexp.MustCompile(`^sha256:[0-9a-f]{64}$`)
	homeVolumePattern  = regexp.MustCompile(`^aibox-home-[0-9a-v]{52}$`)
)

// RuntimeContext is one entry of the policy's runtimeContexts.
type RuntimeContext struct {
	Name                string `json:"name"`
	Kind                string `json:"kind"`
	EndpointFingerprint string `json:"endpointFingerprint"`
}

// Executables is the policy's executables; only the operator names programs.
type Executables struct {
	Devcontainer string `json:"devcontainer"`
	Runtime      string `json:"runtime"`
	Compose      string `json:"compose,omitempty"`
}

// Grant is one digest-bound, expiring grant of the policy.
type Grant struct {
	ID             string `json:"id"`
	Requester      string `json:"requester"`
	ProjectRoot    string `json:"projectRoot"`
	ConfigPath     string `json:"configPath"`
	Operation      string `json:"operation"`
	InputDigest    string `json:"inputDigest"`
	RuntimeContext string `json:"runtimeContext"`
	ResourceID     string `json:"resourceId,omitempty"`
	ExpiresAt      string `json:"expiresAt"`
	// AllowHostHooks approves the host hook of a start over MCP (LC-075).
	AllowHostHooks *bool  `json:"allowHostHooks,omitempty"`
	AllowPurgeHome *bool  `json:"allowPurgeHome,omitempty"`
	HomeVolume     string `json:"homeVolume,omitempty"`
}

// PolicyDocument is operator-policy.schema.json of this version.
type PolicyDocument struct {
	SchemaVersion   string           `json:"schemaVersion"`
	Principal       string           `json:"principal"`
	AllowedRoots    []string         `json:"allowedRoots"`
	Executables     Executables      `json:"executables"`
	RuntimeContexts []RuntimeContext `json:"runtimeContexts"`
	Operations      []string         `json:"operations"`
	Grants          []Grant          `json:"grants"`
}

// Policy is a policy file loaded once, at the start of the command or of
// `mcp serve` (LC-080). It is immutable: a later change of the file is not
// seen until a restart.
type Policy struct {
	PolicyDocument
	// Path is the absolute path of the file.
	Path string
	// Digest is sha256: and the hex SHA-256 of the file bytes.
	Digest string
	// binding is InputBinding of a loaded file, from the text as parsed.
	binding string
}

var lifecycleOperations = []string{"build_environment", "start_environment", "stop_environment", "remove_environment",
	"rebuild_environment", "inspect_environment", "check_environment", "read_logs", "inspect_operation",
	"migrate_preview", "migrate_apply", "migrate_rollback"}

var grantOperations = []string{"build_environment", "start_environment", "stop_environment", "remove_environment",
	"rebuild_environment", "inspect_environment", "check_environment", "inspect_workspace", "check_workspace",
	"refresh_workspace", "read_logs", "inspect_operation", "migrate_preview", "migrate_apply", "migrate_rollback"}

// DefaultPolicyPath is policy.defaultPath: ${XDG_CONFIG_HOME:-$HOME/.config}
// /aibox/operator-policy.json, XDG_CONFIG_HOME only where it is absolute.
func DefaultPolicyPath(environ []string) string {
	value := func(name string) string {
		for _, entry := range environ {
			if key, v, ok := strings.Cut(entry, "="); ok && key == name {
				return v
			}
		}
		return ""
	}
	config := value("XDG_CONFIG_HOME")
	if !filepath.IsAbs(config) {
		home := value("HOME")
		if !filepath.IsAbs(home) {
			return ""
		}
		config = filepath.Join(home, ".config")
	}
	return filepath.Join(filepath.Clean(config), "aibox", "operator-policy.json")
}

// EffectiveUserName is the login name of the effective user. The binary is
// static and imports no os/user (CFG-024), so the name is the first entry of
// /etc/passwd for the effective user ID; "" where there is none.
func EffectiveUserName() string {
	return userNameFromPasswd("/etc/passwd", os.Geteuid())
}

// userNameFromPasswd returns the name of the first entry of a passwd file with
// the given numeric user ID.
func userNameFromPasswd(path string, uid int) string {
	data, err := os.ReadFile(path)
	if err != nil {
		return ""
	}
	want := strconv.Itoa(uid)
	for _, line := range strings.Split(string(data), "\n") {
		fields := strings.Split(line, ":")
		if len(fields) >= 3 && fields[2] == want && fields[0] != "" && !strings.HasPrefix(fields[0], "#") {
			return fields[0]
		}
	}
	return ""
}

// PolicyError is a policy that LC-080 refuses; Reason is one of the closed set
// path, unreadable, not_regular, changed, owner, writable, parent, too_large,
// schema, principal. The set is the product's reading of LC-080, which names no
// tokens (dev note R-OI-policy-reason).
type PolicyError struct{ Reason, Message string }

func (e *PolicyError) Error() string { return e.Message }

func policyError(reason, message string) error { return &PolicyError{Reason: reason, Message: message} }

// PolicyReason names the LC-080 reason of an error of LoadPolicy.
func PolicyReason(err error) string {
	var pe *PolicyError
	if errors.As(err, &pe) {
		return pe.Reason
	}
	return "schema"
}

// LoadPolicy reads and checks a policy file (policy.checks). Every defect is
// an error; the caller maps it to not_authorized (LC-080). The location of
// the file relative to a project root is checked per request, by
// CheckOutsideProject.
func LoadPolicy(path, principal string) (*Policy, error) {
	if !filepath.IsAbs(path) || filepath.Clean(path) != path {
		return nil, policyError("path", "the policy path must be absolute and clean")
	}
	info, err := os.Lstat(path)
	if err != nil {
		return nil, policyError("unreadable", "the policy file cannot be read")
	}
	if !info.Mode().IsRegular() {
		return nil, policyError("not_regular", "the policy is not a regular file")
	}
	file, err := os.Open(path)
	if err != nil {
		return nil, policyError("unreadable", "the policy file cannot be read")
	}
	defer file.Close()
	opened, err := file.Stat()
	if err != nil || !os.SameFile(info, opened) {
		return nil, policyError("changed", "the policy file changed while it was opened")
	}
	stat, ok := opened.Sys().(*syscall.Stat_t)
	if !ok || stat.Uid != uint32(os.Geteuid()) {
		return nil, policyError("owner", "the policy file is not owned by the effective user")
	}
	if opened.Mode().Perm()&0o022 != 0 {
		return nil, policyError("writable", "the policy file is writable by group or others")
	}
	// The walk starts at the resolved directory, so a symbolic link in a parent
	// cannot hide a writable real ancestor.
	start, err := filepath.EvalSymlinks(filepath.Dir(path))
	if err != nil {
		return nil, policyError("parent", "a parent directory of the policy cannot be read")
	}
	for directory := start; ; directory = filepath.Dir(directory) {
		dirInfo, err := os.Stat(directory)
		if err != nil {
			return nil, policyError("parent", "a parent directory of the policy cannot be read")
		}
		dirStat, ok := dirInfo.Sys().(*syscall.Stat_t)
		if !ok {
			return nil, policyError("parent", "a parent directory of the policy cannot be read")
		}
		if dirInfo.Mode().Perm()&0o022 != 0 && !(dirInfo.Mode()&os.ModeSticky != 0 && dirStat.Uid == 0) {
			return nil, policyError("parent", "a parent directory of the policy is writable by group or others")
		}
		if directory == filepath.Dir(directory) {
			break
		}
	}
	data, err := io.ReadAll(io.LimitReader(file, maxPolicyBytes+1))
	if err != nil || len(data) > maxPolicyBytes {
		return nil, policyError("too_large", "the policy file is too large")
	}
	policy := &Policy{Path: path}
	parsed, err := parsePolicyValue(data)
	if err != nil {
		return nil, err
	}
	if !exactNames(parsed, reflect.TypeOf(PolicyDocument{})) {
		return nil, policyError("schema", "the policy does not match its schema")
	}
	if object, ok := parsed.(map[string]any); ok {
		delete(object, "grants")
		if canonical, err := jcs(object); err == nil {
			sum := sha256.Sum256(canonical)
			policy.binding = "sha256:" + hex.EncodeToString(sum[:])
		}
	}
	decoder := json.NewDecoder(bytes.NewReader(data))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&policy.PolicyDocument); err != nil {
		return nil, policyError("schema", "the policy does not match its schema")
	}
	var extra any
	if err := decoder.Decode(&extra); !errors.Is(err, io.EOF) {
		return nil, policyError("schema", "the policy does not match its schema")
	}
	if err := policy.validate(); err != nil {
		return nil, err
	}
	if principal == "" || policy.Principal != principal {
		return nil, policyError("principal", "the policy principal is not the effective user")
	}
	sum := sha256.Sum256(data)
	policy.Digest = "sha256:" + hex.EncodeToString(sum[:])
	return policy, nil
}

// InputBinding is the policy digest that enters inputDigest (LC-070 of
// environment-lifecycle@v2): the SHA-256 of the RFC 8785 (JCS)
// serialization of the policy document as parsed, without its grants member.
// A grant names inputDigest, and a grant is part of the policy file, so the
// whole-file digest could never be named by a grant. The record keeps the
// whole-file digest as policyDigest (LC-086).
func (p *Policy) InputBinding() string {
	if p.binding != "" {
		return p.binding
	}
	data, err := json.Marshal(p.PolicyDocument)
	if err != nil {
		return p.Digest
	}
	value, err := parsePolicyValue(data)
	object, ok := value.(map[string]any)
	if err != nil || !ok {
		return p.Digest
	}
	delete(object, "grants")
	canonical, err := jcs(object)
	if err != nil {
		return p.Digest
	}
	sum := sha256.Sum256(canonical)
	return "sha256:" + hex.EncodeToString(sum[:])
}

// validate checks operator-policy.schema.json (version 1 of this spec) by
// hand: the file is small and closed, and the member rules are fixed.
func (p *Policy) validate() error {
	bad := policyError("schema", "the policy does not match its schema")
	if p.SchemaVersion != PolicySchemaVersion || !identifierPattern.MatchString(p.Principal) {
		return bad
	}
	if p.AllowedRoots == nil || p.Operations == nil || p.RuntimeContexts == nil || p.Grants == nil ||
		len(p.AllowedRoots) > 128 || len(p.RuntimeContexts) > 32 || len(p.Operations) > 32 || len(p.Grants) > 256 {
		return bad
	}
	for _, root := range p.AllowedRoots {
		if !filepath.IsAbs(root) || len(root) > 4096 {
			return bad
		}
	}
	for _, executable := range []string{p.Executables.Devcontainer, p.Executables.Runtime} {
		if !filepath.IsAbs(executable) || len(executable) > 4096 {
			return bad
		}
	}
	if p.Executables.Compose != "" && (!filepath.IsAbs(p.Executables.Compose) || len(p.Executables.Compose) > 4096) {
		return bad
	}
	for _, context := range p.RuntimeContexts {
		if !identifierPattern.MatchString(context.Name) || (context.Kind != "docker" && context.Kind != "podman") ||
			!fingerprintPattern.MatchString(context.EndpointFingerprint) {
			return bad
		}
	}
	seen := map[string]bool{}
	for _, operation := range p.Operations {
		if !contains(lifecycleOperations, operation) || seen[operation] {
			return bad
		}
		seen[operation] = true
	}
	for _, grant := range p.Grants {
		if !identifierPattern.MatchString(grant.ID) || !identifierPattern.MatchString(grant.Requester) ||
			!filepath.IsAbs(grant.ProjectRoot) || !filepath.IsAbs(grant.ConfigPath) ||
			!contains(grantOperations, grant.Operation) || !fingerprintPattern.MatchString(grant.InputDigest) ||
			!identifierPattern.MatchString(grant.RuntimeContext) {
			return bad
		}
		if _, err := time.Parse(time.RFC3339, grant.ExpiresAt); err != nil {
			return bad
		}
		if grant.ResourceID != "" && !identifierPattern.MatchString(grant.ResourceID) {
			return bad
		}
		if (grant.AllowPurgeHome != nil) != (grant.HomeVolume != "") {
			return bad
		}
		if grant.HomeVolume != "" && !homeVolumePattern.MatchString(grant.HomeVolume) {
			return bad
		}
		if grant.AllowPurgeHome != nil && *grant.AllowPurgeHome && (grant.ResourceID == "" || grant.Operation != "remove_environment") {
			return bad
		}
	}
	return nil
}

func contains(list []string, value string) bool {
	for _, item := range list {
		if item == value {
			return true
		}
	}
	return false
}

// Allows reports whether the policy's operations list names the operation.
func (p *Policy) Allows(operation contract.Operation) bool {
	return contains(p.Operations, string(operation))
}

// Context returns the named runtime context.
func (p *Policy) Context(name string) (RuntimeContext, bool) {
	for _, context := range p.RuntimeContexts {
		if context.Name == name {
			return context, true
		}
	}
	return RuntimeContext{}, false
}

// SelectContext applies LC-007: the named context, or the only one.
func (p *Policy) SelectContext(name string) (RuntimeContext, error) {
	if name == "" {
		if len(p.RuntimeContexts) != 1 {
			return RuntimeContext{}, refuse(CodeInvalidInput, "the policy names several runtime contexts; choose one with --runtime-context")
		}
		return p.RuntimeContexts[0], nil
	}
	context, ok := p.Context(name)
	if !ok {
		return RuntimeContext{}, refuse(CodeNotAuthorized, "the runtime context is not named by the operator policy")
	}
	return context, nil
}

// RootAllowed reports whether root, with symbolic links resolved, lies under
// an allowedRoots entry (LC-081).
func (p *Policy) RootAllowed(root string) bool {
	for _, allowed := range p.AllowedRoots {
		resolved, err := filepath.EvalSymlinks(allowed)
		if err != nil {
			continue
		}
		relative, err := filepath.Rel(filepath.Clean(resolved), root)
		if err == nil && relative != ".." && !strings.HasPrefix(relative, ".."+string(filepath.Separator)) {
			return true
		}
	}
	return false
}

// CheckOutsideProject refuses a policy that lies inside the canonical project
// root (LC-080), after symbolic links are resolved.
func (p *Policy) CheckOutsideProject(root string) error {
	resolved, err := filepath.EvalSymlinks(p.Path)
	if err != nil {
		return errors.New("the policy file cannot be resolved")
	}
	relative, err := filepath.Rel(root, resolved)
	if err == nil && relative != ".." && !strings.HasPrefix(relative, ".."+string(filepath.Separator)) {
		return errors.New("the policy file lies inside the project")
	}
	return nil
}

// GrantQuery is what a grant must match (LC-084, LC-317).
type GrantQuery struct {
	// HostHook asks for a grant with allowHostHooks (LC-075).
	HostHook       bool
	Requester      string
	ProjectRoot    string
	ConfigPath     string
	Operation      contract.Operation
	RuntimeContext string
	InputDigest    string
	ResourceID     string
	PurgeHome      bool
	HomeVolume     string
	Now            time.Time
}

// MatchGrant returns the first grant that matches every member, or, where
// none does, whether some grant matched everything except its expiry.
func (p *Policy) MatchGrant(q GrantQuery) (grant *Grant, expiredOnly bool) {
	for index := range p.Grants {
		g := &p.Grants[index]
		purgeGrant := g.AllowPurgeHome != nil && *g.AllowPurgeHome
		if purgeGrant != q.PurgeHome {
			continue
		}
		if q.PurgeHome && (g.HomeVolume != q.HomeVolume) {
			continue
		}
		if g.Requester != q.Requester || g.ProjectRoot != q.ProjectRoot || g.ConfigPath != q.ConfigPath ||
			g.Operation != string(q.Operation) || g.RuntimeContext != q.RuntimeContext || g.InputDigest != q.InputDigest {
			continue
		}
		if q.HostHook && (g.AllowHostHooks == nil || !*g.AllowHostHooks) {
			continue
		}
		if g.ResourceID != "" && g.ResourceID != q.ResourceID {
			continue
		}
		if g.ResourceID == "" && q.ResourceID != "" {
			continue
		}
		expires, err := time.Parse(time.RFC3339, g.ExpiresAt)
		if err != nil {
			continue
		}
		if !expires.After(q.Now) {
			expiredOnly = true
			continue
		}
		return g, false
	}
	return nil, expiredOnly
}

// MatchDigestGrant is the grant of an operation whose request has neither a configuration path nor a runtime context
// (migrate_apply and migrate_rollback, v0-migration@v1 MG-081, MG-112): requester, root, operation, input digest and expiry
// must match. A grant that names a resource or a purge is a grant for another kind of request.
func (p *Policy) MatchDigestGrant(q GrantQuery) *Grant {
	for index := range p.Grants {
		g := &p.Grants[index]
		if g.Requester != q.Requester || g.ProjectRoot != q.ProjectRoot || g.Operation != string(q.Operation) ||
			g.InputDigest != q.InputDigest || g.ResourceID != "" || g.AllowPurgeHome != nil && *g.AllowPurgeHome {
			continue
		}
		if expires, err := time.Parse(time.RFC3339, g.ExpiresAt); err == nil && expires.After(q.Now) {
			return g
		}
	}
	return nil
}

func policyFailure(err error) *refusal {
	return refuse(CodeNotAuthorized, fmt.Sprintf("the operator policy cannot be used: %s", err.Error()))
}
