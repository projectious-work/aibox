package lifecycle

import (
	"bytes"
	"fmt"
	"path/filepath"
	"regexp"
	"slices"
	"sort"
	"strings"
	"unicode/utf8"
)

// The Dev Container CLI reads what `compose config` prints and ends a line at
// LF and CR alone. Compose writes a value of several lines as a block, and one
// that ends in U+2028 or U+2029 gets no line feed, so that the next line of the
// output becomes part of the value for the CLI: aibox and the CLI would see two
// definitions. No key and no value of the resolved definition may therefore
// hold a character that either side can take for the end of a line.

// lineCharacter is the first character of text that LC-389 refuses in a
// Compose definition: a control character other than TAB and LF, DEL, U+2028,
// U+2029 or U+FEFF.
func lineCharacter(text string) (rune, bool) {
	for _, r := range text {
		if r != '\t' && r != '\n' && (r < 0x20 || r >= 0x7f && r <= 0x9f || r == 0x2028 || r == 0x2029 || r == 0xfeff) {
			return r, true
		}
	}
	return 0, false
}

// treeCharacter looks at every key and value of a decoded file.
func treeCharacter(n *cnode) (rune, bool) {
	if n == nil {
		return 0, false
	}
	for _, text := range append([]string{n.text}, n.keys...) {
		if r, found := lineCharacter(text); found {
			return r, true
		}
	}
	for _, child := range slices.Concat(n.vals, n.items) {
		if r, found := treeCharacter(child); found {
			return r, true
		}
	}
	return 0, false
}

// envEscape are the escapes of an .env file in double quotes that Compose
// turns into such a character; `\0` begins an octal byte, of which three make
// U+2028.
var envEscape = regexp.MustCompile(`\\[abfrv0]`)

// envFileCharacter is why the bytes of an .env or env_file file are refused,
// or "". A line may end in CR and LF, and the file may begin with a byte order
// mark; Compose removes both.
func envFileCharacter(data []byte) string {
	data = bytes.TrimPrefix(data, []byte("\ufeff"))
	if !utf8.Valid(data) {
		return "bytes that are not UTF-8"
	}
	text := strings.ReplaceAll(string(data), "\r\n", "\n")
	if r, found := lineCharacter(text); found {
		return fmt.Sprintf("U+%04X", r)
	}
	if strings.Contains(text, `"`) {
		if escape := envEscape.FindString(text); escape != "" {
			return "the escape " + escape + " in a file with a double quote"
		}
	}
	return ""
}

// characters applies the rule to the definition as Compose resolves it: the
// files and their paths, the .env and env_file files and the variables that
// are passed on. label_file and a !!binary value are refused elsewhere.
func (l *composeLoader) characters(c *Compose, dir string) {
	refused := func(where, what string) {
		if l.unwritable == nil {
			l.unwritable = refuse(CodeUnsupportedDefinition, "The Compose definition holds "+what+" in "+where+
				", which one of the programs that read it can take for the end of a line")
		}
	}
	// Compose prints the paths of the files too
	for _, path := range append([]string{l.root, l.canonical}, c.InputFiles...) {
		if r, found := lineCharacter(path); found {
			refused("a path of the project", fmt.Sprintf("U+%04X", r))
		} else if strings.Contains(path, "\n") {
			refused("a path of the project", "U+000A")
		}
	}
	docs := make([]*composeDoc, 0, len(l.docs))
	for _, doc := range l.docs {
		docs = append(docs, doc)
	}
	sort.Slice(docs, func(i, j int) bool { return docs[i].rel < docs[j].rel })
	for _, doc := range docs {
		if r, found := treeCharacter(doc.root); found {
			refused(safeName(doc.rel), fmt.Sprintf("U+%04X", r))
		}
	}
	names := make([]string, 0, len(l.sources.env))
	for name := range l.sources.env {
		names = append(names, name)
	}
	sort.Strings(names)
	for _, name := range names {
		if r, found := lineCharacter(l.sources.env[name]); found {
			refused("the variable "+safeName(name), fmt.Sprintf("U+%04X", r))
		}
	}
	files := []string{filepath.Join(dir, ".env"), filepath.Join(l.root, ".env")}
	for _, rel := range c.EnvFiles {
		files = append(files, filepath.Join(l.root, filepath.FromSlash(rel)))
	}
	for _, file := range files {
		// an absent .env is none; inputFiles has refused the other cases
		if data, err := l.in.read(file, envFileBytesBound); err == nil {
			if why := envFileCharacter(data); why != "" {
				refused(safeName(filepath.Base(file)), why)
			}
		}
	}
}
