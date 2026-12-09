package knowledge

import (
	"regexp"
	"strings"
)

type kind int

const (
	kindNone kind = iota
	kindProduct
	kindGuideIndex
	kindGuide
	kindTemplateIndex
	kindTemplate
	kindSchema
)

type target struct {
	kind kind
	line string
	id   string
	file string
}

var (
	lineSegment = regexp.MustCompile(`^v[0-9]+$`)
	hostSegment = regexp.MustCompile(`^[a-z][a-z0-9-]*$`)
	idSegment   = regexp.MustCompile(`^[a-z][a-z0-9]*(-[a-z0-9]+)*$`)
	fileSegment = regexp.MustCompile(`^[A-Za-z0-9._-]+$`)
)

const maxURILength = 1024

func malformed(msg string) *ReadError {
	return &ReadError{Code: CodeInvalidParams, DataCode: DataInvalidInput, Message: msg}
}

// parseURI classifies a resource URI by resources.errors. It never touches a
// file and never produces another id than the one in the URI.
func parseURI(uri string) (target, *ReadError) {
	const prefix = "aibox://"
	if len(uri) > maxURILength || !strings.HasPrefix(uri, prefix) {
		return target{}, malformed("the URI is not an aibox:// URI")
	}
	rest := uri[len(prefix):]
	if strings.ContainsAny(rest, "?#@%\\") || strings.ContainsRune(rest, 0) {
		return target{}, malformed("the URI holds a query, a fragment, user information, an escape or a backslash")
	}
	segs := strings.Split(rest, "/")
	for _, s := range segs {
		if s == "" || s == "." || s == ".." {
			return target{}, malformed("the URI has an empty segment or a dot segment")
		}
	}
	host := segs[0]
	if !hostSegment.MatchString(host) {
		return target{}, malformed("the URI has no valid resource kind")
	}
	switch host {
	case "product":
		if len(segs) != 2 || !lineSegment.MatchString(segs[1]) {
			return target{}, malformed("the product URI is aibox://product/v1")
		}
		return target{kind: kindProduct, line: segs[1]}, nil
	case "guides", "schemas", "templates":
		if len(segs) < 3 || !lineSegment.MatchString(segs[1]) {
			return target{}, malformed("the URI needs a store line and an ID")
		}
		line, id := segs[1], segs[2]
		if len(id) > maxIDLength || !idSegment.MatchString(id) {
			return target{}, malformed("the ID is not a valid identifier")
		}
		if host != "templates" && len(segs) != 3 {
			return target{}, malformed("the URI has an extra segment")
		}
		if id == "index" {
			if len(segs) != 3 || host == "schemas" {
				return target{}, malformed("index is not an ID here")
			}
			if host == "guides" {
				return target{kind: kindGuideIndex, line: line, id: id}, nil
			}
			return target{kind: kindTemplateIndex, line: line, id: id}, nil
		}
		switch host {
		case "guides":
			return target{kind: kindGuide, line: line, id: id}, nil
		case "schemas":
			return target{kind: kindSchema, line: line, id: id}, nil
		}
		t := target{kind: kindTemplate, line: line, id: id}
		if len(segs) > 3 {
			files := segs[3:]
			for _, f := range files {
				if !fileSegment.MatchString(f) || len(f) > 128 {
					return target{}, malformed("the template path is not valid")
				}
			}
			t.file = strings.Join(files, "/")
			if len(t.file) > 256 {
				return target{}, malformed("the template path is too long")
			}
		}
		return t, nil
	}
	// A syntactically valid URI of a kind that is not declared.
	return target{}, &ReadError{Code: CodeNotFound, DataCode: DataInvalidInput, Message: "the URI matches no registered resource"}
}
