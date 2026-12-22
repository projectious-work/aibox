package mcpserver

import _ "embed"

// The result schemas in force (interfaces.json operations[].schemaInForce). With V1-10
// implemented, inspect_workspace uses harness-state@v2.
// The files are byte copies of the frozen contract files; a test fails when
// they differ.
var (
	//go:embed outputschemas/operator-interface-v6.inspect-result.schema.json
	workspaceResultSchema []byte
	//go:embed outputschemas/environment-lifecycle-v3.operation-result.schema.json
	lifecycleResultSchema []byte
	// localResultSchema is the schema of refresh_workspace and of the local
	// inspect_operation (terminal-workspace@v3).
	//go:embed outputschemas/terminal-workspace-v3.local-operation-result.schema.json
	localResultSchema []byte
)
