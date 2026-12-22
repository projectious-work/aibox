package knowledge

import (
	"encoding/json"
	"fmt"
	"os"
	"path"
	"path/filepath"
	"sort"
	"strings"
)

// Files that the guide lint reads under the root of the checkout.
const (
	lintContractFile = "docs/specs/operator-interface/v4/interfaces.json"
	lintProfileFile  = "docs-site/guide-lint.json"
)

type lintProfile struct {
	grammar map[string][]string
	stale   string
	uris    map[string]bool
}

func loadLintProfile(opts Options) (*lintProfile, error) {
	raw, err := os.ReadFile(filepath.Join(opts.Root, filepath.FromSlash(lintContractFile)))
	if err != nil {
		return nil, err
	}
	grammar, err := GrammarFromContract(raw)
	if err != nil {
		return nil, err
	}
	raw, err = os.ReadFile(filepath.Join(opts.Root, filepath.FromSlash(lintProfileFile)))
	if err != nil {
		return nil, err
	}
	var profile struct {
		Stale struct {
			TextPattern string `json:"textPattern"`
		} `json:"stale"`
	}
	if err := json.Unmarshal(raw, &profile); err != nil || profile.Stale.TextPattern == "" {
		return nil, fmt.Errorf("%s has no stale.textPattern", lintProfileFile)
	}
	uris := map[string]bool{"aibox://product/v1": true, "aibox://guides/v1/index": true, "aibox://templates/v1/index": true}
	for _, g := range opts.Manifest.Guides {
		uris["aibox://guides/v1/"+g.ID] = true
	}
	for _, t := range opts.Manifest.Templates {
		uris["aibox://templates/v1/"+t.ID] = true
	}
	for _, s := range opts.Manifest.Schemas {
		uris["aibox://schemas/v1/"+s.ID] = true
	}
	return &lintProfile{grammar: grammar, stale: profile.Stale.TextPattern, uris: uris}, nil
}

func (p *lintProfile) contextFor(opts Options, g GuideSource) LintContext {
	dir := path.Dir(g.Source)
	return LintContext{ID: g.ID, Grammar: p.grammar, URIs: p.uris, StalePattern: p.stale, LinkOK: func(target string) bool {
		rel := path.Clean(path.Join(dir, target))
		if !safeRelative(rel) {
			return false
		}
		full := filepath.Join(opts.Root, filepath.FromSlash(rel))
		if info, err := os.Stat(full); err == nil {
			if !info.IsDir() {
				return true
			}
			_, err := os.Stat(filepath.Join(full, "_index.md"))
			return err == nil
		}
		return false
	}}
}

// GrammarFromContract derives the command grammar of the guide lint from the cli of operator-interface: the
// common flags and --help and --version under "*", and for each command its flags and selectors.
func GrammarFromContract(raw []byte) (map[string][]string, error) {
	var oi struct {
		CLI struct {
			CommonFlags []struct {
				Flag string `json:"flag"`
			} `json:"commonFlags"`
			SelectorFlags []struct {
				Flag string `json:"flag"`
			} `json:"selectorFlags"`
			Commands []struct {
				Name      string    `json:"name"`
				Flags     []string  `json:"flags"`
				Selectors *[]string `json:"selectors"`
			} `json:"commands"`
		} `json:"cli"`
	}
	if err := json.Unmarshal(raw, &oi); err != nil {
		return nil, err
	}
	out := map[string][]string{}
	common := []string{"--help", "--version"}
	for _, f := range oi.CLI.CommonFlags {
		common = append(common, f.Flag)
	}
	sort.Strings(common)
	out["*"] = common
	for _, c := range oi.CLI.Commands {
		set := map[string]bool{}
		// guidance@v2 lint.grammar: a command without a `selectors` member, other than version, help and mcp serve,
		// takes the selectorFlags of the cli except --context.
		sel := []string{}
		switch {
		case c.Selectors != nil:
			sel = *c.Selectors
		case c.Name != "version" && c.Name != "help" && c.Name != "mcp serve":
			for _, f := range oi.CLI.SelectorFlags {
				if f.Flag != "--context" {
					sel = append(sel, f.Flag)
				}
			}
		}
		for _, f := range append(append([]string{}, c.Flags...), sel...) {
			if strings.HasPrefix(f, "--") {
				set[strings.Fields(f)[0]] = true
			}
		}
		flags := []string{}
		for f := range set {
			flags = append(flags, f)
		}
		sort.Strings(flags)
		out[c.Name] = flags
	}
	return out, nil
}
