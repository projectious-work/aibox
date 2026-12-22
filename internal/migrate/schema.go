package migrate

import (
	"math"
	"strconv"
)

// schemaNode is the subset of JSON Schema (2020-12) that customization.schema.json uses: type, enum, const,
// properties, additionalProperties, required, items, minimum and uniqueItems. The migration needs every violation with
// its instance path (each becomes one finding), which a general validator that stops at the first error does not give.
type schemaNode struct {
	raw *Obj
}

func compileSchema(v any) *schemaNode { return &schemaNode{raw: asObj(v)} }

// validate returns the instance paths of every violation, in the order of the schema's members.
func (s *schemaNode) validate(inst any) [][]string {
	var out [][]string
	validateNode(s.raw, inst, nil, &out)
	return out
}

func typeIs(name string, v any) bool {
	switch name {
	case "object":
		_, ok := v.(*Obj)
		return ok
	case "array":
		_, ok := v.([]any)
		return ok
	case "string":
		_, ok := v.(string)
		return ok
	case "boolean":
		_, ok := v.(bool)
		return ok
	case "null":
		return v == nil
	case "integer":
		switch x := v.(type) {
		case int:
			return true
		case float64:
			return x == math.Trunc(x)
		}
		return false
	case "number":
		switch v.(type) {
		case int, float64:
			return true
		}
		return false
	}
	return false
}

func number(v any) (float64, bool) {
	switch x := v.(type) {
	case int:
		return float64(x), true
	case float64:
		return x, true
	}
	return 0, false
}

func validateNode(schema *Obj, inst any, path []string, out *[][]string) {
	if schema == nil {
		return
	}
	here := append([]string(nil), path...)
	for _, key := range schema.Keys {
		val := schema.M[key]
		switch key {
		case "type":
			ok := false
			switch t := val.(type) {
			case string:
				ok = typeIs(t, inst)
			case []any:
				for _, e := range t {
					if n, _ := str(e); typeIs(n, inst) {
						ok = true
					}
				}
			}
			if !ok {
				*out = append(*out, here)
			}
		case "enum":
			found := false
			for _, e := range val.([]any) {
				if jsonEqual(e, inst) {
					found = true
				}
			}
			if !found {
				*out = append(*out, here)
			}
		case "const":
			if !jsonEqual(val, inst) {
				*out = append(*out, here)
			}
		case "minimum":
			if n, ok := number(inst); ok {
				if m, _ := number(val); n < m {
					*out = append(*out, here)
				}
			}
		case "required":
			if o, ok := inst.(*Obj); ok {
				for _, r := range val.([]any) {
					if name, _ := str(r); !o.Has(name) {
						*out = append(*out, here)
					}
				}
			}
		case "properties":
			if o, ok := inst.(*Obj); ok {
				for _, name := range val.(*Obj).Keys {
					if sub, present := o.M[name]; present {
						validateNode(asObj(val.(*Obj).M[name]), sub, append(append([]string(nil), path...), name), out)
					}
				}
			}
		case "additionalProperties":
			o, ok := inst.(*Obj)
			if !ok {
				continue
			}
			props := asObj(schema.M["properties"])
			var extras []string
			for _, k := range o.Keys {
				if props == nil || !props.Has(k) {
					extras = append(extras, k)
				}
			}
			switch av := val.(type) {
			case bool:
				if !av && len(extras) > 0 {
					*out = append(*out, here)
				}
			case *Obj:
				for _, k := range extras {
					validateNode(av, o.M[k], append(append([]string(nil), path...), k), out)
				}
			}
		case "items":
			if l, ok := inst.([]any); ok {
				for i, e := range l {
					validateNode(asObj(val), e, append(append([]string(nil), path...), strconv.Itoa(i)), out)
				}
			}
		case "uniqueItems":
			if b, _ := val.(bool); b {
				if l, ok := inst.([]any); ok {
					seen := map[string]bool{}
					for _, e := range l {
						k := Canon(e)
						if seen[k] {
							*out = append(*out, here)
							break
						}
						seen[k] = true
					}
				}
			}
		}
	}
}
