// Package render produces the managed tmux generation of
// terminal-workspace@v3: tmux.conf, keymap.json, the four session plans, the
// manifest and the generation ID, and the reload steps that bring a running
// server to the new generation. It is deterministic and has no side effect:
// staging, the pointer, the lock, the record and the reload belong to the
// refresh use case (package refresh), the helpers print what this package
// computes.
package render

import (
	"errors"

	"github.com/projectious-work/aibox/internal/terminal/plan"
)

// ErrNotImplemented marks the skeleton bodies.
var ErrNotImplemented = errors.New("render: not implemented")

// ValidationError is a refusal of the intent before any change (TW-002,
// TW-111, TW-162): Path is the offending settings path, for example
// "workspace.tmux.title.format". The refresh use case maps it to
// invalid_input with the message.
type ValidationError struct {
	Path    string
	Message string
}

func (e *ValidationError) Error() string { return e.Path + ": " + e.Message }

// Config is the validated workspace.tmux section with every default applied
// (interfaces.json fields.defaults). Build it with ParseConfig.
type Config struct {
	// Raw is the validated section as given (the "tmux" member of
	// customizations.aibox.workspace), carried for the intent digest.
	Raw map[string]any
	// the typed members are read through the methods below.
	c             config
	layoutDefault string
}

// ParseConfig validates the workspace member of the definition
// (customizations.aibox.workspace, may be nil) and applies the defaults. In
// the project layer workspace.tmux.layout is read before workspace.layout
// (Q16): see Config.Layout.
func ParseConfig(workspace map[string]any) (Config, error) {
	return parseConfig(workspace)
}

// Intent is the validated, complete input of one generation.
type Intent struct {
	Config Config
	// Project is the project name (the base name of the project root); it is
	// stored in @aibox_title_project.
	Project string
	// Session is the sanitized session name of the plans.
	Session string
	// Layout is the default layout of the generation (TW-032): the
	// invocation-only override, else the settings layers, else Config.Layout.
	Layout string
	// FeatureVersion names the shipped plugin directory
	// /usr/local/share/aibox/<FeatureVersion>/terminal/ (TW-008).
	FeatureVersion string
	// Plans holds the four plans by layout name.
	Plans map[string]plan.Plan
	// Parts are the files of the theme part and the preview part (TW-280, TW-290), relative to the generation
	// directory; ThemePart is true where the theme part is rendered (its keymap row, its palette include).
	Parts     []PartFile
	ThemePart bool
}

// PartFile is one file of a part of the generation.
type PartFile struct {
	Path string
	Data []byte
}

// IntentOptions are the inputs of NewIntent that do not come from the
// definition.
type IntentOptions struct {
	// ProjectRoot is the canonical absolute project root.
	ProjectRoot string
	// Layout is the layout of the settings layers or of the invocation-only
	// override (empty: use workspace.tmux.layout, else workspace.layout, else
	// dev). The caller resolves the layers of settings-and-logging@v1 for
	// workspace.layout (TW-032) and passes the winner here.
	Layout string
	// FeatureVersion is the version of the marker feature.json.
	FeatureVersion string
	// Parts and ThemePart as in Intent.
	Parts     []PartFile
	ThemePart bool
}

// NewIntent validates the definition (a parsed devcontainer.json) and builds
// the intent of its generation. It returns a *ValidationError for any invalid
// workspace.tmux member (TW-002, TW-111, TW-162, TW-092).
func NewIntent(definition map[string]any, options IntentOptions) (Intent, error) {
	return newIntent(definition, options)
}

// Digest is the validated intent digest "sha256:<hex>": the SHA-256 of the
// canonical JSON (sorted keys) of everything that determines the bytes of the
// generation (TW-012).
func (i Intent) Digest() string { return i.digest() }

// File is one file of a generation, path relative to the generation
// directory, for example "tmux/tmux.conf".
type File struct {
	Path string
	// Mode is "0644" or "0755" (manifest.json is not a File).
	Mode string
	Data []byte
	// SourceSHA256 is the hex SHA-256 of the intent that the file derives from.
	SourceSHA256 string
	// OutputSHA256 is the hex SHA-256 of Data.
	OutputSHA256 string
}

// Generation is the complete content of one generation directory.
type Generation struct {
	// ID is the 12 hex characters of TW-012.
	ID string
	// InputDigest is Intent.Digest().
	InputDigest string
	// Files are tmux/tmux.conf, tmux/keymap.json and tmux/plan.<layout>.json
	// in files.generation order; Manifest is manifest.json (not in Files).
	Files    []File
	Manifest []byte
	// Layout is the default layout (also stored as @aibox_layout in tmux.conf).
	Layout string
}

// Generate renders the generation of an intent (TW-010 to TW-012, TW-018).
func Generate(intent Intent) (Generation, error) { return generate(intent) }

// VerifyManifest checks manifest bytes against the schema constraints and the
// files read through read (path relative to the generation directory): every
// listed file present with its recorded hash, owner aibox, no traversal
// (TW-013, TW-017). It returns the listed paths.
func VerifyManifest(manifest []byte, read func(path string) ([]byte, error)) ([]string, error) {
	return verifyManifest(manifest, read)
}

