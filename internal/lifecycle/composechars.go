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

// characterName says what a refused character is: not every one ends a line.
func characterName(r rune) string {
	switch r {
	case '\n', '\v', '\f', '\r', 0x85, 0x2028, 0x2029:
		return fmt.Sprintf("the line end U+%04X", r)
	case 0xfeff:
		return "the byte order mark U+FEFF"
	}
	return fmt.Sprintf("the control character U+%04X", r)
}

// treeCharacter looks at every key and value of a decoded file; where is the
// keys that lead to the first one that is refused, without that key itself.
func treeCharacter(n *cnode, path []string) (r rune, where []string, found bool) {
	if n == nil {
		return 0, nil, false
	}
	if r, found = lineCharacter(n.text); found {
		return r, path, true
	}
	for _, key := range n.keys {
		if r, found = lineCharacter(key); found {
			return r, append(slices.Clip(path), "a key"), true
		}
	}
	for i, child := range n.vals {
		if r, where, found = treeCharacter(child, append(slices.Clip(path), safeName(n.keys[i]))); found {
			return r, where, true
		}
	}
	for _, child := range n.items {
		if r, where, found = treeCharacter(child, path); found {
			return r, where, true
		}
	}
	return 0, nil, false
}

// envEscape are the escapes of an .env file in double quotes that Compose
// turns into such a character; `\0` begins an octal byte, of which three make
// U+2028.
var envEscape = regexp.MustCompile(`\\[abfrv0]`)

// envFileCharacter is what an .env or env_file file is refused for, or "",
// with the key it stands at. A line may end in CR and LF, and the file may
// begin with a byte order mark; Compose removes both.
func envFileCharacter(data []byte) (what, key string) {
	data = bytes.TrimPrefix(data, []byte("\ufeff"))
	if !utf8.Valid(data) {
		return "bytes that are not UTF-8", ""
	}
	text := strings.ReplaceAll(string(data), "\r\n", "\n")
	if at := strings.IndexFunc(text, func(r rune) bool { _, found := lineCharacter(string(r)); return found }); at >= 0 {
		r, _ := utf8.DecodeRuneInString(text[at:])
		return characterName(r), envKey(text, at)
	}
	if strings.Contains(text, `"`) {
		if at := envEscape.FindStringIndex(text); at != nil {
			return "the escape " + text[at[0]:at[1]] + ", which Compose can turn into such a character in a file with a double quote,",
				envKey(text, at[0])
		}
	}
	return "", ""
}

var envAssignment = regexp.MustCompile(`^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_.-]*)\s*[=:]\s*`)

// envKey is the name whose assignment holds the offset at, or "". A line of a
// quoted value is no assignment, so that no part of a value is named.
func envKey(text string, at int) string {
	key, quote, offset := "", byte(0), 0
	for _, line := range strings.SplitAfter(text, "\n") {
		rest := line
		if quote == 0 {
			key = ""
			if m := envAssignment.FindStringSubmatch(line); m != nil {
				key, rest = m[1], line[len(m[0]):]
				if rest != "" && (rest[0] == '"' || rest[0] == '\'') {
					quote, rest = rest[0], rest[1:]
				}
			}
		}
		if offset += len(line); at < offset {
			return key
		}
		for i := 0; quote != 0 && i < len(rest); i++ {
			switch rest[i] {
			case '\\':
				i++
			case quote:
				quote = 0
			}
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
				"; the programs that read it do not all take it the same way")
		}
	}
	// Compose prints the paths of the files too
	for _, path := range append([]string{l.root, l.canonical}, c.InputFiles...) {
		if r, found := lineCharacter(path); found {
			refused("a path of the project", characterName(r))
		} else if strings.Contains(path, "\n") {
			refused("a path of the project", characterName('\n'))
		}
	}
	docs := make([]*composeDoc, 0, len(l.docs))
	for _, doc := range l.docs {
		docs = append(docs, doc)
	}
	sort.Slice(docs, func(i, j int) bool { return docs[i].rel < docs[j].rel })
	for _, doc := range docs {
		if r, where, found := treeCharacter(doc.root, nil); found {
			refused(safeName(doc.rel)+", key "+strings.Join(where, "."), characterName(r))
		}
	}
	names := make([]string, 0, len(l.sources.env))
	for name := range l.sources.env {
		names = append(names, name)
	}
	sort.Strings(names)
	for _, name := range names {
		if r, found := lineCharacter(l.sources.env[name]); found {
			refused("the variable "+safeName(name), characterName(r))
		}
	}
	files := []string{filepath.Join(dir, ".env"), filepath.Join(l.root, ".env")}
	for _, rel := range c.EnvFiles {
		files = append(files, filepath.Join(l.root, filepath.FromSlash(rel)))
	}
	for _, file := range files {
		// an absent .env is none; inputFiles has refused the other cases
		if data, err := l.in.read(file, envFileBytesBound); err == nil {
			if what, key := envFileCharacter(data); what != "" {
				where := safeName(filepath.Base(file))
				if key != "" {
					where += ", key " + safeName(key)
				}
				refused(where, what)
			}
		}
	}
}
