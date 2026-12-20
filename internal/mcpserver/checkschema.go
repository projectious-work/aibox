package mcpserver

import (
	"bytes"
	_ "embed"
	"encoding/json"
	"strings"
)

// operationCoreResultSchema is the frozen envelope of operation-core@v1 (a byte copy; a test fails when it differs).
//
//go:embed outputschemas/operation-core-v1.operation-result.schema.json
var operationCoreResultSchema []byte

// checkResultSchema is the outputSchema of check_workspace and check_environment: the envelope of operation-core@v1
// whose member data is the schema of doctor@v2 check-result (schemaInForce). It is composed from the two files, so
// that a change of either shows in the tool list, and is deterministic.
func checkResultSchema(dataSchema []byte) ([]byte, error) {
	var envelope, data map[string]any
	if err := json.Unmarshal(operationCoreResultSchema, &envelope); err != nil {
		return nil, err
	}
	if err := json.Unmarshal(dataSchema, &data); err != nil {
		return nil, err
	}
	delete(data, "$schema")
	delete(data, "$id")
	rewriteRefs(data)
	defs, _ := envelope["$defs"].(map[string]any)
	if defs == nil {
		defs = map[string]any{}
	}
	defs["checkData"] = data
	envelope["$defs"] = defs
	envelope["$id"] = "aibox://schemas/v1/check-result-envelope"
	envelope["title"] = "aibox operation result of check_workspace and check_environment (operation-core@v1 envelope, doctor@v2 data)"
	props, _ := envelope["properties"].(map[string]any)
	props["data"] = map[string]any{"$ref": "#/$defs/checkData"}
	var out bytes.Buffer
	enc := json.NewEncoder(&out)
	enc.SetEscapeHTML(false)
	enc.SetIndent("", "  ")
	if err := enc.Encode(envelope); err != nil {
		return nil, err
	}
	return out.Bytes(), nil
}

// rewriteRefs points the local references of the data schema below $defs/checkData.
func rewriteRefs(node any) {
	switch v := node.(type) {
	case map[string]any:
		for key, value := range v {
			if ref, ok := value.(string); ok && key == "$ref" && strings.HasPrefix(ref, "#/") {
				v[key] = "#/$defs/checkData/" + strings.TrimPrefix(ref, "#/")
				continue
			}
			rewriteRefs(value)
		}
	case []any:
		for _, item := range v {
			rewriteRefs(item)
		}
	}
}