// KeyBinding is one row of keymap.json (schemas/keymap.schema.json).
type KeyBinding struct {
	Table   string `json:"table"`
	Key     string `json:"key"`
	Command string `json:"command"`
	Note    string `json:"note"`
	Source  string `json:"source"`
}

// Keymap returns the aibox-written bindings of the intent in written order
// (TW-070, TW-073). It equals fixtures/keymap/default.json and variants.json.
func Keymap(config Config, session string) []KeyBinding { return keymap(config, session) }

// KeymapWithTheme is Keymap plus the row of the theme chooser (TW-282) where the theme part is rendered and the
// chooser is enabled; it refuses a key that collides with another binding of the table prefix.
func KeymapWithTheme(config Config, session string) ([]KeyBinding, error) {
	return keymapWithTheme(config, session)
}

// KeysText is the text of `aibox-tmux keys --format text` and of the `?`
// popup (TW-072, TW-074): every binding of keymap, the prefix named by its
// configured value, with its note.
func KeysText(keymap []KeyBinding, prefix string) string { return keysText(keymap, prefix, false) }

// KeysTextFor is KeysText for a generation that holds the theme part or not (TW-074): the sentence that the chooser
// needs the Feature workspace/theme is printed only where the theme part is absent.
func KeysTextFor(keymap []KeyBinding, prefix string, themePart bool) string {
	return keysText(keymap, prefix, themePart)
}

// TitleExpression is the set-titles-string for a title format (TW-161): equal
// to fixtures/title/cases.json expression. The format must have validated.
func TitleExpression(format, directoryStyle string, maxLength int) string {
	return titleExpression(format, directoryStyle, maxLength)
}

// TitlePreview is the title that tmux shows for the placeholder values
// (aibox-tmux title --preview), equal to fixtures/title/cases.json expected.
func TitlePreview(format, directoryStyle string, maxLength int, values map[string]string) string {
	return titlePreview(format, directoryStyle, maxLength, values)
}

// ValidateTitleFormat checks a title.format (TW-162).
func ValidateTitleFormat(format string) error { return validateTitleFormat(format) }

// StatusLayout is the resolved segment lists of the four lines (TW-110).
type StatusLayout struct {
	Line1Left  []string `json:"line1-left"`
	Line1Right []string `json:"line1-right"`
	Line2Left  []string `json:"line2-left"`
	Line2Right []string `json:"line2-right"`
}

// ResolveStatusLayout resolves the lists of a validated config.
func ResolveStatusLayout(config Config) StatusLayout {
	return resolveStatusLayout(config)
}

// Option is one tmux option setting of the managed tmux.conf.
type Option struct{ Name, Value string }

// ReloadSteps are the tmux commands (one per element, tmux command syntax)
// that refresh and `aibox-tmux reload` send to the running server after the
// candidate validated and before the new generation is loaded (TW-201). The
// last element is `source-file <newConf>`. prevKeymapJSON is the previous
// generation's tmux/keymap.json and prevConf its tmux/tmux.conf; either may
// be empty (nothing to reset); prevPalette is its tmux/palette.conf (version 2: the options and environment variables
// that it set are reset too). defaultBindings is the embedded tmux 3.5a
// default binding list (fixtures/render/tmux-default-bindings.json).
func ReloadSteps(prevKeymapJSON, prevConf, prevPalette []byte, newConf string) ([]string, error) {
	return reloadSteps(prevKeymapJSON, prevConf, prevPalette, newConf)
}

// OptionNames returns the sorted names of the options that a managed
// tmux.conf sets with set-option (hooks excluded as options; pane-died[90]
// is listed).
func OptionNames(conf []byte) []string { return optionNames(conf) }

// Prefix is workspace.tmux.prefix (default C-g, Q6).
func (c Config) Prefix() string { return c.c.str("C-g", "prefix") }

// Layout is workspace.tmux.layout, else workspace.layout, else dev (Q16, the
// project layer only; the settings layers are resolved by the caller).
func (c Config) Layout() string {
	if l := c.c.str("", "layout"); l != "" {
		return l
	}
	if c.layoutDefault != "" {
		return c.layoutDefault
	}
	return "dev"
}

// SessionName is workspace.tmux.session_name ("" when absent).
func (c Config) SessionName() string { return c.c.str("", "session_name") }

// TitleEnabled is workspace.tmux.title.enabled.
func (c Config) TitleEnabled() bool { return c.c.boolean(true, "title", "enabled") }

// TitleFormat is workspace.tmux.title.format.
func (c Config) TitleFormat() string {
	return c.c.str("{state_symbol}{repository}{agent_suffix}", "title", "format")
}

// StatusMode is workspace.tmux.status.mode.
func (c Config) StatusMode() string { return c.c.str("extended", "status", "mode") }

// LayoutSwitchEnabled is workspace.tmux.layout_switch.enabled.
func (c Config) LayoutSwitchEnabled() bool { return c.c.boolean(true, "layout_switch", "enabled") }

// ReloadStepTolerates reports whether the failure of a reset step of
// ReloadSteps (the tmux stderr text) is no error; see reload.go.
func ReloadStepTolerates(step, stderr string) bool { return reloadStepTolerates(step, stderr) }
