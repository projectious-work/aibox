package render

// Skeleton bodies, replaced file by file by the implementation.
type config struct {
	prefix, layout, sessionName, statusMode string
	title                                   struct {
		enabled bool
		format  string
	}
}

func parseConfig(map[string]any) (Config, error)              { return Config{}, ErrNotImplemented }
func newIntent(map[string]any, IntentOptions) (Intent, error) { return Intent{}, ErrNotImplemented }
func (i Intent) digest() string                               { return "" }
func generate(Intent) (Generation, error)                     { return Generation{}, ErrNotImplemented }
func verifyManifest([]byte, func(string) ([]byte, error)) ([]string, error) {
	return nil, ErrNotImplemented
}
func keymap(Config, string) []KeyBinding                         { return nil }
func keysText([]KeyBinding, string) string                       { return "" }
func titleExpression(string, string, int) string                 { return "" }
func titlePreview(string, string, int, map[string]string) string { return "" }
func validateTitleFormat(string) error                           { return ErrNotImplemented }
func resolveStatusLayout(Config, bool) StatusLayout              { return StatusLayout{} }
func reloadSteps([]byte, []byte, string) ([]string, error)       { return nil, ErrNotImplemented }
func optionNames([]byte) []string                                { return nil }
