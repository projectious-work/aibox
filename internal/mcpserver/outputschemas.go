package mcpserver

import _ "embed"

// The result schemas in force (interfaces.json operations[].schemaInForce).
// The files are byte copies of the frozen contract files; a test fails when
// they differ.
var (
	//go:embed outputschemas/credential-transfer-v2.operation-result.schema.json
	workspaceResultSchema []byte
	//go:embed outputschemas/environment-lifecycle-v2.operation-result.schema.json
	lifecycleResultSchema []byte
)
