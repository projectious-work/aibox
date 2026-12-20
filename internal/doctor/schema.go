package doctor

import (
	_ "embed"
	"encoding/json"
	"math"
	"sort"
	"strconv"
	"strings"
)

//go:embed customization.schema.json
var customizationSchemaText []byte

var customizationSchema map[string]any

func init() { _ = json.Unmarshal(customizationSchemaText, &customizationSchema) }

type pathElem struct {
	text  string
	index bool
}

type schemaError struct{ path []pathElem }

// validate checks value against the subset of Draft 2020-12 that the
// customization schema uses (type, enum, const, properties,
// additionalProperties, required, items, minimum, uniqueItems) and reports
// the absolute path of every error, as a conforming validator does.
func validate(value any, schema map[string]any, path []pathElem, out *[]schemaError) {
	fail := func() { *out = append(*out, schemaError{append([]pathElem(nil), path...)}) }
	if t, ok := schema["type"]; ok {
		if !typeMatches(value, t) {
			fail()
			return
		}
	}
	if enum, ok := schema["enum"].([]any); ok {
		found := false
		for _, e := range enum {
			if equalJSON(e, value) {
				found = true
			}
		}
		if !found {
			fail()
		}
	}
	if c, ok := schema["const"]; ok && !equalJSON(c, value) {
		fail()
	}
	switch v := value.(type) {
	case map[string]any:
		props, _ := schema["properties"].(map[string]any)
		if req, ok := schema["required"].([]any); ok {
			for _, name := range req {
				if _, present := v[name.(string)]; !present {
					fail()
				}
			}
		}
		keys := make([]string, 0, len(v))
		for k := range v {
			keys = append(keys, k)
		}
		sort.Strings(keys)
		extra := false
		for _, k := range keys {
			sub, declared := props[k].(map[string]any)
			child := append(append([]pathElem(nil), path...), pathElem{text: k})
			switch {
			case declared:
				validate(v[k], sub, child, out)
			default:
				switch ap := schema["additionalProperties"].(type) {
				case bool:
					if !ap {
						extra = true
					}
				case map[string]any:
					validate(v[k], ap, child, out)
				}
			}
		}
		if extra {
			fail()
		}
	case []any:
		if items, ok := schema["items"].(map[string]any); ok {
			for i, x := range v {
				validate(x, items, append(append([]pathElem(nil), path...), pathElem{text: strconv.Itoa(i), index: true}), out)
			}
		}
		if u, _ := schema["uniqueItems"].(bool); u {
			seen := make(map[string]bool, len(v)) // linear: the array is project input of up to 1 MiB
			for _, x := range v {
				text, _ := json.Marshal(x)
				if seen[string(text)] {
					fail()
					return
				}
				seen[string(text)] = true
			}
		}
	case float64:
		if m, ok := schema["minimum"].(float64); ok && v < m {
			fail()
		}
	}
}

func typeMatches(value any, t any) bool {
	names := []string{}
	switch x := t.(type) {
	case string:
		names = []string{x}
	case []any:
		for _, n := range x {
			names = append(names, n.(string))
		}
	}
	for _, n := range names {
		switch n {
		case "object":
			if _, ok := value.(map[string]any); ok {
				return true
			}
		case "array":
			if _, ok := value.([]any); ok {
				return true
			}
		case "string":
			if _, ok := value.(string); ok {
				return true
			}
		case "boolean":
			if _, ok := value.(bool); ok {
				return true
			}
		case "null":
			if value == nil {
				return true
			}
		case "number":
			if _, ok := value.(float64); ok {
				return true
			}
		case "integer":
			if f, ok := value.(float64); ok && f == math.Trunc(f) {
				return true
			}
		}
	}
	return false
}

func equalJSON(a, b any) bool {
	x, _ := json.Marshal(a)
	y, _ := json.Marshal(b)
	return string(x) == string(y)
}

// firstCustomizationError returns the member path ("customizations.aibox.workspace.theme") of the first
// error in the byte order of the paths, or "" where the value is valid.
func firstCustomizationError(value any) string {
	var errs []schemaError
	validate(value, customizationSchema, nil, &errs)
	if len(errs) == 0 {
		return ""
	}
	sort.SliceStable(errs, func(i, j int) bool {
		a, b := errs[i].path, errs[j].path
		for k := 0; k < len(a) && k < len(b); k++ {
			if a[k].text != b[k].text {
				return a[k].text < b[k].text
			}
		}
		return len(a) < len(b)
	})
	var b strings.Builder
	b.WriteString("customizations.aibox")
	for _, p := range errs[0].path {
		if !p.index {
			b.WriteString("." + p.text)
		}
	}
	return b.String()
}
